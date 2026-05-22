# データ構造リファレンス (Data Model Reference)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | ARCH-DATA-MODEL-001 |
| 対象 | Feature Locator 全環境 |
| 初版発行日 | 2026-05-23 (T24-BA) |
| 読者 | 運用者・新規メンバ・障害対応担当 (DBA / 設計者は §10 参照先の詳細仕様を読むこと) |
| 関連 | `doc/output/02_functional_design.md` §3 (詳細 DDL) / `doc/output/04_architecture.md` §10 (ERD) / `doc/runbooks/target_roots_change.md` / `doc/runbooks/acl_sync.md` / `doc/runbooks/dpapi_key_rotation.md` |

---

## 1. 本ドキュメントの位置づけ

Feature Locator のデータ構造を **運用者目線** で素早く把握するためのリファレンス。詳細な `CREATE TABLE` DDL や CHECK 制約は `doc/output/02_functional_design.md` §3 (約 350 行) に集約済で、本書は以下を提供する:

1. テーブル一覧の早見表 (1 行説明)
2. 各 CLI コマンドがどのテーブルを書き換えるかのマトリクス
3. テーブル間の依存関係 (バックアップ順序 / 削除順序)
4. 想定行数オーダー (1,000 file / 10 万 file 規模)
5. `target_roots` 変更時に動くテーブル群 (`target_roots_change.md` §5.1 と接続)
6. 拡張時のガイドライン

> **真実源**: 実体スキーマは `src/feature_locator/db/migrations/versions/*.py` (Alembic) が真実源。本書と差分が出た場合は migrations 側を優先する。
>
> ⚠️ **既知の真実源不整合**: 本書 v1.2 時点で、`doc/output/02_functional_design.md` §3 の DDL 記述と migration の間に複数箇所の差異が見つかっている (`file_acls.perm` の型、`users.totp_secret(_enc)` の列名と型、`acl_cache` の物理構造、`audit_meta_log` の hash chain 有無)。本書は **migration を準拠** として記述しており、02 §3 側の修正は **TR-1 として §9 に起票** している。02 を読む際は本書 §5 の対応セクションを必ず併読すること。

---

## 2. データモデル全体図 (ERD)

> **ERD の方針**:
> - **PK / UK / FK を必ず明示** (cardinality は `||--o{` 標準記法)
> - **代表列のみ抜粋**。実装で使う全列は `doc/output/02_functional_design.md` §3 を参照 (例: `feature_mentions` の `offset_start` / `offset_end` / `matched_via` / `classifier_version` などは ERD では省略)
> - **独立テーブル** (FK を持たない `audit_meta_log` / `change_log` / `alembic_version`) は ERD 末尾の独立ブロックに分離

```mermaid
erDiagram
  USERS ||--o{ SESSIONS : has
  USERS ||--o{ AUDIT_LOG : performs
  USERS {
    int user_id PK
    string username UK
    string sid UK "Windows SID, NULL = 未マップ"
    string display_name
    string status "active/disabled (CHECK 制約)"
    string password_hash "Argon2id"
    string totp_secret "TEXT 列、DPAPI 保護下の暗号化文字列"
    int is_admin
  }
  SESSIONS {
    string session_id PK
    int user_id FK
    string token_hash
    datetime expires_at
  }

  FOLDERS ||--o{ FILES : contains
  FILES ||--o{ FEATURE_MENTIONS : has
  FEATURES ||--o{ FEATURE_MENTIONS : appears_in
  FEATURES ||--o{ FEATURE_ALIASES : has
  FEATURES ||--o{ FEATURE_COOCCURRENCE : pair_left
  FEATURES ||--o{ FEATURE_SIMILARITY : ranks
  FILES ||--o{ FILE_GROUPS : member

  FOLDERS {
    int folder_id PK
    string folder_path UK
    string label "target_roots.label"
    string folder_type "design/requirements/test/impl/other"
    bool is_old_or_archive
  }
  FILES {
    int file_id PK
    string source_path UK
    string converted_path
    int folder_id FK
    string sha256
    text body "markitdown 出力"
    string status "active/deleted"
    int classifier_category
  }
  FEATURES {
    int feature_id PK
    string canonical_name UK
    string feature_type
  }
  FEATURE_ALIASES {
    int alias_id PK
    int feature_id FK
    string alias
  }
  FEATURE_MENTIONS {
    int mention_id PK
    int feature_id FK
    int file_id FK
    string snippet
    int classifier_category
  }
  FEATURE_COOCCURRENCE {
    int feature_left FK
    int feature_right FK
    int same_file_count
    int same_folder_count
    float score
  }
  FEATURE_SIMILARITY {
    int feature_id FK
    int similar_feature_id FK
    float score
  }
  FILE_GROUPS {
    int group_id PK
    int representative_file_id FK
  }

  USERS ||--o{ FILE_ACLS : permits
  USERS ||--o{ FEATURE_ACLS : permits
  USERS ||--o{ FOLDER_ACLS : permits
  FILES ||--o{ FILE_ACLS : protects
  FEATURES ||--o{ FEATURE_ACLS : protects
  FOLDERS ||--o{ FOLDER_ACLS : protects

  FILE_ACLS {
    int acl_id PK
    int file_id FK
    string sid "Windows SID (論理参照、users.sid との物理 FK なし)"
    string perm "TEXT: 'allow' or 'deny'"
    string source "default 'ntfs'"
    datetime synced_at
  }
  FEATURE_ACLS {
    int acl_id PK
    int feature_id FK
    string sid "論理参照"
    string perm "TEXT: 'allow' or 'deny'"
    string derived_from "派生元の説明 (FR-17)"
    datetime synced_at
  }
  FOLDER_ACLS {
    int acl_id PK
    int folder_id FK
    string sid
    string perm
    int inherited
    datetime synced_at
  }
  ACL_SYNC_STATE {
    string path PK
    string ntfs_sd_hash
    datetime last_synced_at
    int drift_detected
  }
  ACL_CACHE {
    int cache_id PK
    string sid
    int file_id FK
    int can_read "0 or 1"
    datetime evaluated_at
  }
  ACL_INVALIDATION_QUEUE {
    int queue_id PK
    string sid
    int file_id
    string reason
    datetime enqueued_at
    datetime processed_at
  }

  AUDIT_LOG ||--|| AUDIT_LOG : chains
  AUDIT_LOG {
    int audit_id PK
    int user_id FK "ON DELETE SET NULL"
    string action "CHECK 制約で 19 種に限定"
    string resource_type
    int resource_id
    int allowed "0=deny, 1=allow"
    string query_hash "クエリ平文保存禁止 NFR-S-14"
    string metadata "JSON, 機密フィールドは ID のみ"
    string prev_hash "hash chain"
    string row_hash "hash chain"
    datetime ts
  }
  RAW_FTS {
    string source_path
    string content
    int file_id_fk
  }
  BODY_FTS {
    string content "trigram tokenizer"
    int file_id
  }
```

