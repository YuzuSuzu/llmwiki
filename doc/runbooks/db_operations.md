# Runbook: DB 操作マニュアル (state/index.db) (T24-BB)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-DB-OPS-001 |
| 対象 | Feature Locator 全環境 (本番 / staging / dev) |
| 初版発行日 | 2026-05-23 (T24-BB) |
| 適用契機 | 既存 `state/index.db` に対して読み取り・調査・メンテナンスを行う全ケース |
| 読者 | 運用担当 / 障害対応担当 / DBA |
| 関連 | `doc/architecture/data_model.md` (テーブル定義) / `doc/runbooks/target_roots_change.md` / `doc/runbooks/acl_sync.md` / `doc/runbooks/dpapi_key_rotation.md` |

---

## 1. 本書の位置づけ

既に `state/index.db` が存在する状態で、運用者が DB を **直接操作する手段** を集約したマニュアル。本書は次の 3 つを提供する:

1. **基本操作** (§3): 接続 / スキーマ確認 / バックアップ / 整合性検査 など、どの調査でも使う共通操作
2. **ユースケース別レシピ** (§4): 「検索が 0 件」「特定 SID の可視 file 確認」「audit chain 検証」など、現場で頻発する 12 シナリオ
3. **禁止操作** (§5): 絶対やってはいけない操作の明文化

> ⚠️ **CLI 優先原則**: 本書のレシピは **SQL 直接実行が最終手段**であり、可能な限り `feature-locator` CLI を使うこと (`acl-verify`, `audit-verify`, `acl-drift` 等)。直接 SQL は (1) 監査ログに残らない、(2) 改竄保護を迂回しうる、(3) WAL 競合を起こしうる。

> **本書の位置付け**: 本書は **「自動監視 (Prometheus / metrics / daily hook) で異常を検知した後の深掘り調査・対応マニュアル」** である。検知レイヤとの分業:
> | レイヤ | 役割 | 該当ドキュメント / 仕組み |
> |--------|------|---------------------------|
> | **自動検知** | 件数監視 / `quick_check` daily / `audit-verify` cron / WAL サイズ監視 | `/metrics` Prometheus export (TR-DB-8 で実装予定)、daily post hook (TR-DB-5) |
> | **深掘り調査** (本書) | UC1-12 のレシピで詳細を見る | 本書 |
> | **復旧作業** | リストア / migration / 緊急除外 | `target_roots_change.md` §7 / `dpapi_key_rotation.md` Phase D |
>
> 検知レイヤが未整備な現環境では、本書の SQL を手動で叩くしかないが、Round 2 課題 TR-DB-8 で観測性接続が完成すれば本書のレシピの大半は自動化される。

> **本番環境のデフォルト接続方法**: 本書 §3.1 では (a) sqlite3 CLI を先頭に提示しているが、これは PoC / 開発機での簡便さ重視。**本番では §3.1(b) Python + `create_app_engine` をデフォルト**とし、CLI 直叩きは緊急時・障害対応時の限定運用とする (本実装と同 PRAGMA / busy_timeout が確実に適用されるため)。

---

## 2. 前提・環境

### 2.1 DB の物理構造

| ファイル | 役割 | 触り方 |
|----------|------|--------|
| `state/index.db` | 本体 (テーブル / インデックス / FTS5) | 通常はこれを操作 |
| `state/index.db-wal` | Write-Ahead Log (WAL モード) | 触らない。チェックポイントで自動圧縮 |
| `state/index.db-shm` | Shared Memory (WAL モード) | 触らない |

SQLite 3.45+ / FTS5 / WAL モード前提。詳細は `doc/architecture/data_model.md` 参照。

### 2.2 接続時の標準 PRAGMA (本実装が適用するもの)

`src/feature_locator/db/connection.py` が全接続に適用する PRAGMA:

```
journal_mode = WAL
synchronous  = NORMAL
busy_timeout = 5000   (一般接続) / 30000 (audit 専用接続)
foreign_keys = ON
cache_size   = -64000 (64 MB)
temp_store   = MEMORY
```

`sqlite3` CLI や DB Browser から接続する場合、これらは **適用されない** ので、書込操作前に手動設定すること (§3.2 参照)。`temp_store=MEMORY` が抜けると、大規模 FTS5 検索やソートで中間テーブルが temp ファイルに落ち WAL と干渉するリスクあり。

### 2.3 想定読者の操作スキル

- PowerShell 基本コマンド (Get-Item / Copy-Item / Get-ChildItem)
- SQL の SELECT / WHERE / JOIN / GROUP BY
- `feature-locator` CLI の基本サブコマンド
- (推奨) Python ワンライナーが読める

DB Browser for SQLite / DBeaver / VS Code SQLite 拡張等 GUI ツールも使用可だが、本書はテキストコマンド中心で記述。

### 2.4 操作 Tier

操作の安全性で 3 段階に分類する:

| Tier | 内容 | 適用範囲 |
|------|------|----------|
| **T1: 読み取り専用 (Read)** | SELECT / PRAGMA query / `.schema` / `acl-verify` 等 | Web UI 稼働中でも実行可。並行 reader N |
| **T2: メンテナンス (Maintenance)** | VACUUM INTO / integrity_check / wal_checkpoint | Web UI 稼働中でも実行可だが、長時間 lock を取りうる |
| **T3: 破壊的 (Destructive)** | UPDATE / DELETE / DROP / VACUUM / ALTER | **サービス完全停止後のみ** 実行。`target_roots_change.md` §7.2 参照 |

各操作の Tier は §3 / §4 の見出しに明記する。

### 2.5 権限分離とアクセス制御の指針

