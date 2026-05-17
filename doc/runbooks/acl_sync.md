# Runbook: ACL 同期 (NTFS → DB) 運用手順 (T24-F)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-ACL-SYNC-001 |
| 対象 | Feature Locator 全環境 (本番 / staging / dev) |
| 初版発行日 | 2026-05-17 (T24-F, Issue #3 対応) |
| 適用契機 | 本番デプロイ後、`feature-locator scan` 実行後、ACL 0 件症状の調査時 |
| 想定所要時間 | 約 5-15 分 (target_roots の規模に比例) |
| 関連 | `doc/output/53_t24c_serve_verification.md` Issue #3 / `doc/runbooks/preflight_checks.md` Step 5 / `doc/output/52_t22_deployment_report.md` §7b |

---

## 1. 目的

`feature_acls` / `file_acls` テーブルが空のまま本番サービスが起動すると、Web UI / API 経由の検索結果がすべて 0 件になる事象 (T24-C 検証 Issue #3) を再発させないため、ACL 同期の必須実行ステップと検証コマンドを集約する。

本 Runbook は **`feature-locator scan` 完了後の必須後続手順** として `acl-sync` を明文化する。Pre-flight (`doc/runbooks/preflight_checks.md` Step 5) はあくまで存在確認 (件数 > 0) であり、本 Runbook は **同期処理そのものの実行 / 検証 / トラブルシュート** を担う。

---

## 2. ACL 同期処理の全体像

### 2.1 3 層 ACL キャッシュ構成 (ADR-005)

| 層 | 実装 | TTL | 役割 |
|----|------|-----|------|
| L1 | `pyroaring.BitMap` (in-process) | 300 秒 (`acl.l1_cache_ttl_seconds`) | SID 別の可視 file_id BitMap。LRU 500 SID (`FL_L1_MAX_SIDS`) |
| L2 | `acl_cache` テーブル (SQLite) | 900 秒 (`acl.l2_cache_ttl_seconds`) | プロセス再起動越しに保持される (sid, file_id) → can_read |
| L3 | `acl_invalidation_queue` + NTFS pull | 即時 | L1/L2 が miss / drift 時に非同期で再評価をスケジュール |

L1/L2 が共に miss した場合、最終的な真実源は `file_acls` テーブル (NTFS から push された一次データ) である。

### 2.2 Hybrid 同期戦略 (FR-15, `acl.sync_strategy: "hybrid"`)

| 経路 | コマンド / 起点 | 副作用 |
|------|-----------------|--------|
| **Push on scan** | `feature-locator acl-sync -c <config>` | 全 `files.status='active'` 行について NTFS の ACE を読み、`file_acls` を **全件置換** + `acl_sync_state` を UPSERT |
| **Pull verify (drift 検知)** | `feature-locator acl-drift -c <config>` または `feature-locator hardening-drift` | NTFS の `security_descriptor_hash` を `acl_sync_state.ntfs_sd_hash` と突合し、差分パスを列挙 |
| **積集合派生** | `feature-locator extract` の末尾で自動実行 | `file_acls × feature_mentions` から `feature_acls` を `INSERT OR IGNORE` で派生 populate |
| **L1/L2 無効化** | `acl-sync` 内部、または `acl_invalidation_queue` ドレイン | 変更された SID の L1 BitMap と L2 行を削除 |

### 2.3 Issue #3 の根本原因

`daily` コマンド (`feature-locator daily`) の phase は **`scan → convert → index → extract → similarity → update-wiki`** であり、**`acl-sync` を含まない**。そのため:

1. `scan` で `files` テーブルに行が入る
2. `extract` で `feature_mentions` が入る
3. `extract` 末尾で `populate_feature_acls_from_intersection` が走るが、**`file_acls` が空** のため積集合も空 → `feature_acls` も 0 件のまま
4. Web UI で検索 → `AclQueryService.get_visible_file_ids` が空集合を返す → `ensure_visible_file_ids` が `set()` を渡す → SearchService が 0 件のみを返す

→ **本番では `feature-locator acl-sync` を `daily` の後 (または `scan` の後) に必ず実行する** ことが対策の中核。

### 2.4 `acl.fail_mode` 設定の現状と注意

`config/default.yaml` の `acl.fail_mode: "closed"` は要件 (NFR-S-12) の宣言値である。本実装では **設定値そのものを参照する箇所はなく**、`AclCacheOrchestrator` が常に Fail Closed 動作 (例外時 `AclResolutionError` 送出 → 呼出側で空集合扱い) をハードコードで採る。

ただし `file_acls` が **「空」**(`ACL 未登録`) の場合は `AclResolutionError` ではなく **空 BitMap** を返す (`src/feature_locator/infrastructure/cache/acl_cache_orchestrator.py:105-108` 参照)。これは「ACL 未登録」と「ACL が明示的に空」を同義とした実装上の意思決定であり、結果として Issue #3 のような **「権限不明だが 0 件返却」** が起きる。

→ 開発・検証目的で `acl.fail_mode: "open"` に切り替える運用は **コード変更なしには効かない**。検証時に ACL を bypass したい場合は §6.2 の手段を採る。

---

## 3. 標準運用フロー

`feature-locator daily` には `acl-sync` が含まれない (Issue #3 根本原因、§2.3 参照)。本番運用では以下の方式 A または方式 B を採用する。**`acl-sync` コマンドは内部で `ScannerService.run_once()` を呼ぶため、別途 `scan` を直前に走らせる必要はない** (二重 scan を避けるため、`scan` を独立呼出する方式 A の通常 phase 順では `acl-sync` の前に `scan` を入れない)。

### 3.1 `acl-sync` コマンドの仕様

| 項目 | 内容 |
|------|------|
| 実装 | `src/feature_locator/cli.py` の `acl_sync` (Typer command) |
| 呼出先 | `feature_locator.scanner.acl_sync.scan_with_acl` |
| 副作用 | (1) 内部で `ScannerService.run_once()` を **1 回実行** して `files` を最新化 → (2) `AclSyncRunner.run_full_sync()` で全 active file の `file_acls` を上書き + `acl_sync_state` 更新 + L1/L2 invalidate |
| 引数 | `--config / -c` (必須、`config.yaml` 絶対パス) / `--db` (任意、`state/index.db` 上書き) |
| 出力 (stdout) | 単一行 JSON: `{"scan_added":N,"scan_modified":N,"scan_deleted":N,"files_synced":N,"ace_inserted":N,"drift_paths":[...],"errors":N}` |
| 想定所要時間 | 1,000 ファイルあたり数十秒〜数分 (NTFS API I/O bound) |

### 3.2 方式 A: 個別 CLI を順次実行 (本番デプロイ後の推奨)

`acl-sync` が **内部 scan を含む** ため、シーケンス先頭に独立した `scan` を置かない。

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1

# Step 1: acl-sync (内部で scan も走る) → files と file_acls を同時更新
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync   -c config\default.yaml

# Step 2: 後続 phase。convert は file_acls 非依存だが、order を統一するため acl-sync の後に置く
.\.venv\Scripts\python.exe -m feature_locator.cli convert    -c config\default.yaml
.\.venv\Scripts\python.exe -m feature_locator.cli index      -c config\default.yaml

# Step 3: extract で feature_acls を file_acls × feature_mentions から派生 populate
.\.venv\Scripts\python.exe -m feature_locator.cli extract    -c config\default.yaml

# Step 4: similarity / update-wiki
.\.venv\Scripts\python.exe -m feature_locator.cli similarity -c config\default.yaml
.\.venv\Scripts\python.exe -m feature_locator.cli update-wiki -c config\default.yaml
```

`acl-sync` 完了の判定は §4 検証コマンドを使う。

### 3.3 方式 B: 既存 `daily` の事後補完

既に `daily` を運用に組込済の環境では、**`daily` 実行後に `acl-sync` と `extract` を追加実行** する。

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1

# Step 1: 既存どおり daily を実行 (この時点では file_acls が空のまま)
.\.venv\Scripts\python.exe -m feature_locator.cli daily      -c config\default.yaml

# Step 2: acl-sync で file_acls を埋める
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync   -c config\default.yaml

# Step 3: extract を再実行して feature_acls を派生 populate
.\.venv\Scripts\python.exe -m feature_locator.cli extract    -c config\default.yaml
```

> **重要**: 方式 B では `acl-sync` 後に `extract` を **再度実行** する必要がある。`file_acls` が空のまま走った直前の `extract` では `feature_acls` も空のままだったため、`file_acls` を埋めた後に積集合派生をやり直す必要がある。
>
> **二重 scan の影響**: 方式 B は `daily` 内の `scan` と `acl-sync` 内部の `scan` で合計 2 回 NTFS を巡回する。2 回目は差分検出のみで重い副作用は発生せず、運用上は許容される (T22 実機実績: 1,000 file 規模で +10 秒程度の追加コスト)。

恒久対策案 (本 Runbook スコープ外、§9 AS-1 参照): `DAILY_PHASES` に `acl-sync` を追加するか、`ScannerService` 内部で `AclSyncRunner.run_full_sync()` を呼ぶ統合実装に変更する。

---

## 4. 検証コマンド: ACL 同期が完了したことを確認する

### 4.1 件数確認 (推奨: 同梱スクリプト)

```powershell
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
```

`ok=true` であれば PASS、`ok=false` であれば FAIL (`reason` フィールドに次のアクションが書かれる)。exit code は PASS=0 / FAIL=1 / 入力エラー=2 (§7 参照)。

直接 SQL で確認したい場合は以下のいずれかを使う:

**1 行で書く場合** (Python -c、PowerShell バックティック改行非依存):

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); print('files_active=', c.execute(\"SELECT count(*) FROM files WHERE status='active'\").fetchone()[0], 'file_acls=', c.execute('SELECT count(*) FROM file_acls').fetchone()[0], 'feature_acls=', c.execute('SELECT count(*) FROM feature_acls').fetchone()[0], 'acl_sync_state=', c.execute('SELECT count(*) FROM acl_sync_state').fetchone()[0])"
```

**sqlite3 CLI を使う場合**:

```powershell
sqlite3 state\index.db "SELECT 'files_active', count(*) FROM files WHERE status='active' UNION ALL SELECT 'file_acls', count(*) FROM file_acls UNION ALL SELECT 'feature_acls', count(*) FROM feature_acls UNION ALL SELECT 'acl_sync_state', count(*) FROM acl_sync_state"
```

### 4.2 期待値 (260 features, 1,000+ files の本番想定データの場合)

```
files (active)     1000 以上
file_acls          1000 以上 (file × ACE 件数)
feature_acls       260 以上  (260 features × access 可能 SID 数)
acl_sync_state     1000 以上 (file 数と一致が理想)
```

`file_acls = 0` のときは **同期未実施**。§3 の手順を実行する。
`file_acls > 0` だが `feature_acls = 0` のときは `extract` の再実行が必要 (§3.3 方式 B 参照)。
`acl_sync_state = 0` のときは sync 自体が失敗している (パーミッション拒否 / NTFS API 未利用)。§6.3 「`acl-sync` 実行時の典型エラー」を参照。

### 4.3 SID 単位の可視 file_id 数を確認

特定 SID から何件の file が見えるかは `acl-verify` で取得できる:

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli acl-verify "S-1-5-21-XXXX-YYYY-ZZZZ-1001"
```

出力例:
```
sid=S-1-5-...***-1001 visible_files=1234
```

SID は出力時にマスクされる (`_mask_sid`、NFR-S-20)。`visible_files=0` のときは:

- 対象 SID が `file_acls` に登録されていない (NTFS 上で当該 SID に許可がない)
- もしくは `file_acls` 全体が空 → §3 同期へ

### 4.4 drift (NTFS との乖離) 検知

`acl-sync` 実行から時間が経過し、NTFS 側の ACL が変更されたかを確認する:

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli acl-drift -c config\default.yaml
```

出力例:
```json
{"checked": 1234, "drifted": 3, "paths": ["C:\\work\\stamp\\foo.docx", "..."]}
```

`drifted > 0` のときは該当パスを対象に `acl-sync` を再実行する (現状の CLI は全件再同期のみ、差分同期は将来課題)。

---

## 5. 本番デプロイ後の必須実行ステップ

`doc/runbooks/preflight_checks.md` Step 5 (件数 > 0 確認) を **満たすため** に、デプロイ担当者は以下を **必ず** 実行する。

### 5.1 タイミング

- 本番初回デプロイ後、`alembic upgrade head` (`preflight_checks.md` Step 1) と `user-add admin` 完了後
- バージョンアップ後、`alembic upgrade head` 完了後
- `state/index.db` を再構築した直後
- `target_roots` (config) を変更した直後

### 5.2 実行コマンド

§3.2 方式 A を最小ステップで実行する (initial deploy では `convert` / `index` / `similarity` / `update-wiki` も必要だが、ACL に限定すれば以下で十分):

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1

# acl-sync (内部 scan 込み) → extract で feature_acls 派生
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync  -c config\default.yaml
.\.venv\Scripts\python.exe -m feature_locator.cli extract   -c config\default.yaml
```

`acl-sync` は `extract` より **前** に実行する。`file_acls` が埋まった後の `extract` 末尾で `feature_acls` が正しく派生 populate される。初回デプロイで `convert` / `index` 等が未実行の場合は §3.2 方式 A の全ステップを実行する。

### 5.3 完了判定 (Gate)

§4.1 の SQL を実行し、`file_acls > 0` かつ `feature_acls > 0` であること。両方が条件を満たさない限り **本番サービス起動を許可しない**。

### 5.4 サインオフ

`audit_log` に `action="acl_sync_completed"` を `feature-locator audit append` で記録する (`doc/runbooks/t22_nfr_handoff.md` §7 サインオフ手順と統合)。記録すべき evidence:

- `acl-sync` の stdout JSON (`ace_inserted` 件数を含む)
- §4.1 の件数確認出力 (`scripts/check_acl_synced.py` の `{"ok": true, ...}` または直接 SQL の結果)
- 実行日時 (UTC + JST) と実行者 SID

> **注記**: `feature-locator audit append` CLI は本 Runbook 起票時点 (T24-F) では未実装。`doc/runbooks/preflight_checks.md` §10 / `doc/runbooks/t22_nfr_handoff.md` §2.1 でも同表記が使われており、サインオフ規約として 3 Runbook 共通で参照されている。実装到達までは `audit_log` テーブルへの手動 INSERT または別途承認文書 (Confluence / Excel) で代替する (将来課題、§9 AS-6)。

---

## 6. トラブルシュート

### 6.1 fail_mode 切替の判断基準

| 状況 | 推奨設定 | 備考 |
|------|----------|------|
| 本番運用 | `acl.fail_mode: "closed"` (config 既定、実装ハードコード) | NFR-S-12 準拠。権限不明時は何も見せない |
| 検証用 (個人 dev / CI) | 同上、ただし `file_acls` を手動で populate する | コード変更なしに `open` 動作は得られない (§2.4 参照) |
| 緊急ワークアラウンド (admin による全体検索) | `--admin-sid` 指定の `search-feature` CLI | OBO (FR-18) 経路で admin が任意 SID として検索可能 |

### 6.2 開発・検証時に ACL を bypass する手段

実装上 `fail_mode: open` 設定は効かないため、以下のいずれかを採る:

**手段 1**: SearchService を直叩きする (検証スクリプト経由、§7 参照)
- ACL middleware を経由しないため `visible_file_ids=None` で全件返却される
- 本番 API では使えない (Web UI / `/search-feature` API は middleware 必須)

**手段 2**: テスト用 SID で `file_acls` に明示的 allow 行を INSERT する
```sql
-- 例: テスト SID に全 active file の allow を付与
INSERT OR IGNORE INTO file_acls (file_id, sid, perm, source)
SELECT file_id, 'S-1-5-21-TEST-USER', 'allow', 'manual'
  FROM files WHERE status='active';
-- feature_acls 派生
-- → CLI で `feature-locator extract` を再実行する
```
ステージング環境限定。本番 DB では実行しない (audit_log に痕跡が残らないため)。

**手段 3**: `FakeAclProvider` を使う (テストコード経由のみ、`src/feature_locator/infrastructure/acl/fake_acl_provider.py`)
- 本番 CLI からは差し替え不能 (DI 経路なし)
- pytest 内 (`tests/`) でのみ有効

### 6.3 `acl-sync` 実行時の典型エラー

| 症状 | 原因 | 対処 |
|------|------|------|
| `ImportError: pywin32 not available` | NTFS ACL 列挙に必須の win32 拡張未導入 | `pip install "pywin32>=306"` (`preflight_checks.md` Step 3 と同手順) |
| `PermissionError` が大量に `errors[]` に並ぶ | サービス実行アカウントが `target_roots` を読めない | `scripts/configure_ntfs_acl.ps1` でサービスアカウントに read 権限付与 |
| `files_synced` が 0 | `files` テーブル自体が空 | `target_roots` が誤っている / 巡回権限なし。`acl-sync` 内部の scan が空振り。`feature-locator scan -c config\default.yaml` を単独で実行して `added` 件数を確認 |
| `ace_inserted` が 0 だが `files_synced > 0` | NTFS 上で誰にも明示 ACE が無い (継承のみ) | `NtfsAclProvider` の継承解決を確認、必要なら `pull_verify` で再評価 |
| `drift_paths` に多数 | 前回 sync 後に NTFS 側 ACL が変更された | 該当パスのみ再同期 (将来課題) または全件 `acl-sync` 再実行 |

### 6.4 検索が依然 0 件のときの切り分け手順

「Web UI / API で全クエリ 0 件」が再現したとき、以下を **上から順に** 判定して該当 step で対処する (各 step の判定条件は短文で先に提示する):

1. **`file_acls` テーブルが空か** (§4.1 で `file_acls=0`): YES → §3 の `acl-sync` 未実行。§3.2 方式 A または方式 B を実施。NO なら 2 へ。
2. **`feature_acls` テーブルが空か** (§4.1 で `feature_acls=0` だが `file_acls>0`): YES → `feature-locator extract -c config\default.yaml` を再実行 (`file_acls × feature_mentions` の積集合派生を再走させる)。NO なら 3 へ。
3. **対象 SID から見える file がゼロか** (§4.3 `acl-verify <自分の SID>` で `visible_files=0`): YES → NTFS 側で当該 SID に allow が無い。`Get-Acl <target_root>` を PowerShell で実行し、サービス実行アカウント / 検索ユーザの ACE を確認。`scripts\configure_ntfs_acl.ps1` で必要な権限を付与。NO なら 4 へ。
4. **SearchService 直叩きでは hit するか**: `scripts/check_wiki_visibility.py` 経由で ACL bypass 検証スクリプトを書くか、pytest fixture (`tests/integration/`) を 1 件だけ流す。HIT > 0 → ACL middleware か L1/L2 cache の問題。`feature-locator hardening-drift` で drift を確認し、必要なら `acl-sync` を再実行。HIT = 0 → 検索インデックス (FTS5) の問題。`feature-locator index -c config\default.yaml` を再実行。

> **注記**: `scripts/check_acl_synced.py` に `--bypass-acl` は実装されていない。step 4 の SearchService 直叩き検証は T24-C 検証時と同様に pytest または ad-hoc Python スクリプトで行う (将来課題、§9 参照)。

---

## 7. 検証用スクリプト: `scripts/check_acl_synced.py`

再現性のため、§4 の件数確認と SID 可視性確認を 1 コマンドで実行できるスクリプトを `scripts/check_acl_synced.py` に同梱する。

### 7.1 使用方法

```powershell
# 件数のみ確認
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db

# 特定 SID の可視 file_id 数も併せて確認
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db --sid "S-1-5-21-..."
```

### 7.2 出力例 (PASS)

```json
{"ok": true, "files_active": 1234, "file_acls": 4567, "feature_acls": 312, "acl_sync_state": 1234, "checked_sid": null, "visible_files": null}
```

### 7.3 出力例 (FAIL = ACL 未同期)

```json
{"ok": false, "files_active": 1234, "file_acls": 0, "feature_acls": 0, "acl_sync_state": 0, "checked_sid": null, "visible_files": null, "reason": "file_acls is empty; run `feature-locator acl-sync -c config/default.yaml`"}
```

exit code: PASS=0 / FAIL=1 / 入力エラー=2。Pre-flight script に組み込み可能。

---

## 8. Printable チェックリスト

§3.2 方式 A を採用する場合 (本番デプロイ後の推奨フロー):

```
[ ] Step 1: feature-locator acl-sync が exit 0 で完了し ace_inserted > 0 (内部 scan 込み)
[ ] Step 2: feature-locator extract が exit 0 で完了 (feature_acls 派生)
[ ] Step 3: scripts/check_acl_synced.py で ok=true (file_acls > 0 かつ feature_acls > 0)
[ ] Step 4: feature-locator acl-verify <admin SID> で visible_files > 0
[ ] Step 5: audit_log に action="acl_sync_completed" を記録 (§5.4 参照)
[ ] Step 6: doc/runbooks/preflight_checks.md Step 5 を再実行して PASS 確認
```

§3.3 方式 B (既存 daily を残す場合) は Step 1 の前に `feature-locator daily` 実行を追加し、`acl-sync` の追加二重 scan コストを許容する。

---

## 9. 既知の課題 / 修正提案 (本 Runbook スコープ外)

本 Runbook はドキュメントのみで、コード変更は別タスクに委ねる。検出された設計上の課題を **修正提案** として記録する。

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| AS-1 | `daily` の `DAILY_PHASES` に `acl-sync` が無い (Issue #3 の根本) | (推奨) `DAILY_PHASES` に `acl-sync` を追加する。代替案として `ScannerService.run_once()` 完了後に `AclSyncRunner` を呼ぶ統合実装も検討可能だが、import-linter 境界 (scanner → application) を再評価する必要あり | High |
| AS-2 | `acl.fail_mode` 設定が実装で参照されない | `Config` クラスに `AclConfig` dataclass を追加し、`AclCacheOrchestrator` で `fail_mode` を分岐させる (ただし NFR-S-12 を緩める変更は監査が必要) | Medium |
| AS-3 | `acl-sync` が全件再同期のみで差分同期不可 | `--paths` オプションを追加し、`AclSyncRunner.run_for_paths` を CLI から呼べるようにする | Low |
| AS-4 | `feature_acls` の populate が `extract` 内のみで、`acl-sync` 単体では feature 派生が走らない | `acl-sync` 末尾でも `populate_feature_acls_from_intersection` を呼ぶ (idempotent なので追加副作用なし) | Medium |
| AS-5 | 「ACL 未登録 = 空集合返却」(`AclCacheOrchestrator` line 105-108) と Fail Closed の境界が曖昧 | 「`file_acls` が完全に 0 件」を明示的に検出して `AclResolutionError` を上げるオプションを追加し、CLI / API で警告を出す | Medium |
| AS-6 | `feature-locator audit append` CLI が未実装 (preflight / nfr_handoff / 本 Runbook で参照) | `audit_log` に手動 INSERT 相当の thin CLI を追加。3 Runbook 共通のサインオフ手順を実コマンドで完結させる | Medium |

これらは別チケットで起票するため、本 Runbook は **現状の実装に対する正しい運用手順** を提示することに専念する。

---

## 10. 参照

- `doc/output/53_t24c_serve_verification.md` Issue #3 (検出元、本 Runbook を生成した検証レポート)
- `doc/output/52_t22_deployment_report.md` §7b (T24-F errata で本 Runbook を運用フローに組込)
- `doc/runbooks/preflight_checks.md` Step 5 (件数 > 0 を Gate 化、本 Runbook と相互参照)
- `src/feature_locator/cli.py` (`acl_sync` / `acl_verify` / `acl_drift` / `hardening_drift` の実装)
- `src/feature_locator/scanner/acl_sync.py` (`scan_with_acl` / `AclSyncRunner`)
- `src/feature_locator/application/acl_service.py` (`AclSyncService` / `AclQueryService`)
- `src/feature_locator/infrastructure/cache/acl_cache_orchestrator.py` (Fail Closed 実装)
- `src/feature_locator/db/raw/acl_repo.py` (`populate_feature_acls_from_intersection`)
- `config/default.yaml` `acl:` セクション (FR-15 / NFR-S-06 / NFR-S-12)
- `scripts/check_acl_synced.py` (本 Runbook で同梱、§7)

---

*Runbook 起票: technical-writer (T24-F, 2026-05-17) / Issue #3 対応*