FTS5 仮想テーブル (`raw_fts`, `body_fts`) は通常 `erDiagram` の外延として扱う。`files` から **トリガ経由で同期** され、論理的に `files` の派生インデックス。

**独立テーブル (FK を持たない / 関係線を ERD に描かないもの)**:

| テーブル | 主要列 | 補足 |
|----------|--------|------|
| `audit_meta_log` | `meta_id PK`, `actor_user_id FK→users` (ON DELETE SET NULL), `action`, `target_range`, **`prev_hash`**, **`row_hash`**, `ts` | ⚠️ **hash chain を持つ** (`audit_log` と同方式)。`audit-verify` の検証対象に含まれる。「audit_log 閲覧」等のメタ操作を別系統で保護 |
| `change_log` | `log_id PK`, `run_id`, `source_path`, `change_type CHECK ('added','modified','deleted')`, `old_sha256`, `new_sha256`, `created_at` | `run_id` でグルーピング、独立履歴。FK 不要 |
| `alembic_version` | `version_num` | Alembic 自身が管理、1 行のみ |

---

## 3. テーブル早見表 (全 20 + FTS5 2 つ + システム 1 つ)

凡例:
- **Cat.** = カテゴリ (コア / ACL / 集計 / 認証 / 監査 / 履歴 / FTS5 / システム)
- **主体** = データを書き換える CLI コマンド (複数可)、または `API ランタイム` (FastAPI ハンドラ層の write)
- **想定行数** は §6 の「行数オーダー見積もり」で 1k / 10k / 100k files 規模を別途整理 (本表からは省略)

| # | テーブル名 | Cat. | 役割 (1 行) | 主体 |
|---|------------|------|-------------|------|
| 1 | `folders` | コア | target_roots 配下の各ディレクトリのメタデータ (label, 種別判定) | `scan` |
| 2 | `files` | コア | 個別ファイルの真実源。`body` 列に Markdown 化本文を保持 | `scan` (path), `convert` (body) |
| 3 | `features` | コア | 抽出された特徴 (機能) の正規化テーブル | `extract` |
| 4 | `feature_aliases` | コア | feature の別表記辞書 (FR-08) | `extract`, `calibrate-quality` |
| 5 | `feature_mentions` | コア | feature の出現箇所 (file 単位、snippet 付き) | `extract` |
| 6 | `file_acls` | ACL | (file × SID × allow/deny) の NTFS ACL 1 次データ | `acl-sync` |
| 7 | `feature_acls` | ACL | `file_acls × feature_mentions` の派生 (feature 単位の可視性)。**populate の責務は `extract`** (派生関数 `populate_feature_acls_from_intersection`)。`acl-sync` 自体は触らず、`acl-sync → extract` の順で更新する | `extract` |
| 8 | `folder_acls` | ACL | folder 単位の ACL (将来拡張、現状は補助) | `acl-sync` |
| 9 | `acl_sync_state` | ACL | NTFS Security Descriptor のハッシュ (drift 検知用) | `acl-sync` |
| 10 | `acl_cache` | ACL | L2 cache: `(sid, file_id) → can_read`、TTL 15 分 | API ランタイム |
| 11 | `acl_invalidation_queue` | ACL | L1/L2 cache 無効化のキュー | `acl-sync`, API ランタイム |
| 12 | `feature_cooccurrence` | 集計 | feature ペアの共起集計 (FR-13 類似計算の入力) | `similarity` |
| 13 | `file_groups` | 集計 | 重複/旧版判定でまとめられた file 群 (代表 file_id 持つ) | `similarity` |
| 14 | `feature_similarity` | 集計 | feature 間の類似度ランキング | `similarity` |
| 15 | `users` | 認証 | アカウント本体 (SID / TOTP secret 暗号化保管) | `user-add`, `user-disable`, `migrate-totp`, `user-totp-reset` |
| 16 | `sessions` | 認証 | 有効 session (token_hash, expires_at) | API ランタイム |
| 17 | `audit_log` | 監査 | hash chain で改竄保護された監査ログ | API ランタイム, 全 CLI |
| 18 | `audit_meta_log` | 監査 | user_add/disable/role_change 等の管理操作ログ | `user-*` CLI |
| 19 | `change_log` | **履歴** | 各 `scan` run の追加/変更/削除 file 列挙 (イベントログ) | `scan` |
| 20 | `raw_fts` | FTS5 | `files.body` 全文を unicode61 トークナイズ | `scan` / `convert` のトリガ経由で同期 |
| 21 | `body_fts` | FTS5 | `files.body` を **trigram** トークナイズ (日本語検索用、T24-AQ) | `scan` / `convert` のトリガ経由で同期 |
| 22 | `alembic_version` | システム | Alembic の現在 head リビジョン | `db-upgrade` |

> **categorize 注記**: `change_log` は「集計派生」ではなく **イベント履歴 (history)** として独立カテゴリに分類した (`feature_cooccurrence` 等の再計算可能な集計と性質が異なる)。`audit_log` / `audit_meta_log` も改竄保護される事実 / 操作ログだが、本書では「監査」を独立カテゴリに保つ。

---

## 4. CLI × テーブル変動マトリクス