**現状の問題**: `state\index.db` ファイルへの NTFS read/write 権限がある人は誰でも本書のレシピを実行できる。`feature-locator audit append` CLI が未実装 (TR-DB-3) のため、直接 SQL の実行者は `audit_log` に残らない。

**推奨運用 (本番)**:

| Tier | 推奨アクセス制御 | 監査要件 |
|------|------------------|----------|
| T1 (読取) | `state\index.db` への read 権限 (operations グループ) | Start-Transcript 推奨 |
| T2 (メンテ) | 同 read/write 権限 + 操作前申請 (Slack/Teams で日時・目的を宣言) | Start-Transcript **必須**、`state\signoff\<ts>\` 記録 |
| T3 (破壊的) | T2 + **2 人承認** (実行者 + レビュー者) + サービス停止確認 | Start-Transcript 必須 + 第三者監査ログ |

**NTFS ACL の最小権限設定例**:

```powershell
# operations グループのみ state\ への read/write を許可
icacls state /grant "DOMAIN\OperationsGroup:(OI)(CI)M" /T
# everyone のアクセスは外す
icacls state /remove "Everyone" /T
```

**実行者追跡の暫定運用** (TR-DB-3 が実装されるまで):

T2/T3 の操作は必ず PowerShell Transcript を取る。本書のすべての SQL コマンドを以下のラッパで実行:

```powershell
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
$logDir = "state\signoff\$ts"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
Start-Transcript -Path "$logDir\db_session.log"
try {
    # ここで本書のレシピを実行 (sqlite3 CLI / Python / feature-locator CLI)
    sqlite3 state\index.db "SELECT ..."   # 例
} finally {
    Stop-Transcript
    # 実行者情報も併せて保存
    @{
        ts = $ts; operator_sid = (whoami /user)[-1]; tier = "T2";
        tool = "sqlite3"; purpose = "ad-hoc investigation"
    } | ConvertTo-Json | Out-File "$logDir\meta.json" -Encoding utf8
}
```

`signoff\<ts>\` は 30 日保持 (`target_roots_change.md` §7.4 と同保持期間)。

---

## 3. 基本操作

### 3.1 [T1] 接続

#### (a) sqlite3 CLI (推奨、簡便)

```powershell
cd C:\work\llmwiki
sqlite3 state\index.db
```

接続後、対話モード。終了は `.quit`。一発実行は `sqlite3 state\index.db "SELECT count(*) FROM files"`。

#### (b) Python (SQLAlchemy 経由 = 本実装と同 PRAGMA)

```powershell
.\.venv\Scripts\python.exe -c "from feature_locator.db.connection import create_app_engine; from pathlib import Path; eng=create_app_engine(Path('state/index.db')); print('connected'); print(eng.url)"
```

本実装の PRAGMA がすべて適用される。CLI から複雑な検証スクリプトを書く時はこちらを使う。

#### (c) Python (素の sqlite3 モジュール)

```powershell
.\.venv\Scripts\python.exe
```
```python
import sqlite3
conn = sqlite3.connect("state/index.db")
# 書込前に最低限以下を設定 (本実装と同等):
conn.execute("PRAGMA busy_timeout = 5000")
conn.execute("PRAGMA foreign_keys = ON")
conn.execute("PRAGMA temp_store = MEMORY")
# 読み取りのみなら busy_timeout だけで OK
print(conn.execute("SELECT count(*) FROM files").fetchone())
conn.close()
```

PRAGMA が **手動設定** であることに注意。書込操作を行う場合は最低限 `busy_timeout` / `foreign_keys = ON` / `temp_store = MEMORY` を設定すること。

### 3.2 [T1] スキーマ確認

```sql
-- テーブル一覧
.tables

-- 特定テーブルの DDL
.schema files

-- 列定義
PRAGMA table_info(files);

-- INDEX 一覧 (全テーブル)
SELECT name, tbl_name FROM sqlite_master WHERE type='index' ORDER BY tbl_name, name;

