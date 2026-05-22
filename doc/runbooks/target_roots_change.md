# Runbook: スキャン対象 (target_roots / include_extensions / exclude_dirs) 変更運用手順 (T24-AZ)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-TARGET-ROOTS-001 |
| 対象 | Feature Locator 全環境 (本番 / staging / dev) |
| 初版発行日 | 2026-05-23 (T24-AZ) |
| 適用契機 | `config/*.yaml` (or `state/config.yaml`) の `scan:` セクション (`target_roots` / `include_extensions` / `exclude_dirs`) を変更したい全ケース |
| 想定所要時間 | ユースケース別。最短 (ラベルのみ変更) 5 分 / 標準 (追加・拡張子変更) 15-60 分 / 大規模 (10 万ファイル超追加) 数時間〜半日 |
| 関連 | `doc/runbooks/acl_sync.md` / `doc/runbooks/preflight_checks.md` / `doc/architecture/folder_structure.md` / `doc/architecture/external_access_policy.md` |

---

## 1. 目的

`scan:` セクションは Feature Locator の **入力境界** を定義する唯一の宣言である。ここを変えると、以下のすべてのテーブルが影響を受ける:

- `files` (active / deleted 行の増減)
- `file_acls` / `feature_acls` (NTFS ACL 再評価)
- `raw_fts` / `body_fts` (FTS5 インデックス再構築)
- `feature_mentions` (markitdown 変換後の特徴抽出結果)
- `similarity_edges` / `wiki_pages` (派生成果物)

操作を 1 か所変更するだけでも、**チェーン全体を正しい順序で再走させない限り検索結果や ACL 判定の整合性が崩れる**。本 Runbook はその「正しい順序」と「ロールバック手段」をユースケース別に確立する。

> **ADR-011 (Read-Only Source Policy)**: `target_roots` 配下のファイルは絶対に書き換えない。本 Runbook の手順はすべて DB 側 (`state/index.db`) と config 側のみを変更する。

### 1.1 用語の前置き (本 Runbook で頻出するコマンド)

| コマンド | 何をするか (一行) |
|----------|------------------|
| `scan` | `target_roots` 配下を NTFS 巡回し、新規 / 変更 / 削除を `files` テーブルに反映する (Read-Only) |
| `acl-sync` | `scan` を 1 回実行した上で、active 全 file について NTFS の ACE を読み `file_acls` を **全件置換** + L1/L2 cache invalidate |
| `convert` | 変更 file の本文を markitdown で Markdown 化し `files.body` 列に格納 |
| `index` | `raw_fts` / `body_fts` (FTS5 trigram) の整合性検査・必要なら再構築 |
| `extract` | 本文から feature mention を抽出 + `file_acls × feature_mentions` の積集合から `feature_acls` を派生 populate |
| `similarity` | feature 間の類似度エッジを再計算 |
| `update-wiki` | wiki 静的ページを再生成 |

詳細仕様は `doc/runbooks/acl_sync.md` §3.1 と `src/feature_locator/cli.py` の各 `@app.command` 実装を参照。

---

## 2. 共通運用パターン (4 フェーズ)

ユースケース A〜G すべてに共通する骨格。各ユースケースの「§4 個別手順」はこの骨格に対する **差分** のみを示す。

**標準フロー** (ユースケース A〜G 共通):

```mermaid
flowchart LR
    P0[フェーズ 0:<br/>事前準備] --> P1[フェーズ 1:<br/>config 変更]
    P1 --> P2[フェーズ 2:<br/>再構築チェーン実行]
    P2 --> P3[フェーズ 3:<br/>検証 + サインオフ]
    P3 -.失敗.-> RB[ロールバック<br/>§7 参照]
```

**段階的取り込みフロー** (§3.3、超大規模 = 10 万ファイル超):

```mermaid
flowchart LR
    P0b[フェーズ 0:<br/>事前準備] --> P1b[フェーズ 1:<br/>config 変更<br/>+ 大半を exclude_dirs]
    P1b --> P2b[フェーズ 2:<br/>夜間チェーン実行]
    P2b --> Check{1 割<br/>取込完了?}
    Check -.NO.-> Shrink[exclude_dirs 縮小<br/>翌夜 P2b 再実行]
    Shrink --> P2b
    Check -.YES, 全完了.-> P3b[フェーズ 3:<br/>検証 + サインオフ]
```

### 2.1 フェーズ 0: 事前準備 (Pre-flight)

| Step | 操作 | 根拠 |
|------|------|------|
| 0-a | 影響範囲を見積もる: 追加なら対象パス配下の概算ファイル数 (`Get-ChildItem -Recurse \| Measure-Object`)、削除なら `files.label = '<対象>'` の件数 | 所要時間 (§3.2) とサインオフ承認者の判断材料 |
| 0-b | **オンラインバックアップを取得**: `Copy-Item` は WAL 稼働中ホットコピーで破損リスクあり。SQLite の `VACUUM INTO` を使う:<br>`.\.venv\Scripts\python.exe -c "import sqlite3,sys; ts=sys.argv[1]; sqlite3.connect('state/index.db').execute(f\"VACUUM INTO 'state/backups/index.db.{ts}.bak'\").close()" 20260523-2100` | ロールバック (§7) を可能にする唯一の手段。WAL モードでも安全 |
| 0-c | 現行 config をスナップショット: `Copy-Item state\config.yaml state\backups\config.yaml.YYYYMMDD-HHmm.bak` | config は gitignore 下のため git で履歴管理されない |
| 0-d | サービス停止可否を判断: 「§3.1 オンライン」「§3.2 オフライン」のどちらかを選ぶ | 大規模変更 (>1 万ファイル) はオフライン推奨 |
| 0-e | NTFS read 権限を確認 (追加・パス変更時のみ): `Get-Acl <新パス>` でサービス実行アカウントの read ACE を確認。なければ `scripts\configure_ntfs_acl.ps1` で付与 | scan 時の `PermissionError` 連発を防ぐ (`acl_sync.md` §6.3) |
| 0-f | **バックアップ整合性検証** (Gate、不通過時は次フェーズ進行禁止): `sqlite3 state\backups\index.db.<ts>.bak "PRAGMA integrity_check"` が `ok` を返すこと、`sqlite3 ... "SELECT count(*) FROM files"` が直前の生 DB と一致すること | 0-b が成功しても hot copy の不整合が残る可能性。これを Gate 化することで「バックアップ無し or 壊れた状態でフェーズ 1 へ進む」事故を防止 |
| 0-g | **同一パス重複登録チェック**: `.\.venv\Scripts\python.exe -c "import yaml; c=yaml.safe_load(open('state/config.yaml',encoding='utf-8')); paths=[r['path'] for r in c['scan']['target_roots']]; assert len(paths)==len(set(paths)), f'duplicate target_roots: {paths}'"` を新 config 適用 **前** に実行 | A 複数ルート追加・C パス変更で `source_path` UNIQUE 制約と衝突する `IntegrityError` を未然に防ぐ |

