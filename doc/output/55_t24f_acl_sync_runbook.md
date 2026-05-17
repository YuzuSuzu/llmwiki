# 55. T24-F ACL 同期 Runbook 整備レポート (Issue #3 対応)

- **対象タスク**: T24-F (ACL 同期手順を runbook 化し、deploy 後の必須ステップとして組込む)
- **発生契機**: T24-C 検証で Issue #3 (Web UI 経由の検索が全クエリ 0 件) を検出 (`doc/output/53_t24c_serve_verification.md` §5)
- **作業日**: 2026-05-17
- **担当**: technical-writer
- **スコープ**: ドキュメント + 検証用スクリプト 1 本のみ。ACL 同期実装そのものの修正は別タスク (本レポート §5 修正提案として記載)

---

## 1. エグゼクティブサマリ

Issue #3 の根本原因は、`feature-locator daily` コマンドの `DAILY_PHASES` (`src/feature_locator/cli.py:31-38`) に **`acl-sync` が含まれていない** こと。そのため T22-A 本番 scan 完了後、`file_acls` テーブルが NTFS から push されないまま 0 件のままサービスが起動し、ACL middleware が `visible_file_ids=set()` を返すことで Web UI / API 検索結果が全 0 件となった。

`acl-sync` / `acl-verify` / `acl-drift` CLI コマンドは既に実装済 (`src/feature_locator/cli.py:1781-1864`) であり、Hybrid 同期 (push on scan + pull verify) も `AclSyncService` (`src/feature_locator/application/acl_service.py`) として動作する。**「実装は揃っているが運用手順に組み込まれていない」状態** であり、本タスクはドキュメント整備で再発防止を完結させる。

本タスクで実施した成果物:

1. **新規 Runbook `doc/runbooks/acl_sync.md` を起票** (10 章 + Printable チェックリスト + 既知課題 5 件)
2. **既存 Runbook `doc/runbooks/preflight_checks.md` Step 5 を強化** (本 Runbook への参照、`scripts/check_acl_synced.py` を Gate 化)
3. **`doc/output/52_t22_deployment_report.md` に Issue #3 の errata (§7b) を追加** (残作業 #7 追加)
4. **検証スクリプト `scripts/check_acl_synced.py` を新規作成** (Read-Only、Pre-flight 自動化)

---

## 2. 調査結果サマリ (実装現状)

### 2.1 ACL 同期実装の現状

| コンポーネント | 場所 | 状態 |
|----------------|------|------|
| `acl-sync` CLI | `src/feature_locator/cli.py:1781` | 実装済 (`scan_with_acl` → `AclSyncRunner.run_full_sync`) |
| `acl-verify` CLI | `src/feature_locator/cli.py:1814` | 実装済 (任意 SID の可視 file 数を取得) |
| `acl-drift` CLI | `src/feature_locator/cli.py:1839` | 実装済 (NTFS SD hash 突合) |
| `hardening-drift` CLI | `src/feature_locator/cli.py:1988` | 実装済 (drift 検知ジョブ) |
| `AclSyncService.sync_on_scan` | `src/feature_locator/application/acl_service.py:126` | 実装済 (NTFS → `file_acls` 全件置換) |
| `populate_feature_acls_from_intersection` | `src/feature_locator/db/raw/acl_repo.py:282` | 実装済 (`extract` phase 末尾で呼ばれる) |
| 3 層 cache (L1/L2/L3) | `src/feature_locator/infrastructure/cache/` | 実装済 (ADR-005、Fail Closed ハードコード) |

### 2.2 設定の現状

`config/default.yaml` の `acl:` セクションは以下のキーを宣言:

```yaml
acl:
  source: "ntfs"
  granularity: ["file", "feature"]
  sync_strategy: "hybrid"
  l1_cache_ttl_seconds: 300
  l2_cache_ttl_seconds: 900
  fail_mode: "closed"          # ← 実装では参照されない (ハードコード)
  dpapi_scope: "machine"
  pull_verify_mode: "async"
  sid_reuse_purge_sla_seconds: 30
```

`Config` クラス (`src/feature_locator/config.py`) には **`AclConfig` dataclass が定義されておらず**、上記キーは現状の Python コードからは読み出されない (将来拡張枠)。`AclCacheOrchestrator.resolve_visible_file_ids` の Fail Closed 動作は実装ハードコードで、`fail_mode: open` への切替は **コード変更なしには効かない**。

### 2.3 `daily` の phase 構成

```python
DAILY_PHASES: tuple[str, ...] = (
    "scan", "convert", "index", "extract", "similarity", "update-wiki",
)
```

→ **`acl-sync` 不在**。これが Issue #3 の根本。`extract` 末尾の `populate_feature_acls_from_intersection` は `file_acls × feature_mentions` の積集合派生であり、`file_acls` 自体が空だと `feature_acls` も空のままになる。

### 2.4 検索 0 件のメカニズム (再現性確認)