-- FTS5 仮想テーブルの構造
SELECT * FROM sqlite_master WHERE name IN ('raw_fts','body_fts');
```

`doc/architecture/data_model.md` §3 早見表と §8.1 主要二次インデックスを併読すると、何を見るべきかが速い。

### 3.3 [T1] PRAGMA 確認

```sql
PRAGMA journal_mode;       -- 期待: wal
PRAGMA synchronous;        -- 期待: 1 (NORMAL)
PRAGMA busy_timeout;       -- 接続時設定、デフォルト 0
PRAGMA foreign_keys;       -- 期待: 1
PRAGMA cache_size;         -- 期待: -64000 (= 64MB) ※sqlite3 CLI ではデフォルトに戻る
PRAGMA integrity_check;    -- 期待: ok
PRAGMA wal_checkpoint(PASSIVE);  -- 現在の WAL サイズ確認
```

`sqlite3` CLI から開いた場合は接続ごとに PRAGMA が初期化されることに留意。本サービスが書込中の値を観察したいときは `PRAGMA quick_check` (高速版 integrity_check) を使う。

### 3.4 [T1] 主要件数の確認

```sql
SELECT 'files_active', count(*) FROM files WHERE status='active'
UNION ALL SELECT 'files_deleted', count(*) FROM files WHERE status='deleted'
UNION ALL SELECT 'folders', count(*) FROM folders
UNION ALL SELECT 'features', count(*) FROM features
UNION ALL SELECT 'feature_mentions', count(*) FROM feature_mentions
UNION ALL SELECT 'file_acls', count(*) FROM file_acls
UNION ALL SELECT 'feature_acls', count(*) FROM feature_acls
UNION ALL SELECT 'acl_cache', count(*) FROM acl_cache
UNION ALL SELECT 'users', count(*) FROM users
UNION ALL SELECT 'sessions', count(*) FROM sessions
UNION ALL SELECT 'audit_log', count(*) FROM audit_log
UNION ALL SELECT 'audit_meta_log', count(*) FROM audit_meta_log;
```

または `scripts\check_acl_synced.py --db state\index.db` で ACL 系の正常性も含めた一発判定 (`acl_sync.md` §7)。

### 3.5 [T2] バックアップ (オンライン)

WAL モード稼働中でも安全な **`VACUUM INTO`** を使う。`Copy-Item` はホットコピーで不整合のリスクあり (`target_roots_change.md` §0-b)。

```powershell
$ts = Get-Date -Format "yyyyMMdd-HHmm"
.\.venv\Scripts\python.exe -c "import sqlite3; sqlite3.connect('state/index.db').execute(\"VACUUM INTO 'state/backups/index.db.$ts.bak'\").close()"
sqlite3 state\backups\index.db.$ts.bak "PRAGMA integrity_check"   # 'ok' を確認
```

FTS5 仮想テーブルも standalone モードなので完全にコピーされる (`data_model.md` §5.2)。

> **一貫性の根拠**: `VACUUM INTO` は内部的に `BEGIN IMMEDIATE → コピー → COMMIT` の手順で実行され、コピー中に他 writer が走ってもスナップショット時点の一貫した DB が出力される。FTS5 の shadow テーブル (`*_data` / `*_idx` / `*_content` / `*_docsize` / `*_config`) もすべて同一トランザクション内でコピーされるため、本体 (`files.body`) と FTS5 インデックスが乖離することはない。

### 3.6 [T3] リストア (DB 上書き)

**必ずサービス完全停止後に実行**。WAL/SHM の残骸を必ず除去すること (`target_roots_change.md` §7.2)。

> ⚠️ **DPAPI 鍵紛失時は本手順では復旧不可**: バックアップ DB を復元しても、`users.totp_secret` (DPAPI 保護下文字列) / `config\*.yaml` の `smtp_password` 等の暗号化フィールドは **当該 Windows ローカルマシンの DPAPI 鍵がなければ復号できない**。サーバ移転や OS 再インストール後、または DPAPI master key の破損後は本手順での復旧は不完全であり、`dpapi_key_rotation.md` Phase D による DB 再構築 (users 全件再 enrollment) が必要。**事前判定**: 復元先マシンが backup を取った時と同一物理マシン (= 同一 DPAPI 鍵) なら本手順で OK、異なるマシン / OS 再インストール後なら DR フローへ。

```powershell
# Step 1: サービス停止
# (環境別。make stop / Stop-Service / Stop-ScheduledTask のいずれか)

# Step 2: サービス停止が確実に完了したことを確認 (プロセス残存チェック)
$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
         Where-Object {$_.CommandLine -like '*feature_locator*'}
if ($procs) { throw "feature_locator プロセスが残存。停止してから再実行: $($procs.ProcessId -join ',')" }

# Step 3: stale WAL/SHM 判定 (存在しない場合はスキップ。存在する場合は最終書込時刻でスタンスを決める)
foreach ($f in 'state\index.db-wal','state\index.db-shm') {
    if (Test-Path $f) {
        $age = (Get-Date) - (Get-Item $f).LastWriteTime
        Write-Host "FOUND: $f (age = $($age.TotalMinutes) min)"
        # サービス停止後の WAL は通常 commit 済データを含む可能性あり
        # → まずチェックポイントで本体に反映してから削除する (推奨)
        .\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); print(c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()); c.close()"
        # チェックポイント後に残ったファイルは安全に削除可能
        Remove-Item $f -Force
    }
}

# Step 4: 復元
Copy-Item state\backups\index.db.YYYYMMDD-HHmm.bak state\index.db -Force

# Step 5: 復元検証
sqlite3 state\index.db "PRAGMA integrity_check"
sqlite3 state\index.db "PRAGMA foreign_key_check"

# Step 6: サービス再開
make serve
```

### 3.7 [T2] WAL 手動チェックポイント

WAL ファイル (`index.db-wal`) が大きくなりすぎた場合、明示的に圧縮:

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); r=c.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone(); print('checkpoint:', r); c.close()"
```

- `PASSIVE`: 既存 reader をブロックしない (推奨)
- `FULL`: 全 reader 完了を待つ
- `RESTART`: FULL + 次の write を WAL 先頭から
- `TRUNCATE`: RESTART + WAL ファイル削減 (確実だがロック長め)

> **WAL を一定サイズ以下に抑えたい場合**: 本実装は `PRAGMA journal_size_limit` を設定していない (デフォルト -1 = 無制限)。WAL ファイルが異常肥大した場合、運用者が一時的に上限を設定可能:
> ```sql
> PRAGMA journal_size_limit = 67108864;   -- 64MB 上限、超えた分は次の checkpoint で truncate
> ```
> ただし本設定は接続スコープなので、本サービスの全接続に効かせるには `connection.py` への組み込みが必要 (将来課題)。

### 3.8 [T2] テーブル別サイズ計測 (dbstat)

**事前確認**: `dbstat` 仮想テーブルは `SQLITE_ENABLE_DBSTAT_VTAB` でコンパイルされた SQLite が必要 (公式バイナリの大半は有効):

```sql
SELECT count(*) FROM pragma_compile_options() WHERE compile_options = 'ENABLE_DBSTAT_VTAB';
-- 1 が返れば有効、0 なら下記の代替策へ
```

有効な場合:

```sql
SELECT name, SUM(pgsize) AS bytes, COUNT(*) AS pages
FROM dbstat
GROUP BY name
ORDER BY bytes DESC;
```

`body_fts` が支配的になりやすい (`data_model.md` §6)。容量計画時の指標。