### 2.2 フェーズ 1: config 変更

`state/config.yaml` (本番) または `config/default.yaml` (dev 用テンプレート) を編集する。

> **重要**: `state/config.yaml` は gitignore 下にあり Git で履歴が残らない。**変更前後の diff を `state/backups/config-diff.YYYYMMDD-HHmm.txt` として手動で残すこと** (`Compare-Object (Get-Content state\backups\config.yaml.*.bak) (Get-Content state\config.yaml) | Out-File state\backups\config-diff.<ts>.txt`)。これは監査証跡として §3.4 サインオフ時に必須。

エディタは VS Code 等で YAML スキーマ検証を効かせる。インデント (2 スペース固定) を崩すと `feature-locator scan` 起動時に `yaml.scanner.ScannerError` で起動失敗する。

### 2.3 フェーズ 2: 再構築チェーン実行

`acl_sync.md` §3.2 方式 A と同一の **7 ステップ** を実行する。ただし **どの ステップが必須/任意かはユースケース次第** (§4 で個別指定)。

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1

# Step 1: acl-sync (内部で scan も走る) — files テーブルを最新化 + file_acls 全件再構築
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync   -c state\config.yaml

# Step 2: convert — files.body 列に Markdown 化結果を埋める (markitdown)
.\.venv\Scripts\python.exe -m feature_locator.cli convert    -c state\config.yaml

# Step 3: index — raw_fts / body_fts の整合性検査・再構築
.\.venv\Scripts\python.exe -m feature_locator.cli index      -c state\config.yaml

# Step 4: extract — feature_mentions 抽出 + feature_acls 派生
.\.venv\Scripts\python.exe -m feature_locator.cli extract    -c state\config.yaml

# Step 5: similarity — feature 間類似度エッジ再計算
.\.venv\Scripts\python.exe -m feature_locator.cli similarity -c state\config.yaml

# Step 6: update-wiki — wiki ページ再生成
.\.venv\Scripts\python.exe -m feature_locator.cli update-wiki -c state\config.yaml

# Step 7: pre-flight 件数確認
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
```

**各 Step の独立性**:

| Step | 必須となる条件 | スキップ可否 |
|------|----------------|--------------|
| 1 acl-sync | `target_roots` の **path 集合**が変わった場合は必須。ラベルのみ変更ならスキップ可 | ラベル変更時のみ可 |
| 2 convert | `include_extensions` を増やしたとき、または新規 file が追加されたとき | 削除のみ・ラベルのみ変更ならスキップ可 |
| 3 index | Step 2 を実行したら必須 | Step 2 をスキップした場合は同時にスキップ可 |
| 4 extract | Step 2 または acl-sync を実行したら必須 (`feature_acls` 派生) | ラベルのみ変更ならスキップ可 |
| 5 similarity | `feature_mentions` が変化したとき | extract の `mentions_inserted=0` 時はスキップ可 |
| 6 update-wiki | similarity が走ったとき | similarity スキップ時は不要 |
| 7 件数確認 | **常に必須** | 不可 |

> ⚠️ **削除 / 一時除外でも Step 4 (extract) は必須な理由**: ルート除去や `exclude_dirs` 拡張で消えた file の row は `status='deleted'` に遷移する (`src/feature_locator/db/raw/files_repo.py:184-208` `mark_deleted`)。物理行は残るが、`extract` が `feature_acls` を `file_acls × feature_mentions` で派生 populate するとき **`status='active'` のみを対象にする** ため、`extract` を再走させない限り `feature_acls` には削除済 file 由来の古いエントリが残り続け、検索結果に紛れ込む。Step 2/3 (convert/index) は active file が増減していなければ skip 可能だが、Step 4 は派生整合性のため **削除系ユースケースでも必須**。

### 2.3a 各 Step の stdout JSON を構造化保存する (副作用自動 assert)

Step 1〜6 はすべて単一行 JSON を stdout に吐く (`acl_sync.md` §3.1 参照)。これを `state/run_logs/<ts>/` に保存し、フェーズ 3-b 件数判定の前に自動 assert する。

```powershell
$ts = Get-Date -Format "yyyyMMdd-HHmm"
$runlog = "state\run_logs\$ts"
New-Item -ItemType Directory -Path $runlog -Force | Out-Null