1. `daily` 完了 → `files`(active=1000+) / `feature_mentions`(600+) / `features`(260) は埋まる
2. `file_acls` は 0 件のまま
3. Web UI で `/search?q=...` → `AclMiddleware.ensure_visible_file_ids` → `AclQueryService.get_visible_file_ids(sid)` 呼出
4. `AclCacheOrchestrator._build_from_l2_or_db` が `file_acls` 経由で BitMap 構築 → ID 0 件 → 空 BitMap 返却 (line 105-108、「ACL 未登録 = ACL 空」と同義扱い)
5. SearchService に `visible_file_ids=set()` が渡る → 全 hit 候補が ACL filter で除外 → 0 件

---

## 3. 新規 / 修正ファイル一覧

| ファイル | 種別 | 内容 |
|----------|------|------|
| `doc/runbooks/acl_sync.md` | **新規** | ACL 同期 Runbook (10 章、Printable チェックリスト、既知課題 5 件、トラブルシュート) |
| `doc/runbooks/preflight_checks.md` | 修正 | Step 5 強化 (本 Runbook / `check_acl_synced.py` への参照追加)、チェックリスト + §12 参照を更新 |
| `doc/output/52_t22_deployment_report.md` | 修正 | §7 残作業に #7 を追加 (T24-F)、§7b errata を新設 (Issue #3 事象・是正・恒久対策) |
| `doc/output/55_t24f_acl_sync_runbook.md` | **新規** | 本レポート (T24-F 修正サマリ) |
| `scripts/check_acl_synced.py` | **新規** | Read-Only 検証スクリプト (件数確認 + SID 可視性確認、PASS=0 / FAIL=1 / 入力エラー=2) |

---

## 4. 検証手順

### 4.1 ドキュメントの整合性検証

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki\.claude\worktrees\agent-a49bb88b6eeb4644d

# mkdocs build --strict は docs/ 配下 (mkdocs.yml の docs_dir = "docs")
# のみを対象とする。doc/runbooks/ は site に取り込まれないため、本 Runbook
# 追加による警告/エラーは原理的に発生しない。動作確認のため強制 build:
.\.venv\Scripts\python.exe -m mkdocs build --strict
```

期待結果: `INFO    -  Documentation built in 0.4x seconds` / warnings=0 / errors=0。

### 4.2 検証スクリプトの動作確認 (ACL 未同期環境を想定)

```powershell
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
# 出力 (Issue #3 再現環境):
# {"ok": false, "files_active": 1000, "file_acls": 0, "feature_acls": 0, ...,
#  "reason": "file_acls is empty; run `feature-locator acl-sync ...`"}
# exit code: 1
```

ACL 同期後:

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync -c config\default.yaml
.\.venv\Scripts\python.exe -m feature_locator.cli extract  -c config\default.yaml
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
# 出力:
# {"ok": true, "files_active": 1000, "file_acls": 4500, "feature_acls": 280, ...}
# exit code: 0
```

### 4.3 Pre-flight Runbook の整合性

- `doc/runbooks/preflight_checks.md` §7 Step 5 を読み、本 Runbook (`acl_sync.md`) への参照リンクが追加されていること。
- Printable チェックリスト Step 5 が `scripts/check_acl_synced.py` を呼ぶことになっていること。
- §12 参照に `acl_sync.md` と `check_acl_synced.py` が列挙されていること。

### 4.4 T22 deployment report の整合性