**代替策 (dbstat 無効環境)**:

```powershell
Get-Item state\index.db | Select-Object Length, LastWriteTime    # 物理ファイルサイズのみ
```

テーブル別の内訳が必要なら、各テーブルの `count(*)` と平均行サイズの概算で代用。

### 3.9 [T2] 整合性検査

| PRAGMA | 用途 | 所要時間 (1k files 規模) | 稼働中の影響 |
|--------|------|--------------------------|--------------|
| `PRAGMA quick_check` | **日次の定期確認**。インデックス検査スキップ、軽量 | 数秒 | 軽微 (読取ロック短時間) |
| `PRAGMA integrity_check` | バックアップ後 / 障害調査時の完全検査 | 数十秒〜数分 | ⚠️ 長時間の reader ロックを取りうる (実質 T3 相当の影響、サービス停止推奨) |
| `PRAGMA foreign_key_check` | 全 FK 参照整合性検査 (FK 違反行の列挙) | 数秒〜数十秒 | 軽微 |
| `PRAGMA foreign_key_check(<table>)` | 特定テーブルの FK のみ | < 1 秒 | 軽微 |

```sql
PRAGMA quick_check;                   -- 通常はこれを使う
PRAGMA integrity_check;               -- サービス停止後の精密検査
PRAGMA foreign_key_check;             -- FK 違反の列挙
PRAGMA foreign_key_check(file_acls);  -- 特定テーブル
```

`ok` 以外の出力があれば DB 破損。即 §3.6 リストアへ。本番稼働中の定期実行は **`quick_check` のみ** を推奨、`integrity_check` は §3.5 でバックアップ取得直後に backup ファイルに対して実行する形が安全。

**日次自動実行 (本書から要求する SLO レベルの運用)**:

`feature-locator daily` の post hook (または タスクスケジューラの daily job) に以下を組み込む:

```powershell
# daily ジョブ末尾で実行
$result = sqlite3 state\index.db "PRAGMA quick_check" 2>&1
if ($result -ne 'ok') {
    # 即時 scan 停止、運用者通知
    Stop-ScheduledTask -TaskName "feature-locator-daily"
    # audit_log 記録 (CLI 実装後は feature-locator audit append)
    @{
        ts = (Get-Date -Format "o"); action = "db_integrity_failed";
        result = $result; severity = "critical"
    } | ConvertTo-Json | Out-File "state\signoff\$(Get-Date -Format yyyyMMdd-HHmmss)\integrity_fail.json"
    # 通知 (Slack/Teams Webhook)
    throw "DB 破損検知: $result. リストア手順 §3.6 を実施"
}
```

この組み込みが完了するまでは、運用者は毎朝手動で `sqlite3 state\index.db "PRAGMA quick_check"` を実行し、`ok` 以外なら即時インシデント発令する運用とする (TR-DB-5)。

---

## 4. ユースケース別レシピ (12 シナリオ)

### UC1 [T1]: 検索結果が常に 0 件になる症状の切り分け

`acl_sync.md` §6.4 の SQL 版。Web UI / API ですべて 0 件になる場合:

```sql
-- Step 1: file_acls が空 (ACL 同期未実施)
SELECT count(*) FROM file_acls;   -- 0 なら acl-sync 未実行 → acl_sync.md §3

-- Step 2: feature_acls が空 (extract 未実行)
SELECT count(*) FROM feature_acls; -- 0 なら extract 未実行

-- Step 3: 自分の SID が file_acls に含まれているか
SELECT count(*) FROM file_acls WHERE sid = 'S-1-5-21-...自分の SID';

-- Step 4: 自分の SID が feature_acls に含まれているか
SELECT count(*) FROM feature_acls WHERE sid = 'S-1-5-21-...';
```

CLI 同等: `scripts\check_acl_synced.py --db state\index.db --sid "S-1-5-21-..."`。

### UC2 [T1]: 特定 SID から見える file 数を確認

```sql
SELECT count(*) FROM file_acls WHERE sid = :sid AND perm = 'allow';
SELECT f.source_path FROM file_acls a
  JOIN files f ON f.file_id = a.file_id
  WHERE a.sid = :sid AND a.perm = 'allow' AND f.status='active'
  LIMIT 20;
```

CLI 同等: `feature-locator acl-verify "<SID>"` (SID マスク済、推奨)。SID は `_mask_sid` でマスクされる (NFR-S-20)。

### UC3 [T1]: 特定ファイルの ACL を全 SID で調査

```sql
SELECT a.sid, a.perm, a.source, a.synced_at
FROM file_acls a
JOIN files f ON f.file_id = a.file_id
WHERE f.source_path = 'C:\work\stamp\foo.docx'
ORDER BY a.synced_at DESC;
```

調査結果が想定外なら `acl-drift -c state\config.yaml` で NTFS との乖離を確認。

### UC4 [T1]: feature の出現箇所を確認

```sql
SELECT fl.source_path, fm.snippet, fm.classifier_category
FROM feature_mentions fm
JOIN files fl ON fl.file_id = fm.file_id
JOIN features f ON f.feature_id = fm.feature_id
WHERE f.canonical_name = '先端点制御' AND fl.status='active'
LIMIT 20;
```

snippet 列に前後文脈が入る (Web UI のハイライト元と同データ)。

### UC5 [T1]: 直近の scan run の差分結果を確認 (change_log)

```sql
SELECT change_type, count(*)
FROM change_log
WHERE run_id = (SELECT run_id FROM change_log ORDER BY created_at DESC LIMIT 1)
GROUP BY change_type;

-- 詳細 (直近 100 件)
SELECT source_path, change_type, old_sha256, new_sha256, created_at
FROM change_log
WHERE run_id = (SELECT run_id FROM change_log ORDER BY created_at DESC LIMIT 1)
ORDER BY created_at DESC
LIMIT 100;
```