各 CLI コマンドが **どのテーブルを書き換えるか** を 1 枚で把握する表。

**凡例**:
- `○` = insert/update する (write)
- `△` = 条件付き (例: 内部 scan / trigger 経由 / 一部行のみ)
- `R` = 読み取りのみ (write しない、参照のみ)
- `×` = 触らない

| CLI / テーブル | folders | files | features | feature_aliases | feature_mentions | file_acls | feature_acls | folder_acls | acl_sync_state | acl_cache | acl_invalidation_queue | feature_cooccurrence | file_groups | feature_similarity | users | sessions | audit_log | audit_meta_log | change_log | raw_fts | body_fts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `scan` | ○ | ○ (path/sha256/status) | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ | × | ○ | △ (trigger) | △ (trigger) |
| `convert` | × | ○ (body 列) | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ | × | × | △ (trigger) | △ (trigger) |
| `index` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ | × | × | △ (rebuild) | △ (rebuild) |
| `extract` | × | × | ○ | ○ | ○ | × | ○ (派生) | × | × | × | × | × | × | × | × | × | ○ | × | × | × | × |
| `similarity` | × | × | × | × | × | × | × | × | × | × | × | ○ | ○ | ○ | × | × | ○ | × | × | × | × |
| `update-wiki` | R | R | R | × | R | × | × | × | × | × | × | R | R | R | × | × | ○ | × | × | × | × |
| `acl-sync` | △ (内部 scan) | △ (内部 scan) | × | × | × | ○ (全件置換) | × | △ | ○ | △ (invalidate) | ○ | × | × | × | × | × | ○ | × | △ | × | × |
| `acl-verify` | × | × | × | × | × | R | × | × | × | R | × | × | × | × | × | × | ○ | × | × | × | × |
| `acl-drift` | × | × | × | × | × | × | × | × | R (hash compare) | × | × | × | × | × | × | × | ○ | × | × | × | × |
| `user-add` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ | × | × | ○ | × | × | × |
| `user-disable` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ (status) | △ (revoke) | × | ○ | × | × | × |
| `user-totp-reset` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ (totp_secret_enc) | × | × | ○ | × | × | × |
| `migrate-totp` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ (totp_secret_enc 再暗号化) | × | × | ○ | × | × | × |
| `audit-verify` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | R | × | × | × | × |
| `audit-purge` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ (delete old) | × | × | × | × |
| `audit-sync-anchor` | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | × | ○ (anchor 追記) | × | × | × | × |
| `calibrate-quality` | × | × | △ | △ | △ (再分類) | × | × | × | × | × | × | × | × | × | × | × | ○ | × | × | × | × |
| `db-upgrade` | △ (schema 変更) | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ | △ |
| API ランタイム | × | × | × | × | × | × | × | × | × | ○ (write-through) | ○ | × | × | × | × | ○ | ○ | × | × | × | × |

**読み方**:
- `acl-sync` の行を見れば「このコマンドは scan 込みで 6 テーブルを書き換える」が即わかる
- `feature_mentions` の列を縦に見れば「このテーブルを書き換える CLI は `extract` だけ」が即わかる
- ロールバックや差分復元の判断材料として使う

### 4.0 同時実行禁止のペア (SQLite WAL writer 排他)

SQLite WAL モードは **writer 1 / reader N** の制約があり、以下のペアを同時に走らせると後発の writer が `OperationalError: database is locked` で失敗する (`busy_timeout=30s` を超えた場合)。

| ペア | 衝突理由 | 推奨運用 |
|------|----------|----------|
| `daily` × `acl-sync` | 両者が `files` テーブルに write | daily を `Disable-ScheduledTask` で停止してから acl-sync (`target_roots_change.md` §3.3) |
| `acl-sync` × `acl-sync` (二重起動) | 全件置換が衝突 | プロセス排他フラグで未然防止 (将来課題、TR-3) |
| `scan` × `convert` | 両者が `files.body` 周辺を write | daily 内では順次実行されるが手動並走は禁止 |
| `db-upgrade` × 全 CLI | Alembic がスキーマ ALTER 中 | 必ずサービス完全停止後に実行 |
| API ランタイム × `audit-purge` | `audit_log` への並行 INSERT | サービス停止後に実行 |

`busy_timeout` 設定値は `acl_sync.md` §3.1 参照。30 秒を超えそうな長尺操作はオフライン実行 (`target_roots_change.md` §3.2) を選ぶ。

### 4.1 転置版: テーブル → 書き換える CLI (障害対応・逆引き用)

`feature_mentions` が想定外の状態になっている、`file_acls` が空になっている、等の障害時に「**誰が触ったか**」を素早く逆引きするための補助表。`R` のみは省略。

| テーブル | 書き換える CLI (○ / △) |
|----------|-------------------------|
| `folders` | `scan`, `acl-sync` (内部 scan), `db-upgrade` |
| `files` | `scan`, `convert` (body 列), `acl-sync` (内部 scan), `db-upgrade` |
| `features` | `extract`, `calibrate-quality` (△), `db-upgrade` |
| `feature_aliases` | `extract`, `calibrate-quality` (△), `db-upgrade` |
| `feature_mentions` | `extract`, `calibrate-quality` (△ 再分類), `db-upgrade` |
| `file_acls` | `acl-sync` (全件置換), `db-upgrade` |
| `feature_acls` | `extract` (派生 populate), `db-upgrade` |
| `folder_acls` | `acl-sync` (△), `db-upgrade` |
| `acl_sync_state` | `acl-sync`, `db-upgrade` |
| `acl_cache` | API ランタイム (write-through), `acl-sync` (△ invalidate), `db-upgrade` |
| `acl_invalidation_queue` | `acl-sync`, API ランタイム, `db-upgrade` |
| `feature_cooccurrence` | `similarity`, `db-upgrade` |
| `file_groups` | `similarity`, `db-upgrade` |
| `feature_similarity` | `similarity`, `db-upgrade` |
| `users` | `user-add`, `user-disable`, `user-totp-reset`, `migrate-totp`, `db-upgrade` |
| `sessions` | API ランタイム, `user-disable` (△ revoke), `db-upgrade` |
| `audit_log` | API ランタイム, **ほぼ全 CLI**, `audit-purge` (delete), `audit-sync-anchor` (anchor 追記), `db-upgrade` |
| `audit_meta_log` | `user-*` CLI, `db-upgrade` |
| `change_log` | `scan`, `db-upgrade` |
| `raw_fts` | `files` への INSERT/UPDATE/DELETE トリガ経由 (`scan`, `convert`)、`index` で rebuild |
| `body_fts` | 同上 (T24-AQ で追加) |
| `alembic_version` | `db-upgrade`, `db-downgrade` のみ |

