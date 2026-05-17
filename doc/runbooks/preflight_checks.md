# Runbook: 本番デプロイ Pre-flight Check (T24-E)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-PREFLIGHT-001 |
| 対象 | Feature Locator 全環境 (本番 / staging / dev) |
| 初版発行日 | 2026-05-17 (T24-E, Issue #1 対応) |
| 適用契機 | 本番デプロイ (新規 / バージョンアップ) / staging 再構築 / DB 再構築 |
| 想定所要時間 | 約 10 分 (全項目シリアル実行) |
| 関連 | `doc/output/53_t24c_serve_verification.md` Issue #1 / `doc/output/52_t22_deployment_report.md` / `doc/runbooks/t22_nfr_handoff.md` |

---

## 1. 目的

Feature Locator の本番昇格・サービス起動の **直前** に必ず実施する事前確認を集約する。本 Runbook は **T24-C 検証で発見された Issue #1** (alembic migration 未適用による `feature-locator user-list` 起動失敗) を再発させないことを最優先目的とする。

各 Step は **「失敗したら起動を中止」する Gate** として運用する。1 つでも FAIL があれば本番昇格不可。

---

## 2. Pre-flight チェックリスト サマリ

| # | 項目 | 必須/推奨 | 失敗時の影響 |
|---|------|-----------|--------------|
| 1 | DB Migration 適用 (`alembic upgrade head`) | **必須** | CLI / API 全般が `OperationalError: no such column` で起動不能 |
| 2 | Migration revision 確認 (`alembic current`) | **必須** | Step 1 の二重検証。head 不一致なら即停止 |
| 3 | pywin32 (win32crypt) 利用可否 | **必須** (本番) | TOTP secret の DPAPI ラップ不可 → admin 認証完全不能 |
| 4 | config 読み込み + 構文検証 | **必須** | サービス起動後に typed error。事前に検出する |
| 5 | ACL 同期実施・テーブル件数確認 (`file_acls` > 0 かつ `feature_acls` > 0) | **必須** | 同期未実施だと全検索結果が 0 件になる。詳細は `doc/runbooks/acl_sync.md` |
| 6 | サービス起動 + `/health` 200 OK | **必須** | uvicorn 起動失敗 / port 衝突 / 依存欠落の検出 |
| 7 | スモーク CLI (`user-list`) | **必須** | DB 接続 / 認証 schema 動作の最終確認 |

詳細手順は §3 以降を参照。

---

## 3. Step 1: DB Migration 適用 (必須) — **Issue #1 対応の中核**

### 3.1 何をするか

`alembic upgrade head` で `src/feature_locator/db/migrations/versions/` 配下の全 revision を適用する。これは **Feature Locator のあらゆる CLI / API より先に実行する必要がある**。

```powershell
$env:PYTHONUTF8 = "1"
cd C:\work\llmwiki   # リポジトリのデプロイ先
.\.venv\Scripts\python.exe -m alembic upgrade head
```

`make` が利用できる環境では同等のラッパを使用してよい。

```powershell
make db-upgrade
```

### 3.2 期待出力

```
INFO  [alembic.runtime.migration] Context impl SQLiteImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade <prev> -> 0003_add_audit_viewer_role, ...
```

エラーなく終了し exit code が `0` であること。

### 3.3 失敗時のリカバリ手順

1. **現在の revision を確認**

   ```powershell
   .\.venv\Scripts\python.exe -m alembic current
   ```

   出力例:

   ```
   0002_audit_action_calibrate_quality (head)
   ```

   `0003_add_audit_viewer_role` 未適用の場合はこの出力になる (Issue #1 の状況)。

2. **個別 revision を順次適用**

   一括 `upgrade head` が途中で失敗した場合、原因 revision を特定するため 1 つずつ適用する:

   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade 0003_add_audit_viewer_role
   ```

3. **DB ファイルの権限 / ロック確認**

   - `state/index.db` を他プロセス (uvicorn / pytest) が掴んでいないか確認 (`Get-Process python` → 該当 PID を停止)。
   - `state/` ディレクトリへ書き込み権限があるか確認 (`Test-Path -Path state -PathType Container`)。

4. **DB ファイル破損が疑わしい場合**

   バックアップから復旧してから upgrade を再試行する (`doc/runbooks/dpapi_key_rotation.md` Phase A-2 と同手順)。

### 3.4 やってはいけないこと

- `alembic downgrade` を本番で実行する (forward-only 運用、`doc/runbooks/t22_nfr_handoff.md` §6.1 参照)。
- migration 適用前に `feature-locator` の任意のサブコマンドを実行する (Issue #1 を再発させる)。
- DB ファイルを手作業で編集する。

---

## 4. Step 2: Migration revision の検証 (必須)

Step 1 の成功を **独立コマンドで二重検証** する。Step 1 のログ目視だけだと「head に到達したつもりだが実は失敗していた」検知漏れが起きる (Issue #1 の根本原因)。

```powershell
.\.venv\Scripts\python.exe -m alembic current
```

または

```powershell
make db-current
```

### 4.1 期待出力 (2026-05-17 時点の head)

```
0003_add_audit_viewer_role (head)
```

末尾に `(head)` が付与されること、リビジョン ID が `src/feature_locator/db/migrations/versions/` 配下の **最新ファイル名と一致** することを確認する。

### 4.2 head リビジョンの確認方法

最新ファイルを列挙して比較する:

```powershell
Get-ChildItem src\feature_locator\db\migrations\versions\*.py |
    Sort-Object Name | Select-Object -Last 1
```

出力ファイル名 (`20260515_0003_add_audit_viewer_role.py`) と `alembic current` の revision が **同じ revision ID** であることを目視確認する。

### 4.3 不一致時の対応

| 観測 | 一次対応 |
|------|----------|
| `alembic current` が空 (revision 未記録) | `state/index.db` が新規 / 別 DB を参照。`alembic.ini` の `sqlalchemy.url` と `FL_INDEX_DB` を確認 |
| revision が古い (例 `0002_*`) | Step 1 を再実行。失敗するなら §3.3 リカバリへ |
| `(head)` 表記がない | 複数 head 競合の可能性。`alembic heads` で確認し、merge revision の追加を検討 |

---

## 5. Step 3: pywin32 (win32crypt / win32security) 利用可否 (必須・本番)

### 5.1 何をするか

TOTP secret を DPAPI で暗号化保管する `DpapiCredentialProvider`、および NTFS ACL を取得する `NtfsAclProvider` が利用可能なことを確認する。`FL_ENV=production` で起動する場合、`_require_production_dpapi()` が pywin32 未導入を検知して `RuntimeError` で停止する。

**1 行ヘルスチェック (DPAPI + NTFS ACL):**

```powershell
.\.venv\Scripts\python.exe -c "import win32crypt, win32security, ntsecuritycon; print('pywin32 OK', win32crypt.__file__)"
```

**DPAPI ラウンドトリップ確認 (import が通っても DPAPI master key 不備で protect が失敗するケースを検出):**

```powershell
.\.venv\Scripts\python.exe -c "from feature_locator.infrastructure.credential.dpapi_provider import DpapiCredentialProvider; p = DpapiCredentialProvider(); plain = b'preflight-check'; assert p.unprotect(p.protect(plain, scope='machine')) == plain; print('DPAPI roundtrip OK')"
```

### 5.2 期待出力

```
pywin32 OK C:\work\llmwiki\.venv\Lib\site-packages\win32\win32crypt.pyd
DPAPI roundtrip OK
```

`win32crypt.__file__` のパスが **venv 配下** (`.venv\Lib\site-packages\win32\`) を指していること。global Python / conda 配下を指していた場合は `doc/runbooks/pywin32_setup.md` §7.2 / §7.3 を参照。

### 5.3 失敗時の対応 (要約)

```powershell
.\.venv\Scripts\pip.exe install -e ".[windows]"
# pywin32 の DLL 登録 (管理者 PowerShell が必要)
.\.venv\Scripts\python.exe .\.venv\Scripts\pywin32_postinstall.py -install
```

詳細手順とトラブルシュート (post-install 非管理者実行 / conda 衝突 / venv-global 混在 / Python マイナーアップグレード / Defender 隔離 / `migrate-totp` ガード) は **`doc/runbooks/pywin32_setup.md`** に集約する。本 Step で 1 つでも FAIL した場合は Pre-flight を中断し、pywin32_setup.md §4〜§7 を順に実施してから本 Step を再実行する。

### 5.4 関連

- `doc/runbooks/pywin32_setup.md` (T24-G、pywin32 セットアップ詳細手順、Issue #4 対応の中核)
- `doc/output/53_t24c_serve_verification.md` Issue #4 (pywin32 未インストールによる本番 guard 抵触)
- `doc/runbooks/dpapi_key_rotation.md` (DPAPI 失効時の復旧)

---

## 6. Step 4: config 読み込み + 構文検証 (必須)

### 6.1 何をするか

`config/default.yaml` (または本番用 config) を Python の YAML parser でロードし、`target_roots` / `acl.fail_mode` / `llm.azure_endpoint` 等の主要キーが揃っていることを確認する。

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from feature_locator.config import load_config; c = load_config(Path('config/default.yaml')); print('OK', c.target_roots)"
```

### 6.2 期待出力

```
OK [WindowsPath('C:/work/stamp'), WindowsPath('C:/work/onecome'), WindowsPath('E:/漫画')]
```

### 6.3 失敗時の対応

- YAML 構文エラー (`yaml.YAMLError`): インデント / コロン後の空白を確認。
- `KeyError`: 必須キー欠落。`config/default.yaml` のテンプレートと差分を取る (`git diff origin/main -- config/`)。
- 文字化け (`UnicodeDecodeError: 'cp932'`): `PYTHONUTF8=1` の export 漏れ。本 Runbook §3.1 と同様に環境変数を再設定。

---

## 7. Step 5: ACL 同期 + テーブル件数確認 (必須)

### 7.1 何をするか

`feature_acls` / `file_acls` テーブルが空のままサービスを起動すると、ACL middleware が `visible_file_ids=set()` を渡すため検索結果がすべて 0 件になる (Issue #3、本 Runbook の対象。詳細手順 / 切り分け / トラブルシュートは `doc/runbooks/acl_sync.md` を参照)。

本 Runbook では **存在確認のみ** を Gate として実施する。同期処理そのものの実行 (`feature-locator acl-sync ...`) と再現性の高い検証は `doc/runbooks/acl_sync.md` §3〜§4 に集約されている。

```powershell
.\.venv\Scripts\python.exe scripts\check_acl_synced.py --db state\index.db
```

または直接 SQL で:

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('state/index.db'); print('feature_acls', c.execute('SELECT count(*) FROM feature_acls').fetchone()[0]); print('file_acls', c.execute('SELECT count(*) FROM file_acls').fetchone()[0])"
```

### 7.2 期待出力 (260 features の本番想定データの場合)

`scripts/check_acl_synced.py` 経由:

```json
{"ok": true, "files_active": 1000, "file_acls": 4500, "feature_acls": 280, "acl_sync_state": 1000, ...}
```

直接 SQL の場合:

```
feature_acls 260 以上
file_acls 1000 以上
```

`ok=false` または count=0 の場合は **ACL 同期未実施**。**本 Runbook はここで止まる**。`doc/runbooks/acl_sync.md` §3 標準運用フローを実施したのち、本 Step に戻って再確認する。

### 7.3 関連

- `doc/runbooks/acl_sync.md` (ACL 同期そのものの実行 / 検証 / トラブルシュート、T24-F)
- `scripts/check_acl_synced.py` (本 Step を自動化、PASS=0 / FAIL=1)

---

## 8. Step 6: サービス起動 + `/health` 200 OK (必須)

### 8.1 何をするか

uvicorn を起動し、`/health` エンドポイントが 200 OK を返すことを確認する。

```powershell
# 別ターミナルで起動
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m feature_locator.cli serve `
    -c config/default.yaml `
    --host 127.0.0.1 --port 8443 `
    --db state/index.db
```

別ターミナルから:

```powershell
curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:8443/health
```

### 8.2 期待出力

```
200
```

レスポンス body (`-o NUL` を外したとき):

```json
{"status":"ok","component":"feature-locator-api"}
```

### 8.3 失敗時の対応

| 観測 | 一次対応 |
|------|----------|
| `connection refused` | uvicorn が立ち上がっていない。起動ログで `Application startup complete` を確認 |
| 404 | `/health` ルート未登録。`src/feature_locator/api/handlers/health.py` の router 登録を確認 |
| 500 | 起動ログを確認。DB migration 未適用 (§3) の可能性が最も高い |
| Port 衝突 | `Get-NetTCPConnection -LocalPort 8443` で占有プロセスを確認 |

### 8.4 関連

- `/healthz` および `/metrics` は **未実装** (`doc/output/53_t24c_serve_verification.md` Issue #5)。本 Runbook では `/health` のみを確認する。

---

## 9. Step 7: スモーク CLI (`user-list`) (必須)

### 9.1 何をするか

DB スキーマと認証関連テーブルが揃っていることを **CLI 経由で最終確認** する。Step 1〜2 の migration が確実に適用されていれば成功する。Issue #1 の症状を直接検出するための gate。

```powershell
.\.venv\Scripts\python.exe -m feature_locator.cli user-list --db state/index.db
```

`--db` を省略すると `alembic.ini` 等の既定 DB が解決される。本番では明示が推奨。

### 9.2 期待出力 (初期 admin 1 件作成済の場合)

```
username             display_name             sid                      role          admin status   created_at
--------------------------------------------------------------------------------------------------------------
admin                                         S-1-5-21-***             admin         yes   active   2026-05-17T16:18:00
total: 1
```

ユーザ未作成の場合は `total: 0` でも `exit code = 0` であれば PASS。

### 9.3 失敗時の対応

- `sqlite3.OperationalError: no such column: role`
  - **Issue #1 再発**。Step 1 (`alembic upgrade head`) が未実施または失敗している。§3.3 リカバリ手順に戻る。
- `sqlite3.OperationalError: no such table: users`
  - migration `0001_initial_schema` 自体が未適用。`state/index.db` を一度バックアップ退避し、`alembic upgrade head` を新規 DB に対して実行する。
- `ModuleNotFoundError: No module named 'feature_locator'`
  - venv 非アクティブ。`.\.venv\Scripts\Activate.ps1` を実行してから再試行する。

---

## 10. Pre-flight 完了サインオフ

すべての Step が PASS した時点で、デプロイ担当者は本 Runbook の §11 チェックリスト (printable) を埋め、`audit_log` に `action="production_promote"` を `feature-locator audit append` で記録する (`doc/runbooks/t22_nfr_handoff.md` §2.1 と同じ承認手順)。

`audit_log` に記録する evidence:

- 本 Runbook URL (`doc/runbooks/preflight_checks.md`)
- 実行日時 (UTC + JST)
- 実行者 SID
- `alembic current` の出力結果 (revision ID)

---

## 11. Printable チェックリスト

```
[ ] Step 1: alembic upgrade head が exit 0 で完了
[ ] Step 2: alembic current が `0003_add_audit_viewer_role (head)` (※ 最新 revision)
[ ] Step 3a: python -c "import win32crypt, win32security, ntsecuritycon" が成功 (venv 配下のパス)
[ ] Step 3b: DpapiCredentialProvider.protect/unprotect ラウンドトリップが "DPAPI roundtrip OK"
[ ] Step 4: config 読み込みで target_roots が想定どおり
[ ] Step 5: feature_acls / file_acls の件数 > 0 (scripts/check_acl_synced.py で ok=true、詳細は doc/runbooks/acl_sync.md)
[ ] Step 6: GET /health が 200 OK
[ ] Step 7: feature-locator user-list が exit 0
[ ] audit_log に production_promote を承認者連名で記録
```

---

## 12. 参照

- `doc/output/53_t24c_serve_verification.md` (Issue #1 検出元、本 Runbook を生成した検証レポート)
- `doc/output/52_t22_deployment_report.md` (T22 本番デプロイ報告、§7 残作業に本 Runbook を追加)
- `doc/runbooks/t22_nfr_handoff.md` (NFR 引き継ぎ、サインオフ手順)
- `doc/runbooks/pywin32_setup.md` (T24-G、pywin32 セットアップ詳細、Step 3 から呼び出し)
- `doc/runbooks/dpapi_key_rotation.md` (DPAPI 失効時の復旧)
- `doc/runbooks/acl_sync.md` (T24-F、Issue #3 対応、Step 5 の詳細手順)
- `scripts/check_acl_synced.py` (Step 5 の自動化スクリプト、T24-F)
- `src/feature_locator/db/migrations/versions/20260515_0003_add_audit_viewer_role.py` (head revision の実体)
- `src/feature_locator/api/handlers/health.py` (`/health` 実装)

---

*Runbook 起票: technical-writer (T24-E, 2026-05-17) / Issue #1 対応*