`target_roots_change.md` §3-b の前後比較に活用可能。

### UC6 [T1]: audit_log の hash chain 検証

⚠️ **CLI を必ず使う**。直接 SQL で chain を辿るのは困難:

```powershell
feature-locator audit-verify
# 期待出力: {"verified": N, "broken": 0, "first_broken_at": null}
```

`broken > 0` なら chain 切断。`first_broken_at` の前後をフォレンジック対象に。`audit_meta_log` も同様に検証される (`data_model.md` §5.6)。

### UC7 [T3]: acl_cache を強制的に全 invalidate (緊急時のみ)

⚠️ **サービス停止 → 実行 → 再開** の順。

> **T3 指定の理由**: `acl_cache` 自体への `DELETE` は WAL 下で技術的にはサービス稼働中でも可能だが、本サービスは ACL を **L1 BitMap (pyroaring, in-process メモリ)** にもキャッシュしている。L1 を確実に空にするには **プロセス再起動が必須** であり、L2 (`acl_cache` テーブル) だけ削除しても L1 が古い権限判定を返し続けて不整合になる。したがって本書では `acl_cache` 直接操作を T3 (サービス停止後) に分類する。

**UC7-a: 全件削除 (絶対に WHERE 句を忘れない)**

⚠️ **WHERE 無し DELETE の物理ガード**: 想定通りか件数を `SELECT count(*)` で確認し、トランザクション境界内で実行する。`@@ROWCOUNT` 相当として `SELECT changes()` を使う。

```sql
-- ⚠️ 全件削除。トランザクション境界で件数を確認してから COMMIT する
BEGIN;
SELECT count(*) AS will_delete FROM acl_cache;            -- 件数確認
DELETE FROM acl_cache;
SELECT changes() AS deleted;                              -- 実際の削除件数
DELETE FROM acl_invalidation_queue;
-- 想定通りなら次行を実行、想定外なら ROLLBACK; に切り替える
COMMIT;
-- ROLLBACK;
```

**UC7-b: 特定 SID のみ invalidate (こちらは UC7-a と別ブロック、コピペ事故防止)**

```sql
BEGIN;
SELECT count(*) AS will_delete FROM acl_cache WHERE sid = :sid;
DELETE FROM acl_cache WHERE sid = :sid;
INSERT INTO acl_invalidation_queue (sid, reason) VALUES (:sid, 'manual_invalidate');
COMMIT;
```

`target_roots_change.md` §7.0 緊急除外フローと組み合わせて使う。

**UC7-c: 事後検知 — サービス停止せず DELETE してしまった場合の検出**

⚠️ **silent 事故**: L1 BitMap (in-process) と L2 `acl_cache` テーブルが乖離している状態。本来見えるべき file が見えない / 逆に **本来見えない file が見える** という権限事故を起こす最悪パターン。

```powershell
# Step 1: acl_cache の最終書込タイムスタンプとサービス起動時刻を比較
$dbWrite = (Get-Item state\index.db).LastWriteTime
$serviceStart = (Get-Process | Where-Object {$_.ProcessName -eq 'python' -and $_.CommandLine -like '*feature_locator*'}).StartTime
if ($dbWrite -lt $serviceStart) {
    Write-Warning "DB は service start より前。問題なし"
} else {
    # acl_cache に書込があったか確認
    $deletedRecently = sqlite3 state\index.db "SELECT count(*) FROM acl_cache WHERE evaluated_at < datetime('now','-1 hour')"
    Write-Host "古い行件数: $deletedRecently"
}

# Step 2: L1 BitMap vs L2 acl_cache の件数乖離を /metrics 経由で確認 (TR-DB-8 実装後)
Invoke-WebRequest http://localhost:8000/metrics |
    Select-String -Pattern 'acl_l1_bitmap_count|acl_cache_rows'
# 大幅乖離 (例: L1 = 1000, L2 = 0) なら silent 事故確定

# Step 3: 確定した場合の復旧
#   (a) サービスを即時停止 (L1 BitMap を破棄)
#   (b) acl-sync を再実行 (file_acls から L2 を再構築)
#   (c) audit_log に security_incident=true で記録 (state\signoff\<ts>\)
```

> ⚠️ 検知できなかった場合、`audit_log` の `query_logs` 経由で「最近の検索結果が異常に多い/少ない SID」を統計的に探すしかない。これを未然防止するのが UC7 を必ず Start-Transcript + 2 人承認で実施するルール (§2.5)。

### UC8 [T1]: FTS5 trigram 検索を試す

```sql
-- body_fts (trigram、日本語 3-gram 検索)
SELECT f.source_path, snippet(body_fts, 0, '<mark>', '</mark>', '…', 40) AS snip
FROM body_fts
JOIN files f ON f.file_id = body_fts.file_id
WHERE body_fts MATCH '先端点制御' AND f.status='active'
LIMIT 10;

-- raw_fts (unicode61、英数字主体)
SELECT f.source_path, snippet(raw_fts, 4, '<mark>', '</mark>', '…', 40) AS snip
FROM raw_fts
JOIN files f ON f.file_id = raw_fts.file_id
WHERE raw_fts MATCH 'kubernetes' AND f.status='active'
LIMIT 10;
```