---

## 5. テーブル群の詳細

各カテゴリの代表テーブルに絞って、**運用上知っておくべきポイントに限定**して記す。実装詳細 (CHECK 制約 / 全列定義 / INDEX 設計根拠) は `doc/output/02_functional_design.md` §3 を参照すること。本書 §5 は索引役であり、設計者は §10 の参照先を読むのが正規ルート。

### 5.1 コアデータ (`folders` → `files` → `features` → `feature_mentions`)

- **`folders`**: `target_roots[].label` が `folders.label` に格納される。フォルダの種別 (design / requirements / test / impl / other / unknown) は `folder_type` 列で保持し、`is_old_or_archive` で旧版/アーカイブを区別する (FR-23)
- **`files`**: **本サービスの中核テーブル**。`source_path` が UNIQUE 制約のキー。`status` 列は `'active' | 'deleted'` のいずれか (論理削除)。`body` 列は markitdown が変換した本文 (`raw_fts` / `body_fts` の同期元)
- **`features`**: 抽出された特徴の正規化テーブル。`canonical_name` が UNIQUE。`features.feature_id` を他テーブルが参照
- **`feature_mentions`**: feature が file のどこに出現するかの 1 件 = 1 行。`snippet` 列に前後文脈を持つ。検索結果のハイライト元

> 詳細: `doc/output/02_functional_design.md` §3.1

### 5.2 全文検索 (`raw_fts` + `body_fts` + 同期トリガ)

- **`raw_fts`**: `unicode61` tokenizer ベースの FTS5 仮想テーブル。英数字主体の検索向き。**standalone モード** (content 列を仮想テーブル自身が保持)
- **`body_fts`**: `trigram` tokenizer ベースの FTS5 仮想テーブル (T24-AQ で追加)。**日本語 3-gram 検索の主力**。同じく **standalone モード**
- どちらも `files` 本体テーブルに対する **INSERT / UPDATE / DELETE トリガ** で自動同期 (`migrations/20260514_0001` の §3.3、`migrations/20260522_0005`)
- 同期トリガがあるため、`files` を手動 UPDATE しても FTS5 は最新化される

**FTS5 standalone モードの運用上の意味**:
- `VACUUM INTO state\backups\index.db.bak` で **FTS5 仮想テーブルも完全にコピーされる** (`target_roots_change.md` §0-b バックアップ手順が正しく動く理由)
- `ALTER TABLE files ADD COLUMN ...` を実行してもトリガ定義は変わらないため、新列を FTS5 に含めたい場合は **明示的に migration で `DROP TRIGGER` → `CREATE TRIGGER`** が必要
- `INSERT INTO body_fts(body_fts) VALUES('rebuild')` で全文インデックスを **再構築** 可能 (`index` コマンドが内部でこれを呼ぶ)

> 詳細: `02_functional_design.md` §3.3 / `migrations/20260522_0005_add_body_fts_trigram.py`

### 5.3 ACL (`file_acls` / `feature_acls` / `folder_acls` / `acl_sync_state` / `acl_cache` / `acl_invalidation_queue`)

- **`file_acls`**: NTFS の各 ACE を `(file_id, sid, perm)` に展開した 1 次データ。`perm` 列は **TEXT 型で `'allow'` または `'deny'`** (migration `0001_initial_schema.py:122` 参照、bitmask ではない)。`acl-sync` で **全件置換** (差分非対応、`acl_sync.md` AS-3)
- **`feature_acls`**: `file_acls × feature_mentions` の積集合派生
  - ⚠️ **populate の責務は `extract` コマンド** (関数 `populate_feature_acls_from_intersection`)。**`acl-sync` 自体は feature_acls を直接更新しない**
  - したがって `acl-sync → extract` の順で実行する必要がある (`acl_sync.md` §3.2 方式 A の Step 1 → Step 4、`target_roots_change.md` §2.3 と整合)
  - `acl-sync` だけ走らせて `extract` を忘れると、`file_acls` は最新だが `feature_acls` は古いままになり、検索の権限フィルタが誤判定する
- **`acl_sync_state`**: 各パスの Security Descriptor ハッシュ。`acl-drift` がこれを NTFS の現値と突合し drift 検知
- **`acl_cache`**: L2 cache (15 分 TTL、`acl.l2_cache_ttl_seconds=900`)。プロセス再起動を越えて永続化される SID × file_id の判定結果
  - **物理構造**: 通常テーブル (WITHOUT ROWID **ではない**)。`cache_id INTEGER PRIMARY KEY AUTOINCREMENT` + `UNIQUE(sid, file_id)` + `FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE`
  - **GC 責務**: 古い行の削除は `AclCacheOrchestrator` が **検索クエリの遅延 GC** として実行 (`evaluated_at` が TTL を超えた行を SELECT 時に lazy DELETE)。バッチ的な全削除 GC は無く、`idx_acl_cache_evaluated` インデックスを利用して `evaluated_at < now - 900s` でクエリ可能
  - **手動 invalidate**: 全 ACL を強制再評価したいときは `DELETE FROM acl_cache` (TRUNCATE 相当) + `DELETE FROM acl_invalidation_queue` を実行。`target_roots_change.md` §7.0 緊急除外 Step 5 と同手順