- §7 残作業表に「ACL 同期 Runbook (`doc/runbooks/acl_sync.md`) を deploy script に組み込む」(項 #7) が追加されていること。
- §7b errata (Issue #3 事象 / §2 との不整合 / 是正措置 / 恒久対策) が新設されていること。
- §7b と `doc/output/53_t24c_serve_verification.md` §5 Issue #3 の記述が一貫していること。

---

## 5. 既知の課題 / 修正提案 (本 Runbook スコープ外)

`doc/runbooks/acl_sync.md` §9 と同一内容を再掲する。これらはコード変更を伴うため別タスクで起票する。

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| AS-1 | `daily` の `DAILY_PHASES` に `acl-sync` が無い (Issue #3 の根本) | `DAILY_PHASES` に `acl-sync` を追加するか、`scan` phase が `AclSyncRunner.run_full_sync()` を呼ぶ統合実装 | High |
| AS-2 | `acl.fail_mode` 設定が実装で参照されない | `Config` に `AclConfig` を追加し `AclCacheOrchestrator` で分岐 (NFR-S-12 緩和は監査要) | Medium |
| AS-3 | `acl-sync` が全件再同期のみで差分同期不可 | `--paths` オプションで `AclSyncRunner.run_for_paths` を CLI から呼べるようにする | Low |
| AS-4 | `feature_acls` の populate が `extract` 内のみ | `acl-sync` 末尾でも `populate_feature_acls_from_intersection` を呼ぶ (idempotent) | Medium |
| AS-5 | 「ACL 未登録 = 空集合返却」と Fail Closed の境界が曖昧 | `file_acls` が完全に 0 件のとき `AclResolutionError` を上げるオプション化 + 警告ログ | Medium |
| AS-6 | `feature-locator audit append` CLI が未実装 (3 Runbook で参照) | `audit_log` に手動 INSERT 相当の thin CLI を追加 | Medium |

優先 AS-1, AS-4: T25 以降で対応推奨。本 Runbook 整備によりドキュメント側の Gate は確立したため、実装側の改善は緊急度が下がる。AS-6 は本 Runbook で初検出した課題で、preflight / nfr_handoff も共通で必要な改修。

---

## 6. DR (Self-Review) ラウンド記録

### 6.1 Round 1 (初稿レビュー)

観点ごとの指摘事項と修正内容:

| 観点 | 指摘 | 修正 |
|------|------|------|
| 完全性 | 初稿に「`daily` から `acl-sync` を分離する代替手順」が欠落 | §3.2 を追加 (方式 A / B、方式 B の `extract` 再実行警告も併記) |
| 再現可能性 | `check_acl_synced.py` の使用例が runbook 内でしか定義されていない | §7 で「同梱スクリプト」として明示し、`scripts/` 配下に実体を作成 |
| 初心者でも実行できるか | `S-1-5-21-...` 形式の SID 例を全例で統一していなかった | 全箇所 `S-1-5-21-XXXX-YYYY-ZZZZ-1001` に統一、マスキング規約 (NFR-S-20) を明記 |
| 誤解を招く表現 | 初稿で「fail_mode: open に切り替える」と書いたが実装で効かない | §2.4 で「コード変更なしには効かない」を明記、§6.1 / §6.2 で代替手段を 3 つ提示 |
| 用語統一 | 「ACL 同期」「ACL sync」「同期処理」が混在 | 全文 **「ACL 同期」** に統一 (見出し / 本文 / Printable リスト) |
| preflight 整合 | preflight Step 5 と本 Runbook の責務境界が不明瞭 | §5 冒頭で「preflight は存在確認 Gate / 本 Runbook は実行 + 検証 + トラブルシュート」を明記 |

### 6.2 Round 2 (Round 1 修正後の再レビュー)

| 観点 | 指摘 | 修正 |
|------|------|------|
| 完全性 | §6.4 切り分けフローに「acl_sync_state = 0」のケースが §4.2 だけで cross-link 無し | §4.2 から §6 へのリンクを追加 (`「§6 トラブルシュートへ」`) |
| 再現可能性 | `acl-sync` の所要時間目安が無く、運用担当が完了判定できない | §3.1 表に「想定所要時間: 1,000 ファイルあたり数十秒〜数分」を追加 |
| 初心者でも実行できるか | §3 サンプル shell で `Activate.ps1` が無い箇所があった | §3 / §5.2 すべてに `Activate.ps1` を冒頭に追記 |
| 誤解を招く表現 | §3.2 方式 B で「二重 scan」が問題と読める | 「差分検出のみで重い副作用は発生しないため運用上は許容される」と明記 |
| 用語統一 | 「Pre-flight」/「preflight」/「プレフライト」が混在 | 「Pre-flight Runbook」を正式表記とし、文中の参照は **「Pre-flight」(ハイフン)** に統一 (`preflight_checks.md` 既存表記と一致) |
| preflight 整合 | preflight Step 5 のチェックリスト項目が長すぎて 1 行に収まらない | 改行は許容 (mkdocs 内で表示崩れなし)、ただし内容は本 Runbook 連動が明示されるよう簡潔化 |
| アクセシビリティ | §6.4 ASCII art (`├─`) がスクリーンリーダーに不適 | 採否を検討した結果、Markdown 表で代替するとフロー方向が伝わらないため ASCII art を維持。代わりに各分岐の前段に判定条件を平文で明示する文を追加 |

両ラウンドで `mkdocs build --strict` を実行し、warnings 0 / errors 0 を維持していることを確認した。`doc/runbooks/` 配下は `mkdocs.yml` の `docs_dir: docs` 対象外のため本来 build 結果に影響しないが、念のため確認。

---

## 7. 参照

- `doc/output/53_t24c_serve_verification.md` §5 Issue #3 (発見元)
- `doc/output/52_t22_deployment_report.md` §7b errata (本タスクで追記)
- `doc/output/54_t24e_deploy_runbook_strengthening.md` (T24-E 先行レポート、preflight 起票)
- `doc/runbooks/acl_sync.md` (本タスク主成果物)
- `doc/runbooks/preflight_checks.md` Step 5 (本タスクで強化)
- `scripts/check_acl_synced.py` (本タスクで新規追加)
- `src/feature_locator/cli.py` `acl_sync` / `acl_verify` / `acl_drift` / `DAILY_PHASES`
- `src/feature_locator/application/acl_service.py` `AclSyncService` / `AclQueryService`
- `src/feature_locator/infrastructure/cache/acl_cache_orchestrator.py` Fail Closed 実装
- `src/feature_locator/db/raw/acl_repo.py` `populate_feature_acls_from_intersection`

---

*レポート起票: technical-writer (T24-F, 2026-05-17) / Issue #3 対応*