> ⚠️ **3 文字未満の検索クエリは trigram FTS5 が空ヒットを返す**。Web UI 側は `len(query) >= 3` でガードしている (T24-AS、`web.py`)。
>
> **FTS5 構文の落とし穴 (特殊文字エスケープ)**:
> - FTS5 クエリ構文で特殊扱いされる文字: `" * ^ - ( ) AND OR NOT NEAR` (大文字キーワード)
> - **フレーズ検索** (連続トークンの厳密一致): `MATCH '"先端点制御"'` (ダブルクオートで囲む)
> - **トークン列** (順不同 OR 相当 ではない、AND 結合): `MATCH '先端点 制御'` (空白区切り)
> - **前方一致**: `MATCH '先端*'` (アスタリスク、末尾のみ可)
> - **特殊文字を含むトークン**: クエリ全体をダブルクオートで囲むかキーワード以外の `-` 等は `""` で逃がす — 例: `MATCH '"foo-bar"'`
> - クエリが信頼できない入力 (ユーザ入力等) の場合は、Python 側でエスケープ関数を通すか、`MATCH ?` のバインドパラメータを使う

### UC9 [T1]: 大きい body を持つファイルを特定 (容量計画)

```sql
SELECT source_path, length(body) AS body_bytes
FROM files
WHERE status='active' AND body IS NOT NULL
ORDER BY body_bytes DESC
LIMIT 20;
```

`body_fts` のサイズ寄与の主犯を特定するのに使う (`data_model.md` §6)。

### UC10 [T1]: 期限切れ / 期限間近の session を一覧

```sql
SELECT s.session_id, u.username, s.expires_at,
       (julianday(s.expires_at) - julianday('now')) * 24 AS hours_left
FROM sessions s
JOIN users u ON u.user_id = s.user_id
ORDER BY s.expires_at;
```

期限切れ session は API 再認証時に自然削除されるが、手動で大量削除したい場合は `feature-locator user-disable` 経由 (生 token は DB に残らないため安全)。

### UC11 [T1]: 監査対象期間の操作集計

```sql
-- 過去 24 時間の操作別カウント
SELECT action, count(*) AS cnt
FROM audit_log
WHERE ts >= datetime('now', '-1 day')
GROUP BY action
ORDER BY cnt DESC;

-- 特定ユーザの過去 7 日の操作
SELECT action, resource_type, allowed, ts
FROM audit_log
WHERE user_id = :uid AND ts >= datetime('now', '-7 days')
ORDER BY ts DESC LIMIT 100;
```

`action` 列は CHECK 制約で 19 種に限定 (`data_model.md` §5.6 / migration `0001:381-387`)。

### UC12 [T3]: テスト用 DB を本番から派生作成 (Staging Refresh)

⚠️ **サービス停止後、本番 DB に対しては VACUUM INTO で読み取りのみ**。

```powershell
# Step 1: 本番から VACUUM INTO (オンラインで OK だがロック時間考慮)
.\.venv\Scripts\python.exe -c "import sqlite3; sqlite3.connect('state/index.db').execute(\"VACUUM INTO 'state/staging/index.db'\").close()"

# Step 2: 機密マスキング SQL を別ファイルに保存
#   ⚠️ PowerShell は bash ヒアドキュメント (<<EOF) 非対応。`.read` または here-string を使う

# 方式 (a): SQL ファイル経由 (推奨、再利用可能)
@'
-- staging マスキング SQL (本番由来の機密データを削る)
-- ⚠️ password_hash と totp_secret は必ず削る (Argon2id / DPAPI 保護下文字列)
UPDATE users SET password_hash = 'STAGING_REDACTED', totp_secret = NULL;
-- session は必ず DELETE (生 token は無いが、user 紐付けが本番のまま)
DELETE FROM sessions;
-- ⚠️ audit_log と audit_meta_log は必ず全削除 (TR-DB-1 が実装されるまで)
--    chain を継続したまま staging で write すると、production chain が永続的に切断される
DELETE FROM audit_log;
DELETE FROM audit_meta_log;
-- ACL は staging 環境の NTFS と一致しないため必ず削除 (起動後に acl-sync で再構築)
DELETE FROM file_acls;
DELETE FROM feature_acls;
DELETE FROM folder_acls;
DELETE FROM acl_cache;
DELETE FROM acl_invalidation_queue;
DELETE FROM acl_sync_state;
-- change_log は scan 履歴なので staging では削除して initial state にする
DELETE FROM change_log;
'@ | Out-File -Encoding utf8 state\staging\mask.sql
sqlite3 state\staging\index.db ".read state/staging/mask.sql"

# 方式 (b): here-string を直接パイプ (1 回限りの操作向け)
# @'
# UPDATE users SET password_hash = 'STAGING_REDACTED', totp_secret = NULL;
# DELETE FROM sessions;
# '@ | sqlite3 state\staging\index.db

# Step 3: 整合性検査
sqlite3 state\staging\index.db "PRAGMA integrity_check"
sqlite3 state\staging\index.db "PRAGMA foreign_key_check"

# Step 4: staging 環境で acl-sync を実行 (staging 用 config 経由)
.\.venv\Scripts\python.exe -m feature_locator.cli acl-sync -c config\staging.yaml

# Step 5: テスト環境で別 config (DB パス指定) で起動
.\.venv\Scripts\python.exe -m feature_locator.cli serve -c config\staging.yaml
```

⚠️ **production の `audit_log` を staging にコピーする際は hash chain がそのまま継続されてしまう**。staging 起動後の write が production chain に積み上がる構造的問題。テストでは `audit_log` を `DELETE FROM audit_log; INSERT ... (genesis row)` で再初期化することが多い (将来 CLI 化、TR-DB-1)。

> ⚠️ **本番ユーザの認証情報を staging に持ち込まない**: `users.password_hash` (Argon2id) と `users.totp_secret` (DPAPI 保護下文字列) は **マスキング必須**。Step 2 を実行せずに staging を起動すると、本番アカウントで staging にログイン可能になる重大インシデント。

---

## 5. 禁止操作 (絶対やってはいけないこと)