- **`acl_invalidation_queue`**: cache 無効化キュー。`acl-sync` 完了時、L1/L2 から削除すべき (sid, file_id) を enqueue。**部分インデックス `idx_acl_queue_pending` WHERE processed_at IS NULL** で未処理行のみ高速参照

> 詳細: `02_functional_design.md` §3.2 / `acl_sync.md` §2.1-2.2 / `target_roots_change.md` §2.3

### 5.4 集計・派生 (`feature_cooccurrence` / `file_groups` / `feature_similarity`)

- **`feature_cooccurrence`**: feature ペアの共起カウント。`same_file_count` / `same_folder_count` / `score` を持つ
- **`file_groups`**: 重複/旧版判定でまとめた file 群。`representative_file_id` が代表 (FR-05)
- **`feature_similarity`**: feature 間の top-K 類似度ランキング。検索の "similar features" 機能の入力
- すべて `similarity` コマンドで **全件再計算** される (差分対応なし)

> 詳細: `02_functional_design.md` §3.4

### 5.5 認証 (`users` / `sessions`)

- **`users`**: アカウント本体
  - `username TEXT NOT NULL UNIQUE` / `sid TEXT UNIQUE` (Windows SID、NULL は未マップで全クエリ 403)
  - `password_hash`: Argon2id ハッシュ
  - **`totp_secret`**: ⚠️ **TEXT 型** で DPAPI 保護下の暗号化文字列を格納 (migration `0001_initial_schema.py:333` 参照、列名は `totp_secret_enc` ではない / BLOB ではない)。`migrate-totp` で再暗号化
  - `status`: CHECK 制約で `active | disabled` のいずれか (migration line 340)
  - `is_admin`, `lockout_until`, `failed_attempts` 等の補助列
- **`sessions`**: 有効 session
  - `session_id TEXT PRIMARY KEY` (暗号学的乱数文字列、生 token は DB に残さない)
  - `token_hash` / `csrf_token_hash` / `expires_at` / `last_totp_at` / `step_up_verified_at` (NFR-S-26 step-up MFA grace 検査用)
- DPAPI 鍵紛失時の挙動は `dpapi_key_rotation.md` 参照 (users 全件再 enrollment が必要)

> 詳細: `02_functional_design.md` §3.5

### 5.6 監査 (`audit_log` / `audit_meta_log` / `change_log`)

- **`audit_log`**:
  - ⚠️ **hash chain で改竄保護される**。`prev_hash` + 行内容で `row_hash` を計算 → 次行の `prev_hash` に連結。手動 INSERT は chain を切断するため絶対禁止 (`target_roots_change.md` §3.4 と同制約)
  - `action` 列は **CHECK 制約で 19 種に限定** (migration `0001_initial_schema.py:381-387`、リビジョン `0002` で `CALIBRATE_QUALITY` 追加)。新 action 追加は migration が必須
  - `query_hash` 列にクエリのハッシュのみ保存 (NFR-S-14 平文保存禁止)
  - `feature-locator audit-verify` で chain 検証可能
- **`audit_meta_log`**:
  - ⚠️ **こちらも hash chain を持つ** (`prev_hash` / `row_hash` 列、migration `0001_initial_schema.py:401-402`)。`audit_log` の閲覧操作等を別系統で保護することで、「audit_log 自身の閲覧を audit_log に書くと chain が無限に伸びる」循環を防ぐ
  - `audit-verify` の検証対象に **含まれる** (audit_log と audit_meta_log の両 chain を独立検証)
- **`change_log`**: `scan` run ごとの追加/変更/削除 file の列挙。`run_id` でグルーピング。`change_type` は CHECK 制約で `added | modified | deleted` に限定 (`old_sha256` / `new_sha256` 含む)

**`audit-purge` と `audit-sync-anchor` の運用順序** ⚠️:
- `audit-purge` で古い行を削除すると、purge 範囲の `row_hash` 連鎖が局所的に切断される (削除済 ID 以前は chain を辿れなくなる)
- **purge 前に必ず `audit-sync-anchor` を実行**し、purge 範囲の終端 `row_hash` を外部 anchor (ファイル / 別 DB) に書き出す。これがないと「purge 後に過去の改竄を検出できない」状態になる
- 詳細手順は `dpapi_key_rotation.md` Phase A-1 と本書 §10 参照先 (`02_functional_design.md` §3.6)

> 詳細: `02_functional_design.md` §3.6 / `dpapi_key_rotation.md` Phase A-1

---

## 6. 行数オーダー見積もり

将来の容量計画とパフォーマンス予測のため。実値は T22 deployment report (`doc/output/52_t22_deployment_report.md`) と NFR-P-04 を参照。

| テーブル | 1k files | 10k files | 100k files | 増分傾向 |
|----------|----------|-----------|------------|----------|
| `folders` | 50-500 | 500-5k | 5k-50k | files に比例 (深さによる) |
| `files` | 1,000 | 10,000 | 100,000 | 線形 |
| `features` | 100-1,000 | 500-5,000 | 1k-20k | サブ線形 (ある程度で飽和) |
| `feature_mentions` | 5k-50k | 50k-500k | 500k-5M | **超線形** (mentions / file が増える) |
| `file_acls` | 3k-5k | 30k-50k | 300k-500k | files × 平均 ACE 数 (3-5) |
| `feature_acls` | 100-5k | 500-50k | 1k-500k | features × アクセス可能 SID 数 |
| `acl_cache` | 動的 | 動的 | 動的 | アクセス頻度依存 (TTL 15 分で自然減衰) |
| `feature_cooccurrence` | 数千 | 数万 | 数十万 | features^2 の疎密度 |
| `feature_similarity` | features × 10 | 同 | 同 | top-K で頭打ち |
| `audit_log` | 1k-100k/日 | 同 | 同 | リクエスト数依存 |
| `raw_fts` / `body_fts` | files と同じ仮想 | 同 | 同 | files 本体に従属 |

