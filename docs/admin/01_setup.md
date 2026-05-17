# 初期セットアップ

新規サーバに Feature Locator を導入し動作確認まで行います。**所要約 30 分** / **管理者権限の PowerShell**。

## 前提

Windows 11 (または Server 相当) / Python 3.11+ / Node.js 20+ / Git / クライアント PC から HTTP 到達可能。

## 5 ステップ

**Step 1. 取得**
```powershell
cd C:\work; git clone <repo-url> llmwiki; cd llmwiki
```
`<repo-url>` は **社内 IT ヘルプデスク** から受領した社内 Git の URL に置換してください (例: `https://gitlab.your-company.local/it/feature-locator.git`)。
失敗時: Git 認証 / プロキシを社内 IT ヘルプデスクに確認。

**Step 2. UTF-8 永続化** (設定後 PowerShell を再起動)
```powershell
[Environment]::SetEnvironmentVariable("PYTHONUTF8", "1", "User")
[Environment]::SetEnvironmentVariable("PYTHONIOENCODING", "utf-8", "User")
```

**Step 3. 依存導入**
```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e .; npm install; npm run build
```
失敗時: `python --version` / `node --version` でバージョン確認。

**Step 4. DB 初期化** (Pre-flight 必須項目)
```powershell
alembic upgrade head
alembic current   # 末尾が "(head)" であることを確認
```
失敗時: `state/` の書き込み権限を確認。詳細手順とリカバリは `doc/runbooks/preflight_checks.md` §3〜4 を参照。

> **重要**: バージョンアップ時も毎回 `alembic upgrade head` を実行してください。スキップすると `feature-locator user-list` 等が `no such column` で起動失敗します。

**Step 5. 起動**
```powershell
make serve
```

## 動作確認 (すべてクリアで完了)

1. `http://localhost:8000/` がログイン画面を表示
2. `http://localhost:8000/healthz` が `200 OK`
3. 初期管理者でログイン成功

## 次に行うこと

- 管理者アカウント作成 → [02_user_management.md](02_user_management.md)
- 日次バックアップ → [03_backup_recovery.md](03_backup_recovery.md)

---
用語集: [../glossary.md](../glossary.md) | 困ったら: 社内 IT ヘルプデスク または `doc/runbooks/`

> **改善余地**: T22 で SR (スクリーンリーダー) 実機検証予定。