| 操作 | なぜ禁止か | 代替手段 |
|------|-----------|----------|
| `INSERT INTO audit_log ...` 直書き | hash chain を破壊し、その時点以降の `audit-verify` が永続的に invalid | `state\signoff\<ts>\<event>.json` への記録、または将来の `feature-locator audit append` CLI |
| `DELETE FROM audit_log WHERE ...` | 同上、chain 切断 | `feature-locator audit-purge` (anchor 先取り必須、`data_model.md` §5.6) |
| `UPDATE files SET status = ...` 直書き | scanner / acl-sync / extract の派生計算が破綻 | `feature-locator scan` または `acl-sync` |
| `DELETE FROM file_acls` | NFR-S-12 Fail Closed で全検索 0 件化 | `feature-locator acl-sync` で全件再構築 |
| `DROP TABLE *` | スキーマ破壊 | Alembic downgrade (`feature-locator db-downgrade`) |
| `Copy-Item state\index.db ...` (バックアップ目的) | WAL モード稼働中のホットコピーで破損リスク | §3.5 `VACUUM INTO` |
| サービス稼働中の `index.db` 上書き | WAL/SHM 不整合で復元自体が破損 | §3.6 の順序 (停止 → WAL/SHM 除去 → 上書き) |
| `PRAGMA writable_schema = ON` で sqlite_master を直接編集 | Alembic と乖離、`db-upgrade` で破壊的競合 | 新リビジョン作成 |
| 本番で `DROP TRIGGER raw_fts_*` | FTS5 同期が止まり検索結果が古いまま | Alembic migration で trigger 再作成 |
| 同一パスを `target_roots[]` に重複登録 | `files.source_path` UNIQUE 制約違反 → `IntegrityError` | `target_roots_change.md` §0-g 重複チェック |
| `PRAGMA journal_mode = DELETE` で WAL を解除 | SHM ファイル残存、次回 WAL 接続でクラッシュリカバリが走り得る | journal_mode は変更しない (本サービスは WAL 必須) |
| Alembic を介さない `ALTER TABLE ...` 直接実行 | migration 履歴と DB 実態が乖離、次回 `db-upgrade` が破壊的競合 | 必ず `alembic revision -m ...` で新リビジョンを起こす |
| `PRAGMA writable_schema = ON` で sqlite_master を編集 | 既出 (上掲) | (同上) |
| 本番 DB を `cat` / `Get-Content` で読み出す | バイナリ列が壊れて表示されるだけだが、ターミナル履歴に機密が残り得る | `sqlite3 ... ".read"` で SQL ファイル経由 |

---

## 6. トラブルシュート

| 症状 | 原因 | 対処 |
|------|------|------|
| `OperationalError: database is locked` | WAL writer 競合 (daily + acl-sync 並走など) | Web UI / 並走 CLI を停止、`data_model.md` §4.0 同時実行禁止ペア参照 |
| `sqlite3.OperationalError: no such column: ...` | バージョンアップ後 `alembic upgrade head` 未実行 | `feature-locator db-upgrade` |
| `PRAGMA integrity_check` が `ok` 以外を返す | DB 破損 (電源断 / SSD 障害) | §3.6 バックアップから復元 |
| `sqlite_master` に `body_fts` が無い | リビジョン 0005 未適用 | `alembic upgrade head` |
| `feature-locator audit-verify` が `broken > 0` | hash chain 切断 (手動 INSERT / 直接 DELETE / DB 破損) | フォレンジック対象としてバックアップ確保、`first_broken_at` 前後の audit_log を別 DB に保全 |
| `body_fts MATCH '..'` でクエリ失敗 | 3 文字未満 / FTS5 構文ミス (例: 半角スペース) | クエリを 3 文字以上にし、特殊文字はダブルクオートでエスケープ |
| `acl_cache` が肥大 (> 100MB) | lazy GC が遅延 | UC7 で全削除、または `idx_acl_cache_evaluated` を使った日次 GC スクリプトを検討 |
| `dbstat` が使えない (`no such table: dbstat`) | コンパイル時オプション未有効 | `PRAGMA compile_options` で `SQLITE_ENABLE_DBSTAT_VTAB` を確認、未対応版なら `Get-Item state\index.db` で物理サイズのみ |

---