# 各 Step を Tee-Object で stdout を JSON ファイルにも保存
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync   -c state\config.yaml | Tee-Object -FilePath "$runlog\01_acl-sync.json"
.\.venv\Scripts\python.exe -m feature_locator.cli convert    -c state\config.yaml | Tee-Object -FilePath "$runlog\02_convert.json"
.\.venv\Scripts\python.exe -m feature_locator.cli index      -c state\config.yaml | Tee-Object -FilePath "$runlog\03_index.json"
.\.venv\Scripts\python.exe -m feature_locator.cli extract    -c state\config.yaml | Tee-Object -FilePath "$runlog\04_extract.json"
.\.venv\Scripts\python.exe -m feature_locator.cli similarity -c state\config.yaml | Tee-Object -FilePath "$runlog\05_similarity.json"
.\.venv\Scripts\python.exe -m feature_locator.cli update-wiki -c state\config.yaml | Tee-Object -FilePath "$runlog\06_update-wiki.json"
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db        | Tee-Object -FilePath "$runlog\07_check.json"
```

これらの JSON に対して、変更ユースケース別の expected range で自動 assert を行う (将来 `scripts\verify_phase2.py` として CLI 化、TR-8 として §9 起票):

| Step | フィールド | A 追加 | B 削除 | F 拡張子追加 |
|------|------------|--------|--------|--------------|
| 01 acl-sync | `scan_added` | > 0 | = 0 | > 0 |
| 01 acl-sync | `scan_deleted` | = 0 | > 0 | = 0 |
| 01 acl-sync | `ace_inserted` | > 0 | (任意) | > 0 |
| 02 convert | `converted` | > 0 | = 0 | > 0 |
| 04 extract | `mentions_inserted` | ≥ 0 | (任意) | ≥ 0 |
| 07 check | `ok` | true | true | true |

assert に失敗したら **§7.1 即時ロールバック** に直結する。期待値マトリクス (§5.1) と本表の対応関係は将来 JSON Schema 化して `scripts\verify_phase2.py --usecase A --runlog <dir>` で自動判定できるようにする (TR-8)。

### 2.4 フェーズ 3: 検証 + サインオフ

| Step | 確認内容 | コマンド / 根拠 |
|------|----------|------------------|
| 3-a | `check_acl_synced.py` が `ok=true` | §2.3 Step 7 (`doc/runbooks/acl_sync.md` §7) |
| 3-b | 件数の前後比較で異常な減少がない (±20% 内) | §5.1 期待値マトリクス |
| 3-c | 自分の SID から `visible_files > 0` | `feature-locator acl-verify <SID>` |
| 3-d | サンプル検索でヒットを目視確認 | Web UI で代表クエリ 3 件 (追加ルートに含まれるべきキーワード) |
| 3-e | サインオフ証跡を `state/signoff/<ts>/target_roots_changed.json` に記録 (`audit_log` への直接 INSERT は **禁止**、後述の理由による) | サインオフ証跡 |
| 3-f | `state/backups/` に 4 点 (index.db.bak / config.yaml.bak / config-diff.txt / check_acl_synced.json) を保存 | サインオフ証跡 |

> ⚠️ **`audit_log` への手動 INSERT は禁止** (重要なセキュリティ制約):
> `audit_log` テーブルは hash chain で改竄保護されている (`dpapi_key_rotation.md` Phase A-1 の `audit-verify` で検証される)。手動 INSERT は `prev_hash` の連結を破壊し、その時点以降の chain 全体を **invalid 化** する。**`feature-locator audit append` CLI が実装される (TR-5) まで** は、本 Runbook のサインオフは `state/signoff/<ts>/target_roots_changed.json` への記録のみで完結させる。記録項目: `{ts, operator_sid, usecase_id (A-G), config_diff_path, check_result_path, rollback_planned: bool}`。<br>
> `acl_sync.md` §5.4 も同制約に該当するため、本 Runbook の方針 (signoff/ ファイル記録) を `acl_sync.md` 側にも逆輸入することを TR-5 着手時に検討する。

3-f で `state/backups/` に残す 4 点 (再掲):

1. `index.db.YYYYMMDD-HHmm.bak` (0-b)
2. `config.yaml.YYYYMMDD-HHmm.bak` (0-c)
3. `config-diff.YYYYMMDD-HHmm.txt` (フェーズ 1)
4. `check_acl_synced.YYYYMMDD-HHmm.json` (フェーズ 2 Step 7 の stdout を JSON 保存)

---

## 3. オンライン / オフライン判断

### 3.1 オンライン (サービス稼働継続)

- 適用条件 (すべて満たすこと):
  - 変更規模が **<1,000 ファイル**
  - 既存検索クエリへの影響が許容できる
  - **`PRAGMA busy_timeout >= 30000`** が設定されている (Web UI / CLI 双方)
  - `acl-sync` の **想定ロック保持時間 < 30 秒** (1,000 ファイルあたり 30-60 秒なのでギリギリ)
- 中間状態のリスク: フェーズ 2 Step 4 完了まで `feature_acls` が部分的に古い → 一部ユーザに過剰 hide / 過剰 show が発生し得る
- WAL リスク:
  - `acl-sync` は単一トランザクション (`engine.begin()`) で全件置換するため、Web UI 検索 API が **`database is locked` / `SQLITE_BUSY` で 500** を返す窓が開く
  - 事前に `wal_autocheckpoint` で `-wal` ファイルを圧縮しておく (>500MB だと checkpoint 自体が長尺化):
    ```powershell
    .\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); c.execute('PRAGMA wal_checkpoint(PASSIVE)'); print(c.fetchone())"
    ```
- 緩和策: 業務時間外 (例: 21:00-) に実施し、Web UI の周知 (お知らせバナー or Slack/Teams) を出す
- **昇格 Gate**: 上記いずれかを満たさない / `acl-sync` の試走で 30 秒超のロックが観測された場合は **§3.2 オフラインへ即昇格**
- 推奨: ラベル変更、小規模追加 (数十ファイル)、include_extensions 既存追加

### 3.2 オフライン (一時停止)

- 適用条件: 変更規模が **>1,000 ファイル**、または ACL 整合性に厳格な業務時間中の運用
- 手順: `make stop` (or `Stop-Service feature-locator` 等の起動方式に依存) → フェーズ 2 を実行 → `make serve` で再開
- ダウンタイム見積: 1,000 ファイルあたり 30 秒〜2 分 (NTFS API I/O bound、SSD/HDD で 5 倍以上差が出る)

### 3.3 段階的取り込み (大規模・数十万ファイル)

10 万ファイル超の追加は **1 トランザクションで実行しない**。`exclude_dirs` を使って一時的にサブツリーを除外し、夜間バッチで段階解放する。

config 例 (10 部署のサブツリーを順次解放するパターン):

```yaml
# 初回 (Day 0) - 9 部署を除外、dept_001 のみ取り込む
scan:
  target_roots:
    - path: "\\\\fileserver01\\share\\全社"
      label: "all_company"
      backend: "local_fs"
  exclude_dirs:
    - "__MACOSX"
    - ".Trash"
    # T24-AZ 段階取込: Day 1-9 で順次解放
    - "dept_002"
    - "dept_003"
    - "dept_004"
    - "dept_005"
    - "dept_006"
    - "dept_007"
    - "dept_008"
    - "dept_009"
    - "dept_010"
```

各夜の運用:

1. 初回 (Day 0): 上記 config でフェーズ 2 を実行 → `dept_001` のみ取り込み
2. Day 1 夜間: `exclude_dirs` から `dept_002` を削除 → フェーズ 2 再実行 → `dept_002` 追加分のみ scan される
3. Day 2 夜間: 同様に `dept_003` を解放…
4. Day 9 夜間: 最後の `dept_010` を解放 → 全完了

⚠️ **コストは線形には減らない (重要な誤解ポイント)**: `scan` 自体は差分検出なので部署 1 個分のコストで済むが、`acl-sync` は **全 active file の `file_acls` を毎回全件置換** する仕様 (`acl_sync.md` §2.2、TR-3 により差分非対応)。よって:

```
Day N の所要時間 ≈ (N 部署 × 平均部署 file 数) ÷ ACL スループット (file/秒)
              + (1 部署 × 平均部署 file 数) ÷ scan スループット