> **メモリ / ディスク見積**: 10 万 files 規模では `state/index.db` が 5-20GB に達する想定。`feature_mentions` と `body_fts` が支配的。SSD 推奨。
>
> **FTS5 トークン辞書のサイズ寄与**: `body_fts` は trigram tokenizer のため、日本語本文では **生の `files.body` サイズの 2-5 倍** のインデックス領域を消費する (各 3-gram が固有エントリ)。例: `body` 合計 1GB → `body_fts` 2-5GB。10 万 files の本文密度が高い場合、`body_fts` が DB 全体の **最大寄与テーブル** になりうる。容量計画時は `du` 相当で per-table サイズを測ること:
> ```powershell
> sqlite3 state\index.db "SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name ORDER BY bytes DESC"
> ```

---

## 7. `target_roots` 変更時のテーブル連動

`target_roots_change.md` §5.1 期待値マトリクスを **テーブル粒度で展開** した版。「あるユースケースを実行すると、どのテーブルがどう変動するか」が 1 表で分かる。

> ⚠️ **本表は方向性のみ示す**。定量的な増減 (±N%、±絶対値、平均 ACE 数) は **`target_roots_change.md` §5.1 を真値とする**。本表と差異が出た場合は §5.1 を優先すること。
>
> **シンボル統一**:
> - `+` = 増える / `−` = 減る / `±0` = 入れ替わるが総数不変 / `不変` = 変動なし
> - `(派生)` = 派生 populate ロジック (`populate_feature_acls_from_intersection` 等) による副次的変動
> - `(trigger)` = `files` の INSERT/UPDATE/DELETE トリガ経由の同期
> - `(invalidate)` = cache 無効化 (内容は変わらず、エントリが消える)

| ユースケース | folders | files | feature_mentions | file_acls | feature_acls | feature_cooccurrence | feature_similarity | raw_fts / body_fts | acl_cache |
|--------------|---------|-------|------------------|-----------|--------------|-----------------------|---------------------|---------------------|-----------|
| A 追加 | + | + (status=active) | + | + | + (派生) | 再計算 | 再計算 | + (trigger) | (invalidate) |
| B 削除 | 不変 | − (status='deleted') | 不変 | − | − (派生) | 再計算 | 再計算 | − (trigger) | (invalidate) |
| C 移転 | + (新 root のみ) | ±0 (新 + 旧 deleted) | ±0 | ±0 (新 + 旧 deleted) | ±0 (派生) | 再計算 | 再計算 | ±0 (trigger) | (invalidate) |
| D ラベル | label 列のみ更新 | 不変 | 不変 | 不変 | 不変 | 不変 | 不変 | 不変 | 不変 |
| E 一時除外 | 不変 | − (status='deleted') | 不変 | − | − (派生) | 派生再計算 | 再計算 | − (trigger) | (invalidate) |
| F 拡張子追加 | 不変 | + | + | + | + (派生) | 再計算 | 再計算 | + (trigger) | (invalidate) |
| F 拡張子削除 | 不変 | − (status='deleted') | 不変 | − | − (派生) | 派生再計算 | 再計算 | − (trigger) | (invalidate) |
| G 永続除外 | E と同じ (記録: permanent フラグ) | E と同じ | E と同じ | E と同じ | E と同じ | E と同じ | E と同じ | E と同じ | E と同じ |

> **対応 CLI チェーン**: 各ユースケースで必要な CLI 順序は `target_roots_change.md` §2.3 (Step 1〜7) と §4.1 を参照。
>
> **G の補足**: テーブル変動は E と同一だが、サインオフ証跡 (`state/signoff/<ts>/`) の JSON に `permanent: true` を記録する点で E と区別される。

---

## 8. バックアップ / リストア依存順序

`dpapi_key_rotation.md` Phase D (再構築) や `target_roots_change.md` §7.2 (DB ロールバック) で参考にする **テーブル間依存**。Alembic の初期 migration (`20260514_0001_initial_schema.py`) の `op.create_table` 順序と一致する。

### 8.1 作成順 (Alembic リビジョン単位)

実装の真実源である Alembic migration ファイルに即した順序。`alembic upgrade head` を空 DB に走らせると以下の順で作成される。

**リビジョン `20260514_0001_initial_schema` (1〜20)**:

| # | テーブル | 主な依存 |
|---|----------|----------|
| 1 | `folders` | (なし) |
| 2 | `files` | folder_id → folders |
| 3 | `features` | (なし) |
| 4 | `feature_aliases` | feature_id → features |
| 5 | `file_acls` | file_id → files, sid → users.sid (※users 未作成だが SID は文字列、論理参照のみ) |
| 6 | `feature_acls` | feature_id → features |
| 7 | `folder_acls` | folder_id → folders |
| 8 | `acl_sync_state` | (なし) |
| 9 | `acl_cache` | (なし、論理参照のみ) |
| 10 | `acl_invalidation_queue` | (なし) |
| 11 | `raw_fts` (FTS5 virtual) | `files.body` をトリガで同期 |
| 12 | `feature_mentions` | feature_id → features, file_id → files |
| 13 | `feature_cooccurrence` | feature_left / feature_right → features |
| 14 | `file_groups` | representative_file_id → files |
| 15 | `feature_similarity` | feature_id → features |
| 16 | `users` | (なし) |
| 17 | `sessions` | user_id → users |
| 18 | `audit_log` | user_id → users (論理) |
| 19 | `audit_meta_log` | (なし、actor_user_id は論理参照のみ) |
| 20 | `change_log` | (なし、run_id でグルーピング) |

**リビジョン `20260515_0002_audit_action_calibrate_quality`**: `audit_log` を SQLite 制約上の制約で再作成 (CHECK 制約 `action IN (...)` に CALIBRATE_QUALITY を追加)

**リビジョン `20260515_0003_add_audit_viewer_role`**: `users.role` 関連列の追加 (audit_viewer ロール対応)

**主要二次インデックス (リビジョン 0001 で作成、スロークエリ調査の出発点)**:

| インデックス名 | テーブル | 列 | カバー条件 |
|----------------|----------|----|-----------|
| `idx_folders_label` | folders | `(label)` | target_roots.label による絞り込み |
| `idx_files_folder` | files | `(folder_id)` | folder × files JOIN |
| `idx_files_sha256` | files | `(sha256)` | 重複検知 / 同一内容判定 |
| `idx_files_modified` | files | `(modified_at)` | 変更時刻ソート |
| `idx_files_category` | files | `(classifier_category)` | 分類別絞り込み |
| `idx_features_type` | features | `(feature_type)` | feature_type 絞り込み |
| `idx_aliases_alias` | feature_aliases | `(alias)` | エイリアス検索 |
| `idx_file_acls_sid` | file_acls | `(sid)` | SID 別の可視 file 抽出 (ACL クエリの中核) |
| `idx_feature_acls_sid` | feature_acls | `(sid)` | SID 別の可視 feature 抽出 |
| `idx_acl_cache_sid` | acl_cache | `(sid)` | L2 cache lookup |
| `idx_acl_cache_evaluated` | acl_cache | `(evaluated_at)` | TTL 超過行の GC |
| `idx_acl_queue_pending` | acl_invalidation_queue | `(queue_id) WHERE processed_at IS NULL` | **部分インデックス**、未処理キューのみ高速参照 |
| `idx_mentions_feature` | feature_mentions | `(feature_id)` | feature → mentions JOIN |
| `idx_mentions_file` | feature_mentions | `(file_id)` | file → mentions JOIN |
| `idx_cooc_left` / `idx_cooc_right` / `idx_cooc_score` | feature_cooccurrence | 各々 | 共起ペア検索とスコアソート |
| `idx_similarity_feature` | feature_similarity | `(feature_id, score DESC)` | 類似上位 K 取得 |
| `idx_users_sid` / `idx_users_status` | users | 各々 | SID 検索 / 状態フィルタ |
| `idx_sessions_user` / `idx_sessions_expires` | sessions | 各々 | session lookup / 期限切れ GC |
| `idx_audit_user` / `idx_audit_action` / `idx_audit_ts` | audit_log | `(user_id, ts DESC)` 等 | 監査検索 (時系列降順) |

**リビジョン `20260517_0004_search_indexes` で追加**:

| インデックス名 | テーブル | 列 | 目的 |
|----------------|----------|----|------|
| `idx_features_lower_name` | features | `LOWER(canonical_name)` | 大文字小文字無視の検索高速化 |
| `idx_mentions_feature_file` | feature_mentions | `(feature_id, file_id)` 複合 | mention の feature×file JOIN 高速化 |

**リビジョン `20260522_0005_add_body_fts_trigram` (21)**:

| # | テーブル | 主な依存 |
|---|----------|----------|
| 21 | `body_fts` (FTS5 virtual, trigram tokenizer) | `files.body` をトリガで同期 |

**システム表**:

| # | テーブル | 補足 |
|---|----------|------|
| 22 | `alembic_version` | Alembic 自身が作成・管理 |

> **トリガ順序の注意**: `raw_fts` と `body_fts` の同期トリガは `files` テーブルの INSERT/UPDATE/DELETE をフックする。リビジョン 0005 適用時、既存 `files.body` の本文を `body_fts` に初期 populate する処理が走る (`migrations/20260522_0005_add_body_fts_trigram.py` 参照)。

### 8.2 削除順 (子 → 親、TRUNCATE 時)

作成順の逆。`audit_log` は hash chain 保護のため、**削除には別 Runbook (`audit-purge`) が必要**。本書の手順では触らない。

### 8.3 単独 DB ファイルバックアップ (推奨)