## 7. 既知の課題 / 修正提案 (本書スコープ外)

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| TR-DB-1 | staging 用に audit_log を chain 再初期化する CLI が無い (UC12) | `feature-locator audit reset-chain --confirm` を実装 | Medium |
| TR-DB-2 | acl_cache の lazy GC を補完する明示 GC スクリプトが無い | `scripts\acl_cache_gc.py --older-than 900s` を実装、日次タスク化 | Low |
| TR-DB-3 | DB 操作の audit 記録方法が `state\signoff\` ファイル依存 | `feature-locator audit append` を実装 (acl_sync.md AS-6 / target_roots_change.md TR-9 と同根、統合起票) | High |
| TR-DB-4 | 「許可された SQL クエリ集」が CLI 化されていない (本書 UC コピペ事故の根源) | `feature-locator db recipe <UC-id> --sid <X> --json` で本書 UC1-12 をパラメータ起動。(a) audit に自動記録、(b) WHERE 句忘れ DELETE 物理不能、(c) JSON 出力で /metrics に自動接続、(d) UC 追加が本書肥大を起こさない | **High** |
| TR-DB-5 | `PRAGMA quick_check` の自動実行が pipeline に無い | daily 末尾で実行し audit に記録、`ok` 以外で即時 scan 停止 + 通知 (本書 §3.9 末尾の手順) | **High** |
| TR-DB-6 | マルチノード / クラスタ拡張時の DB 同期手順未整備 | active-standby 時の Litestream / rsync + WAL shipping / SQLite session extension のいずれを採るか別 ADR で起票 | Low (将来) |
| TR-DB-7 | `PRAGMA optimize` (接続終了時のクエリプランナ統計更新) を `connection.py` が実行しているか未確認 | コード調査後、未実装なら接続 close hook で `cursor.execute('PRAGMA optimize')` を追加 | Low |
| TR-DB-8 | 観測性レイヤ未接続: `/metrics` Prometheus export が無く、UC1〜UC11 の異常を自動検知できない | `/metrics` に `acl_cache_rows` / `acl_l1_bitmap_count` / `file_acls_rows` / `feature_acls_rows` / `audit_log_last_ts` / `audit_chain_verified_count` / `body_fts_size_bytes` / `wal_file_bytes` を export。Grafana ダッシュボード化 | **High** |

### 7.1 CI / 自動化スコープのマトリクス

本書のレシピのうち、将来 CI / daily / preflight に組み込むべきものを整理。

| UC / §  | 内容 | 自動化先 | 優先 |
|---------|------|----------|------|
| §3.9 quick_check | DB 破損検知 | daily 末尾 (`feature-locator daily` post hook) | High |
| §3.8 dbstat | テーブル別サイズ | weekly (`/metrics` で export) | Medium |
| §3.5 VACUUM INTO | バックアップ | daily (cron / タスクスケジューラ) | High |
| UC1 ACL 件数チェック | 検索 0 件症状の事前検知 | daily (現在は `scripts\check_acl_synced.py`) | High (実装済) |
| UC6 audit-verify | hash chain 検証 | daily | High |
| UC9 大 body file 検出 | 容量計画 | weekly | Low |
| UC11 操作集計 | 監査統計 | weekly レポート | Medium |
| UC2 / UC3 / UC4 / UC5 | 障害対応用調査 | 自動化不要 (`feature-locator db recipe <UC-id>` で CLI 化 = TR-DB-4) | Medium |
| UC7 acl_cache invalidate | 緊急対応 | 自動化不可 (人手判断必須) | — |
| UC12 staging refresh | テスト用 DB 派生 | weekly (TR-DB-1 完了後) | Medium |

---

## 8. 参照

- `doc/architecture/data_model.md` — テーブル定義 / 早見表 / CLI×テーブル変動マトリクス
- `doc/runbooks/acl_sync.md` — ACL 同期手順 (本書 UC1, UC7 と接続)
- `doc/runbooks/target_roots_change.md` — `target_roots` 変更時のフルチェーン (本書 §3.6 リストアと接続)
- `doc/runbooks/dpapi_key_rotation.md` — DPAPI 鍵紛失時の DB 再構築 (本書 §3.6 と接続)
- `doc/runbooks/preflight_checks.md` — 本番デプロイ前の健全性チェック
- `src/feature_locator/db/connection.py` — 接続 PRAGMA の真実源
- `src/feature_locator/db/migrations/versions/*.py` — スキーマの真実源

---

*Runbook 起票: T24-BB (2026-05-23) / DB 操作マニュアル策定*

---

## 変更履歴

| 版 | 日付 | 変更内容 | レビュー |
|----|------|----------|----------|
| v1.0 | 2026-05-23 | 初版 (T24-BB) | — |
| v1.1 | 2026-05-23 | DR Round 1 (database-reviewer) 反映: ▼Must▼ §2.2/3.2 に `temp_store=MEMORY` 追記 / UC12 マスキング SQL を PowerShell here-string + `.read` ファイル方式に修正、`password_hash` / `file_acls` / `feature_acls` / `acl_invalidation_queue` / `acl_sync_state` をマスキング対象に追加 / §3.6 リストアに stale WAL/SHM 判定 + checkpoint 後削除手順を追加 ▼Should▼ §3.8 dbstat 有効性確認 + 代替策 / §3.9 整合性検査 4 種を所要時間・稼働中影響で使い分け表 / §5 禁止操作に `PRAGMA journal_mode=DELETE` / Alembic 外 ALTER TABLE / cat 読み出しを追加 / UC8 FTS5 構文の特殊文字エスケープ詳細 ▼Could▼ §3.5 VACUUM INTO の一貫性根拠 (BEGIN IMMEDIATE → COMMIT) / §3.7 `journal_size_limit` 注記 / UC7 T3 指定の理由 (L1 BitMap in-process キャッシュ) | database-reviewer |
| v1.2 | 2026-05-23 | DR Round 2 (devops-architect) 反映 — 公開可能水準: ▼Must▼ §1 本書の位置付け = 「自動監視で検知 → 本書で深掘り」を明示、本番デフォルトは Python 接続 / §2.5 権限分離 + Start-Transcript ラッパで実行者追跡 (Tier 別 + 2 人承認 + NTFS ACL 設定例) / UC7-c silent 事故 (DELETE FROM acl_cache をサービス停止せず実行) の事後検知レシピを追加、UC7-a と UC7-b を別ブロック分離 + BEGIN/COMMIT 物理ガード / §3.6 リストア冒頭に DPAPI 鍵紛失時の境界明記 (本手順では復旧不可、Phase D へ誘導) / §3.9 末尾に `quick_check` の daily 自動実行 + 通知ロジック / UC12 staging マスキングに `DELETE FROM audit_log; DELETE FROM audit_meta_log; DELETE FROM change_log` を必須化 ▼Should▼ §7.1 CI / 自動化スコープのマトリクス追加 / TR-DB-4 と TR-DB-5 を High 昇格 / TR-DB-8 観測性接続を新設 ▼Could▼ TR-DB-6 マルチノード / TR-DB-7 PRAGMA optimize 確認 | devops-architect |