```

ACL スループットを 50 file/秒、1 部署 = 5,000 files と仮定すると:

| 夜 | 累積 active files | acl-sync 所要時間 | 判断 |
|----|-------------------|-------------------|------|
| Day 0 | 5,000 | ~1.7 分 | OK |
| Day 4 | 25,000 | ~8 分 | OK |
| Day 8 | 45,000 | ~15 分 | OK (ぎりぎり) |
| Day 9 (全完了) | 50,000 | ~17 分 | OK (週末実施推奨) |

**指針**: Day N の acl-sync 想定所要時間が **業務開始までの夜間ウィンドウ (例: 22:00-翌 6:00 = 8 時間)** の 1/4 (= 2 時間) を超える見込みになったら **週末バッチに切替** 、または `scripts\acl_sync_diff.py` (TR-3 実装後) の差分版に置換する。

**daily ジョブとの衝突回避**: 段階取込期間中は `feature-locator daily` の自動実行を **停止** する。daily が同時刻に走ると acl-sync が二重走行し、`OperationalError: database is locked` で双方失敗する。停止方法は環境別:

```powershell
# (a) タスクスケジューラの場合
Disable-ScheduledTask -TaskName "feature-locator-daily"
# 取込完了後に Enable-ScheduledTask で復元

# (b) cron / systemd timer 等の場合は等価の disable を実施
```

`exclude_dirs` の glob 解釈は `src/feature_locator/scanner/crawler.py` の実装に依存するため、本番投入前に staging で **意図通りパスがマッチしているか** を `feature-locator scan` の `unchanged` / `added` 数で必ず検証する。

---

## 4. ユースケース別手順

### 4.0 新規ユースケース追加時のテンプレ (本 Runbook を将来拡張するための meta-guide)

ユースケース H 以降を追加する保守者向け。新ケースを追加するときは以下 5 つの欄を §4.1 表 + §4.X 個別節で必ず埋める。これを守れば本 Runbook の一貫性が将来も保たれる:

1. **典型シナリオ** (1 文): どんな業務トリガで発生するか (例: 「部署統廃合に伴う共有ドライブの合流」)
2. **変更箇所** (config キー名のリスト): どのキーをどう書き換えるか
3. **フェーズ 2 必須 Step**: §2.3 表の Step 1〜7 のうちどれが必須/任意かを判定 (`acl-sync` 必須判定 = path 集合の変化、`convert` 必須判定 = active file 増加)
4. **特有のリスク** (1-3 件): そのユースケース固有の落とし穴 (例: 「論理削除」「YAML エスケープ」「markitdown 依存」)
5. **検証ポイント**: フェーズ 3-d でどんな代表クエリを叩くべきか

判定が迷う場合は **「path 集合が変わるなら A 寄り、active file 集合のみ変わるなら F 寄り、ラベル/メタデータのみなら D 寄り」** をデフォルトの当て嵌めとする。

### 4.1 ユースケース表 (どれを採用するか)

| ID | ユースケース | 典型シナリオ | 主な変更点 | フェーズ 2 必須 Step | 想定所要時間 |
|----|--------------|--------------|------------|----------------------|--------------|
| A | **新ルート追加** | 新部署のファイルサーバ取り込み / PoC 拡大 | `target_roots[]` に 1 entry 追加 | 1, 2, 3, 4, 5, 6, 7 | 規模次第 (§3.2) |
| B | **既存ルート削除** | 退役サーバ / PoC 終了 / 部署廃止 | `target_roots[]` から 1 entry 除去 | 1, 4, 5, 6, 7 | 5-15 分 |
| C | **パス変更 / 移転** | ドライブ文字変更 (`E:\` → `F:\`) / サーバ移転 | path のみ変更 | 1, 2, 3, 4, 5, 6, 7 | 規模次第 |
| D | **ラベル変更** | facet 表示名のリネーム / 命名規則統一 | `label` のみ変更 | 1, 7 (acl-sync 内部 scan で再伝播、DB 直接 UPDATE 禁止) | 5 分 |
| E | **一時除外** | 機密案件の調査期間中だけ検索対象外にする | `exclude_dirs` を一時的に拡張 | 1, 4, 5, 6, 7 | 5-15 分 |
| F | **拡張子追加 / 削除** | `.odt` 等を新規対応 / `.cbz` を外す | `include_extensions[]` 変更 | 1, 2, 3, 4, 5, 6, 7 | 中規模 |
| G | **`exclude_dirs` 恒久変更** | アーカイブフォルダの常時除外 | `exclude_dirs[]` 変更 | E と同じ | 5-15 分 |

### 4.2 ユースケース A: 新ルート追加

新規部署のファイルサーバを取り込む等。

1. **フェーズ 0** 全 Step 実施。特に 0-e (NTFS read 権限) は省略不可
2. **フェーズ 1** `state/config.yaml` の `scan.target_roots[]` 末尾に 1 entry 追加。**書き方は YAML 文字列スタイルで全く違うので注意**:

   - **ダブルクオート (`"..."`) で書く場合** — エスケープが必要、UNC は `\\\\` (4 連)、通常パス区切りは `\\` (2 連):
     ```yaml
     - path: "\\\\fileserver01\\share\\新部署"
       label: "new_dept"
       backend: "local_fs"
     ```
   - **シングルクオート (`'...'`) またはプレーンスカラー (クオート無し) の場合** — エスケープ不要、見たままを書く:
     ```yaml
     - path: '\\fileserver01\share\新部署'
       label: 'new_dept'
       backend: 'local_fs'
     ```

   > ⚠️ **既存 `state/config.yaml` の書き方に合わせること**。混在させると保守時にどちらの記法か判別が要り、ミスを誘発する。既存が `"E:\\漫画"` (ダブルクオート + `\\`) なら新 entry も同形式で揃える。
3. **フェーズ 2** Step 1〜7 を順次実行
4. **フェーズ 3** 3-d は新ルート配下のキーワードで検索確認

> 中規模 (1 万〜10 万) は §3.2 オフライン、超大規模は §3.3 段階取込

### 4.3 ユースケース B: 既存ルート削除

部署廃止・退役サーバ・PoC 終了等で対象から外す。

1. **フェーズ 0** 0-a/b/c 実施。0-e は不要
2. **フェーズ 1** `state/config.yaml` から該当 entry を削除
3. **フェーズ 2**
   - Step 1 (`acl-sync`) → 内部 scan が当該ルート配下を走らないため `diff.deleted` に旧 files が積まれ、`mark_deleted` で `status='deleted'` 論理削除される (`src/feature_locator/db/raw/files_repo.py:184-208`)
   - Step 2-3 (convert / index) は **不要** (削除ファイルへの変換は走らない)
   - Step 4 (extract) → 削除済 file_id に紐づく `feature_mentions` / `feature_acls` も派生上不可視になる
   - Step 5-6-7 実施
4. **フェーズ 3** 3-d は削除済ルートのキーワードで検索 → 0 件であることを確認

> **重要**: `status='deleted'` は **論理削除** であり物理行は残る。完全削除したい場合は手動で `DELETE FROM files WHERE status='deleted'` を実行 (CASCADE で関連行も削除されるが、`audit_log` の history は保持される)。本 Runbook は論理削除までを範囲とする。

### 4.4 ユースケース C: パス変更 / 移転

ドライブ文字変更 (`E:\` → `F:\`) やサーバ移転 (`\\old\share` → `\\new\share`)。

> **誤解しやすい点**: 「path 変更」は技術的には **B (旧 path 削除) + A (新 path 追加)** と等価である。`source_path` がキーであり、旧パスの全 file は `status='deleted'` に、新パスの全 file は新規 `added` になる。

1. **フェーズ 0** 全 Step 実施
2. **フェーズ 1** `path` を新値に書き換える。`label` を変えると D も伴うので、移転だけしたいなら label は据え置く
3. **フェーズ 2** Step 1〜7 全実施。`scan` 結果の `deleted` と `added` がほぼ同数になることを確認
4. **フェーズ 3** 3-d は **両方のパスで検索ヒットを比較** し、新パスでのみヒットすることを確認

> 移転先のディスク容量、NTFS ACL 構造が旧と同一であることを 0-e で確認すること。ACL 構造が異なる場合は ACE 数の増減が `acl-sync` の `ace_inserted` で観測できる。

### 4.5 ユースケース D: ラベル変更

`folder_label` は audit_log / Web UI 表示 / facet 集計でしか使われない。`source_path` はキーで不変なので、`file_acls` や `feature_acls` の物理的な内容は変わらず、**`acl-sync` の内部 scan で label が file レコードに自然に再伝播される**。DB を直接 UPDATE するルートは破壊的 (Web UI 稼働中の `database is locked` / 中途半端な commit 残留) なので **本 Runbook では採用しない**。

1. **フェーズ 0** 0-b/c のみ実施 (0-a/d/e は不要)
2. **フェーズ 1** `state/config.yaml` の対象 entry の `label` のみ新値に変更
3. **フェーズ 2** Step 1 (`acl-sync`) と Step 7 (件数確認) のみ実行:
   ```powershell
   .\.venv\Scripts\python.exe -m feature_locator.cli acl-sync -c state\config.yaml
   .\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
   ```
   Step 2-6 は label 不変 / 内容不変なのでスキップ可。`acl-sync` は内部の `ScannerService.run_once()` で全 active file を再走査し、各 file レコードに `root_label` を再付与する (`src/feature_locator/scanner/crawler.py:38` `CrawledFile.root_label`)
4. **フェーズ 3** Web UI の facet パネルで新 label が表示されること、旧 label が消えていることを目視

> ⚠️ **DB を直接 UPDATE してはいけない**: `UPDATE files SET ... WHERE label=...` を手で叩く運用は、(1) WAL モードで稼働中の Web UI と競合し `database is locked` を起こす、(2) `audit_log` に残らない、(3) `folders` / `files` 双方の label を一括更新できる保証がない、という 3 点で危険。必ず `acl-sync` 経由で反映する。

### 4.6 ユースケース E: 一時除外

特定サブツリーを一時的に検索対象から外す (例: 機密案件の調査期間中)。

1. **フェーズ 0** 0-a/b/c 実施
2. **フェーズ 1** `exclude_dirs[]` に当該ディレクトリ名 (or 絶対パス) を追加
   ```yaml
   exclude_dirs:
     - "__MACOSX"
     - ".Trash"
     - "機密案件_2026Q2"  # T24-AZ 一時除外
   ```
3. **フェーズ 2** Step 1, 4, 5, 6, 7 (convert/index は不要、除外ディレクトリ配下の既存 files が `status='deleted'` に遷移するだけ)
4. **フェーズ 3** 当該ディレクトリ名でのキーワード検索が 0 件になることを確認
5. **解除時**: `exclude_dirs` から除去 → ユースケース A 相当 (Step 1〜7 全実施) を実行

### 4.7 ユースケース F: 拡張子追加 / 削除

`include_extensions[]` を変更。

- 追加 (例: `.odt` を新規対応): フェーズ 0/1/2 (Step 1〜7) /3。markitdown が当該拡張子をサポートしているか事前に確認 (`SUPPORTED_EXTENSIONS` frozenset 参照: `src/feature_locator/infrastructure/conversion/markitdown_converter.py`)
- 削除 (例: `.cbz` を対象外化): フェーズ 0/1/2 (Step 1, 4, 5, 6, 7) /3。既存の `.cbz` ファイル行は `status='deleted'` に遷移

> **markitdown 依存パッケージ**: `.docx/.xlsx/.pptx` を扱うには `pip install 'markitdown[docx,xlsx,pptx,pdf]'` extras が必要。0-e (NTFS) の代わりに「**0-e' 依存確認**」として `pip list | findstr markitdown` で extras が入っていることを確認

### 4.8 ユースケース G: `exclude_dirs` 恒久変更

E と手順は同一だが、解除を予定しない。サインオフ記録に「恒久」と明記する。

---

## 5. 検証コマンド

### 5.1 件数の前後比較 (期待値マトリクス)

フェーズ 0-b バックアップから取った件数と、フェーズ 2 Step 7 後の件数を比較する:

```powershell
# 変更前 (フェーズ 0-b 時点)
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/backups/index.db.YYYYMMDD-HHmm.bak'); print('before files_active=', c.execute(\"SELECT count(*) FROM files WHERE status='active'\").fetchone()[0])"