SQLite は単一ファイル DB のため、**`VACUUM INTO` でオンラインバックアップ** が最も安全。`Copy-Item` はホットコピーで WAL/SHM 不整合のリスクあり。

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; sqlite3.connect('state/index.db').execute(\"VACUUM INTO 'state/backups/index.db.bak'\").close()"
sqlite3 state\backups\index.db.bak "PRAGMA integrity_check"   # 'ok' を確認
```

詳細は `target_roots_change.md` §0-b。

---

## 9. 拡張時のガイドライン (新規テーブル追加)

新規テーブルを追加する PR を出す前に確認すべき項目:

1. **Alembic リビジョン作成**: `alembic revision -m "<short_desc>"` で空 migration 生成 → `upgrade()` / `downgrade()` を埋める
2. **`02_functional_design.md` §3 に追記**: 該当カテゴリ (3.1〜3.6) に DDL を追加。本書 §3 早見表にも 1 行追加
3. **04_architecture.md §10 ERD 更新**: Mermaid `erDiagram` に追加 (リレーションが既存テーブルと張られる場合)
4. **CLI マトリクス更新 (本書 §4)**: 新テーブルを書き換える CLI を明示
5. **ACL の絡みを確認**: 新テーブルが file / feature に紐付くなら、`file_acls` / `feature_acls` 経由のフィルタが必要か検討 (NFR-S-10 「ACL を集約前に適用」を満たすか)
   - 5a. **`feature_acls` 派生ロジックの更新**: 新テーブルが feature や file と JOIN される検索クエリに登場するなら、`populate_feature_acls_from_intersection` の対象範囲を見直す
   - 5b. **`acl_cache` の cache key 設計**: 新テーブルが ACL 判定に関わるなら、L2 cache の `(sid, file_id)` キーで賄えるか、新キー (例: `(sid, new_table_id)`) が必要か検討
6. **`raw_fts` / `body_fts` への影響**: 新テーブルが本文を持つ場合、FTS5 同期トリガを足すか検討
7. **`audit_log` への影響**: 新テーブルの write 操作を `action` で表現できるか、`audit-verify` で chain を保てるか
8. **行数オーダー見積を本書 §6 に追加**: 1k / 10k / 100k files 規模での想定行数
9. **テスト**: `tests/unit/db/migrations/` に migration テスト、`tests/integration/` で実 SQL 動作確認
10. **Runbook 更新**: `target_roots_change.md` §5.1 / §7 / 本書 §7 に影響あれば反映

これらを満たした上で PR を出すこと。

### 9.X 既知の真実源不整合 (本書から起票する Follow-up)

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| TR-DM-1 | `doc/output/02_functional_design.md` §3 の DDL と Alembic migration の間に複数の差異 (`file_acls.perm` の INTEGER bitmask 表記、`users.totp_secret_enc BLOB` 表記、`acl_cache` の WITHOUT ROWID 表記、`audit_meta_log` の hash chain 列の有無) | 02 §3 DDL を migration 準拠に書き直す。本書 v1.2 はすべて migration に揃えた | High |
| TR-DM-2 | `feature_similarity` の PK 列名が ERD / DDL / migration で 3 通り存在 (`feature_id+similar_feature_id` / `similarity_id`+UNIQUE / `feature_left+feature_right`) | 実装側を統一し、本書 ERD と 02 §3 DDL を揃える | Medium |
| TR-DM-3 | 本書の保守性: 新規テーブル追加時に §3 / §4 / §4.1 / §7 / §8 の 5 箇所更新が必要。`data_model.yaml` を真実源にして本書を Jinja 生成する自動化が将来必要 | `scripts/render_data_model.py --schema data_model.yaml` を将来実装 | Low |
| TR-DM-4 | drift 検知 CI: 本書と migrations のドリフトを CI で機械検出する仕組みが無い | `scripts/check_schema_drift.py` を実装、CI で実行。本書末尾に最終照合日時を自動追記 | Medium |
| TR-DM-5 | データサイズ実測値の収集: 本書 §6 の見積もりは仮定値ベース。本番 / staging の実値を `dbstat` で定期収集し、本書 §6 を四半期ごとに更新する仕組みが無い | `scripts/collect_dbstat.py` を実装、Prometheus or 静的 JSON に export | Low |

---

## 10. 参照

### 詳細仕様 (本書より深い情報)

- **`doc/output/02_functional_design.md` §3 スキーマ DDL** — 各テーブルの `CREATE TABLE` 文、CHECK 制約、INDEX 定義の真実源 (`§3.7` で Alembic / PRAGMA も網羅)
- **`doc/output/04_architecture.md` §10 概念データモデル (ERD)** — アーキテクチャ俯瞰用 ERD と層構成上の位置づけ
- **`src/feature_locator/db/migrations/versions/*.py`** — 実体スキーマの真実源 (Alembic)。本書と差分が出たらこちらを優先
- **`src/feature_locator/db/raw/*.py`** — 各テーブルの repository 層実装

### Runbook (運用手順)

- **`doc/runbooks/target_roots_change.md`** — `target_roots` / `include_extensions` / `exclude_dirs` 変更時の運用手順 (本書 §7 と接続)
- **`doc/runbooks/acl_sync.md`** — ACL 同期 (`file_acls` 全件置換) の運用手順 (本書 §5.3 と接続)
- **`doc/runbooks/dpapi_key_rotation.md`** — DPAPI 鍵紛失時の DB 再構築 (本書 §5.5, §8 と接続)
- **`doc/runbooks/preflight_checks.md`** — 本番デプロイ前の健全性チェック

### アーキテクチャ

- **`doc/architecture/folder_structure.md`** — リポジトリ全体のフォルダ構成 (`state/` vs `config/` の責務境界)
- **`doc/architecture/external_access_policy.md`** — 外部アクセス遮断ポリシー (codex CLI の境界、本書とは別軸)

---

*Runbook 起票: T24-BA (2026-05-23) / 運用者向けデータ構造リファレンス策定*

---

## 変更履歴

| 版 | 日付 | 変更内容 | レビュー |
|----|------|----------|----------|
| v1.0 | 2026-05-23 | 初版 (T24-BA) | — |
| v1.1 | 2026-05-23 | DR Round 1 (system-architect) 反映: §2 ERD 方針宣言 (PK/UK/FK 明示、代表列のみ) + 独立テーブル (audit_meta_log / change_log / alembic_version) を分離ブロック / §3 早見表に `change_log` を「履歴」カテゴリへ移動・想定行数列を削除 (§6 に統合)・凡例で主体に API ランタイム表記を明示 / §3 row 7 `feature_acls` の populate 責務が `extract` であることを強調 / §4 凡例に `R` (read-only) を追加し、`update-wiki` / `acl-verify` / `acl-drift` / `audit-verify` の read を反映 / §4.1 転置版マトリクス (テーブル → 書き換える CLI) を補助表として追加 / §5 冒頭で「運用上のポイントに限定」を再宣言 / §5.3 `acl-sync → extract` の順序必須を明示 / §7 連動表に方向性宣言 + シンボル統一 + G の補足 (permanent フラグ) / §8.1 を Alembic リビジョン単位で書き直し / §9 拡張ガイドに `feature_acls` 派生 / `acl_cache` キー設計 (5a/5b) を追加 | system-architect |
| v1.2 | 2026-05-23 | DR Round 2 (database-reviewer) 反映 — 公開可能水準: ▼Must▼ migration を真実源として ERD と §5 全面突合修正 — USERS.totp_secret (TEXT, DPAPI 保護下文字列、`totp_secret_enc` ではない) / FILE_ACLS.perm (`'allow'/'deny'` の TEXT、bitmask ではない) / ACL_CACHE (通常テーブル、`cache_id PK`、WITHOUT ROWID ではない) / AUDIT_META_LOG (hash chain 列を持つ、`audit-verify` 検証対象) ▼Should▼ §5.2 FTS5 standalone モード明示 + VACUUM INTO 対応 + 再構築コマンド / §5.3 acl_cache の lazy GC 責務 + 手動 invalidate 手順 / §5.6 audit-purge と audit-sync-anchor の運用順序 ⚠️ / §8.1 主要二次インデックス 20+ 個を一覧化 (列順・用途付き) ▼Could▼ §4.0 同時実行禁止のペア (writer 排他) / §6 FTS5 トークン辞書サイズ寄与 (生 body の 2-5 倍) ▼§9.X▼ 既知の真実源不整合を TR-DM-1〜TR-DM-5 として明示起票 (02 §3 修正、データドリフト CI、自動生成、dbstat 計測) / §1 真実源宣言を強化し v1.2 が migration 準拠であることを宣言 | database-reviewer |