# 変更後 (フェーズ 2 完了後)
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); print('after  files_active=', c.execute(\"SELECT count(*) FROM files WHERE status='active'\").fetchone()[0])"
```

期待される増減:

| ユースケース | files (active) | file_acls | feature_acls |
|--------------|----------------|-----------|--------------|
| A 追加 | +(追加分) | +(追加分 × 平均 ACE 数) | 0〜微増 |
| B 削除 | -(削除分) | -(削除分 × 平均 ACE 数) | 0〜微減 |
| C 移転 | ±0 〜 微変動 | ±0 〜 微変動 | ±0 |
| D ラベル | 不変 | 不変 | 不変 |
| E/G 除外 | -(除外分) | -(除外分 × 平均 ACE 数) | 不変 (派生のみ) |
| F 拡張子追加 | +(該当拡張子分) | +同 | 微増 |
| F 拡張子削除 | -(該当拡張子分) | -同 | 微減 |

> 「平均 ACE 数」の具体値は `doc/runbooks/acl_sync.md` §4.2 期待値マトリクスを参照 (T22 実機実績で 1 file あたり 3-5 ACE が標準)。自環境の正確な値はフェーズ 0-a の事前見積もり時に `SELECT count(*) FROM file_acls / SELECT count(*) FROM files WHERE status='active'` で算出しておくと、フェーズ 3-b 判定の精度が上がる。

異常検知の閾値: **想定値の ±20% を超える乖離があれば即ロールバック検討**。

### 5.2 サンプル検索

代表的なキーワード 3 件を Web UI または CLI で実行:

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli search-feature "<キーワード>" --admin-sid "S-1-5-21-..."
```

追加なら新ルート由来のキーワード、削除なら旧ルート由来のキーワードでヒット数を確認する。

### 5.3 ACL 整合性

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli acl-verify "<自分の SID>"
.\.venv\Scripts\python.exe -m feature_locator.cli acl-drift -c state\config.yaml
```

`acl-drift` の `drifted > 0` のときは §6.4 (acl_sync.md) 参照。

---

## 6. トラブルシュート

### 6.1 典型エラー

| 症状 | 原因 | 対処 |
|------|------|------|
| `yaml.scanner.ScannerError` | YAML 構文崩れ (インデント / クオート) | 0-c のバックアップから復元してエディタで再編集 |
| `PermissionError` 連発 | 0-e 未実施 (NTFS read 権限なし) | `scripts\configure_ntfs_acl.ps1` 実行後に Step 1 から再実行 |
| `files_active` が想定より少ない (>20% 乖離) | scan 中の I/O エラー / exclude_dirs の意図せぬマッチ | `state/run_logs/scan-*.log` を確認、`exclude_dirs` の glob 解釈が想定通りか検証 |
| `ace_inserted=0` だが `files_synced>0` | NTFS 上で明示 ACE が無い (継承のみ) | `acl_sync.md` §6.3 と同対処 |
| **`OperationalError: database is locked`** | Web UI 稼働中に acl-sync の長尺ロック / `busy_timeout` 不足 | (1) `make stop` で Web UI 停止 (2) `*-wal` / `*-shm` 残骸確認 (§7.2 Step 2) (3) `PRAGMA wal_checkpoint(TRUNCATE)` 実行 (4) フェーズ 2 を §3.2 オフラインで再実行 |
| **`SQLITE_BUSY` / `SQLITE_BUSY_SNAPSHOT`** | 別 CLI が並走 (例: daily ジョブと acl-sync の二重走行) | `Get-Process python` で `feature_locator` プロセスを列挙、想定外なら kill。daily を `Disable-ScheduledTask` で停止後に再開 |
| **`IntegrityError: UNIQUE constraint failed: files.source_path`** | 0-g 重複チェック未実施で同一パス重複登録 | 0-g に戻り重複を除去、config を修正 |
| 検索ヒットがゼロ (削除ルートのキーワード) | 想定通り (B/E の成功) | 異常ではない |
| 検索ヒットがゼロ (追加ルートのキーワード) | convert / index が未実行 or markitdown 依存欠落 | フェーズ 2 Step 2-3 を再実行、`pip list` で extras 確認 |
| `markitdown.MissingDependencyException` | docx/xlsx/pptx extras 未インストール | `pip install 'markitdown[docx,xlsx,pptx,pdf]'` |

### 6.2 部分完了からの再開

フェーズ 2 の途中で失敗した場合、**完了済 Step は再実行しても idempotent** (UPSERT / 全件置換) なので、失敗 Step から再開して良い。例:

- Step 3 (index) で失敗 → Step 3 から再実行
- ただし Step 1 (acl-sync) を再実行すると `file_acls` が **全件置換** されるため、ace_inserted が一致するか件数確認すること

> `acl-sync` の全件置換は `AclSyncRunner.run_full_sync()` が単一トランザクション境界で実行する設計のため、中断 (Ctrl+C / プロセス kill / 電源断) されても DB は **中断前の状態に rollback** される (`src/feature_locator/application/acl_service.py` の `with engine.begin()` 境界)。よって中断直後の再開は安全。

### 6.3 中断時のサービス挙動

フェーズ 2 中に Web UI が稼働している場合:

- Step 1 完了直後 〜 Step 4 完了前: 検索結果が一時的に減少/増加して見える (`feature_acls` が古いまま)
- Step 4 完了後 〜 Step 6 完了前: wiki ページが古いが、検索・Ask は最新

業務時間内の影響を最小化したいなら §3.2 オフラインを採用する。

---

## 7. ロールバック

### 7.0 緊急除外 (機密フォルダ誤登録) — セキュリティ事故時の最優先手順

⚠️ **このセクションは「機密フォルダを `target_roots` に誤って追加してしまい、`feature_acls` / cache に乗ってしまった」事故を想定する**。通常の B 削除では cache TTL 内に検索結果や Ask 応答に既に混入している可能性があるため、ルート除去だけでは不十分。

実行順序 (上から下、**間に他の操作を挟まない**):

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1

# Step 1: 即時サービス停止 (§7.2 の Step 1 と同方式)
#   Web UI/CLI 一切の検索を停止して、誤露出窓を即時クローズ
make stop   # または Stop-Service / Stop-ScheduledTask

# Step 2: exclude_dirs に当該パスを **絶対パスで** 追加 (root ごと削除は audit/forensics 用に後回し)
#   ※config 編集は手動。0-c のバックアップ取得を先に行うこと
notepad state\config.yaml

# Step 3: acl-sync で file_acls から該当 file を強制 deleted 遷移
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync -c state\config.yaml

# Step 4: extract で feature_acls 派生再計算 (status='active' のみ対象に再構築)
.\.venv\Scripts\python.exe -m feature_locator.cli extract -c state\config.yaml

# Step 5: cache の強制 purge (TTL を待たない)
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); c.execute('DELETE FROM acl_cache'); c.execute('DELETE FROM acl_invalidation_queue'); c.commit(); print('acl_cache purged, rows=', c.total_changes)"
#   L1 BitMap は in-process なので、サービス再起動時に空状態で開始される (Step 8 で自動 purge)

# Step 6: query_logs 検索で誤露出の有無を確認
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); rows=c.execute(\"SELECT user_sid, query, hit_count, ts FROM query_logs WHERE ts >= datetime('now','-1 day')\").fetchall(); [print(r) for r in rows]"
#   機密フォルダ由来のキーワードを含むクエリがあれば、各 user_sid に対する通知対象を記録

# Step 7: 監査チーム通知 (Slack/Teams/Email)
#   - 露出窓 (config 適用から本手順完了までの時刻)
#   - 影響を受けた user_sid 一覧 (Step 6 結果)
#   - 当該フォルダの機密度区分

# Step 8: サインオフ証跡を security_incident=true で記録
#   state\signoff\<ts>\target_roots_security_incident.json に下記 JSON を保存:
#   {"ts":"...","operator_sid":"...","incident_type":"misregistered_confidential_root",
#    "exposure_window_start":"...","exposure_window_end":"...","affected_user_sids":[...],
#    "remediation_completed":true}

# Step 9: サービス再開 (フォレンジック完了後)
make serve
```

> Step 5 の `acl_cache` truncate と Step 8 の audit 記録は、`audit_log` 改竄保護 (本 Runbook §2.4 制約) と整合するよう `state/signoff/` への JSON 記録で実施する。**Ask 応答に機密データが混入した場合**、`state/llm_logs/` 配下の codex CLI 出力ログも保全 (Slack/Teams 送信内容のキャプチャ含む) し、フォレンジック対象に含める。

通常のロールバック (異常検知 / 運用判断による取り消し) は次節以降。フェーズ 3 検証で異常を検知した場合、または運用判断で取り消す必要が出た場合の手順。

### 7.1 即時ロールバック (config のみ戻す)

軽微な変更 (D ラベル変更、E 一時除外) の場合:

```powershell
Copy-Item state\backups\config.yaml.YYYYMMDD-HHmm.bak state\config.yaml -Force
# フェーズ 2 Step 1〜7 を再実行
```

変更前の状態に再収束する (NTFS 側は無変化なので、scan 結果が backup と一致するはず)。

### 7.2 DB バックアップから復元

⚠️ **DB を上書きするため、必ずサービスを完全停止してから実行**。WAL モードで稼働中の `index.db` を上書きすると、`-wal` / `-shm` のジャーナル不整合で復元自体が破損する。

大規模変更 (A 追加、B 削除、C 移転、F 拡張子追加) でデータ整合性が崩れた場合:

```powershell
# Step 1: サービス停止 (環境別、いずれか 1 つ)
# (a) 開発機で `make serve` / `uvicorn` 直起動の場合: 起動中ターミナルで Ctrl+C
#     確実に止めたい場合は PID を特定して強制停止:
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {$_.CommandLine -like '*feature_locator*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# (b) Windows サービス化している場合:
Stop-Service feature-locator

# (c) タスクスケジューラで起動している場合:
Stop-ScheduledTask -TaskName "feature-locator-serve"

# Step 2: WAL/SHM の残骸を除去 (重要、これを忘れると復元が破損)
Remove-Item state\index.db-wal -ErrorAction SilentlyContinue
Remove-Item state\index.db-shm -ErrorAction SilentlyContinue

# Step 3: DB 復元
Copy-Item state\backups\index.db.YYYYMMDD-HHmm.bak state\index.db -Force

# Step 4: config 復元
Copy-Item state\backups\config.yaml.YYYYMMDD-HHmm.bak state\config.yaml -Force

# Step 5: サービス再開 (Step 1 で使った起動方式の逆)
make serve   # または Start-Service feature-locator / Start-ScheduledTask -TaskName ...
```

復元後、`scripts\check_acl_synced.py` で復元前と同じ件数になることを確認する。

> サービス起動方式が `make serve` / Windows Service / タスクスケジューラのどれかは `doc/runbooks/preflight_checks.md` §1 の現地サインオフ記録で確定させる前提。本番環境で初めて操作する場合は、必ず事前に確認してから本 §7.2 に進む。

### 7.3 部分ロールバック (DB は保持、新ルートだけ外す)

A で追加したルートだけを取り消したい場合 = ユースケース B を新ルートに対して実行するのと等価。フェーズ 1 で当該 entry のみ削除 → フェーズ 2 Step 1, 4, 5, 6, 7。

### 7.4 ロールバック後のサインオフ

`audit_log` に `action="target_roots_change_rolled_back"` を記録し、フェーズ 0 で取得したバックアップは **30 日保持** してから削除する (NFR-O-04 監査保持期間に準拠)。

---

## 8. Printable チェックリスト

```
[ ] 0-a: 影響範囲見積もり完了
[ ] 0-b: index.db バックアップ取得 (VACUUM INTO 経由、state\backups\index.db.<ts>.bak)
[ ] 0-c: config.yaml バックアップ取得 (state\backups\config.yaml.<ts>.bak)
[ ] 0-d: オンライン / オフライン判断 (§3.1 / §3.2 / §3.3) — busy_timeout / wal_checkpoint 状態確認込み
[ ] 0-e: NTFS read 権限確認 (追加・移転・拡張子追加時のみ)
[ ] 0-f: バックアップ整合性検証 (PRAGMA integrity_check = ok、Gate)
[ ] 0-g: target_roots 重複登録チェック (A/C で必須)
[ ] 1:   state/config.yaml 編集完了
[ ] 1-x: config-diff.<ts>.txt 作成 (Compare-Object でテキスト保存)
[ ] 2-1: feature-locator acl-sync が exit 0 で完了
[ ] 2-2: feature-locator convert が exit 0 (ユースケース A/C/F 追加時のみ)
[ ] 2-3: feature-locator index が exit 0 (同上)
[ ] 2-4: feature-locator extract が exit 0
[ ] 2-5: feature-locator similarity が exit 0
[ ] 2-6: feature-locator update-wiki が exit 0
[ ] 2-7: scripts\check_acl_synced.py で ok=true
[ ] 2-x: state\run_logs\<ts>\*.json 全 Step を保存 (§2.3a 副作用 assert 用)
[ ] 3-a: check_acl_synced.py で ok=true
[ ] 3-b: 件数の前後比較で異常な乖離なし (±20% 内)
[ ] 3-c: acl-verify で visible_files > 0
[ ] 3-d: サンプル検索 3 件で期待通りのヒット
[ ] 3-e: state\signoff\<ts>\target_roots_changed.json にサインオフ記録 (audit_log への直接 INSERT は禁止)
[ ] 3-f: state\backups\ に 4 点 (index.db.bak / config.yaml.bak / config-diff.txt / check_acl_synced.json) を保存
```

---

## 9. 既知の課題 / 修正提案 (本 Runbook スコープ外)

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| TR-1 | `state/config.yaml` が gitignore 下で変更履歴が残らない | `config/` 配下に diff スナップショット用のサブディレクトリ (例: `config/snapshots/`) を作り、Runbook が自動で diff を書き出す helper script を用意 | Medium |
| TR-2 | `feature-locator daily` に `acl-sync` が含まれない (acl_sync.md AS-1 と重複) | `DAILY_PHASES` に `acl-sync` を組み込む。本 Runbook の Step 1 と統合される | High |
| TR-3 | 部分 (path 単位) 再同期ができない (全件再構築のみ) | `acl-sync --paths <list>` `scan --paths <list>` の差分実行オプションを追加し、フェーズ 2 のコストを変更分のみに抑える | Medium |
| TR-4 | ラベル変更 (D) が DB 直接 UPDATE に依存している | `feature-locator relabel --from <old> --to <new>` CLI を追加し、audit 経由で操作を記録 | Low |
| TR-5 | サインオフ用 `audit_log` 手動 INSERT (acl_sync.md AS-6 と重複) | `feature-locator audit append` CLI を実装 | Medium |
| TR-6 | 段階的取り込み (§3.3) を支援する CLI/UI が無い | `exclude_dirs` の glob を時刻でスケジュール管理する `feature-locator exclude schedule` を将来追加検討 | Low |
| TR-7 | UNC パスの YAML エスケープ規則がドキュメントに無い | `doc/architecture/folder_structure.md` または本 Runbook §4.2 に正規化例を増やす | Low |
| TR-8 | フェーズ 2 副作用の自動 assert スクリプトが未実装 | `scripts\verify_phase2.py --usecase <A-G> --runlog state\run_logs\<ts>` を実装。§2.3a の期待値マトリクスを JSON Schema 化 | High |
| TR-9 | `audit_log` 改竄保護を尊重する `feature-locator audit append` CLI が未実装 (TR-5 と同根、優先度を Must 相当に格上げ) | TR-5 を実装するまで本 Runbook の §3-e は `state/signoff/` への JSON 記録で代替 | High |
| TR-10 | `acl-sync` 差分対応 (現在は全件置換のみ、`acl_sync.md` AS-3 と重複) | TR-3 として既出、`acl_sync.md` 側と統合起票 (§9 重複起票方針) | High |
| TR-11 | マルチノード / クラスタ拡張時の手順未整備 | active-standby 化時の DB 同期 / config 配布 / フェーズ 2 排他制御 を別 ADR で起票 | Low (将来) |
| TR-12 | サインオフ証跡の自動収集 | `scripts\signoff_collect.py --ts <ts>` で 4 点 + SHA-256 manifest を自動収集、30 日保持の cleanup タスク | Low |

これらは別チケットで起票するため、本 Runbook は **現状の実装に対する正しい運用手順** を提示することに専念する。

> **重複課題の起票方針**: TR-2 は `acl_sync.md` §9 AS-1、TR-5 は `acl_sync.md` §9 AS-6 と内容重複している。新規チケット起票時は **両 Runbook の課題 ID を併記し、1 件のチケットで両方を Close する** こと (二重起票防止)。

---

## 10. 参照

- `doc/runbooks/acl_sync.md` (本 Runbook が再構築チェーンを継承する元)
- `doc/runbooks/preflight_checks.md` Step 4 (config 読み込み確認) / Step 5 (件数 > 0 Gate)
- `doc/runbooks/dpapi_key_rotation.md` Phase A (バックアップ取得方式の参考)
- `doc/architecture/folder_structure.md` (state/ と config/ の責務境界)
- `doc/architecture/external_access_policy.md` (ADR-011 Read-Only Source Policy)
- `src/feature_locator/cli.py` (`scan` / `convert` / `index` / `extract` / `similarity` / `update-wiki` / `acl-sync` 実装)
- `src/feature_locator/application/scanner_service.py` (`ScannerService.run_once`)
- `src/feature_locator/scanner/crawler.py` (`crawl_root` / `target_roots` 巡回)
- `src/feature_locator/db/raw/files_repo.py:184` (`mark_deleted` 論理削除実装)
- `src/feature_locator/infrastructure/conversion/markitdown_converter.py` (`SUPPORTED_EXTENSIONS`)
- `scripts/check_acl_synced.py` (フェーズ 2 Step 7 検証スクリプト)
- `state/config.yaml` (本番 runtime config, gitignore 下)

---

*Runbook 起票: T24-AZ (2026-05-23) / target_roots 運用変更フロー策定*

---

## 変更履歴

| 版 | 日付 | 変更内容 | レビュー |
|----|------|----------|----------|
| v1.0 | 2026-05-23 | 初版 (T24-AZ) | — |
| v1.1 | 2026-05-23 | DR Round 1 (technical-writer) 反映: §1.1 用語前置き / §2.1 共通フロー Mermaid に段階取込を追加 / §2.3 Step 4 削除系で必須な根拠 / §3.3 段階取込に YAML 例 / §4.0 拡張テンプレ / §4.1 典型シナリオ列追加 / §4.2 UNC YAML エスケープ 2 流派明示 / §4.5 ユースケース D は DB 直接 UPDATE 禁止・acl-sync 一本化 / §5.1 平均 ACE 数の根拠リンク / §6.2 中断耐性根拠 / §7.2 サービス停止コマンド明示 + WAL/SHM 残骸除去 / §8 チェックリスト 3-a〜3-f 番号統一 / §9 重複課題起票方針 | technical-writer |
| v1.2 | 2026-05-23 | DR Round 2 (devops-architect) 反映 — 公開可能水準: ▼Must▼ 0-b を `VACUUM INTO` オンラインバックアップに切替 / 0-f 整合性 Gate / 0-g 重複登録チェック追加 / §3.1 オンライン実行 Gate (busy_timeout / wal_checkpoint / 試走) 厳格化 / §3.3 段階取込のコスト式 + 表 + daily 停止手順 / §6.1 に `database is locked` / `SQLITE_BUSY` / `IntegrityError` 追加 / §3.4 サインオフは `state/signoff/` JSON 記録に変更 (audit_log 改竄保護尊重) ▼Should▼ §2.3a 副作用自動 assert + run_logs 構造化保存 / §7.0 緊急除外 (機密フォルダ誤登録) 9-step 新設 ▼§9▼ TR-8〜12 を追加 (verify_phase2 / audit append / 差分 acl-sync / マルチノード / signoff_collect) | devops-architect |
