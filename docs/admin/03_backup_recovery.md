# バックアップと復旧

このページを読むと、日次バックアップの設定と復旧手順がわかります。

## 日次バックアップ (Windows Task Scheduler)

### 設定手順

1. `タスク スケジューラ` を起動 (管理者として)
2. 「タスクの作成」→ 名前: `feature-locator-backup`
3. トリガー: 毎日 03:00 (業務時間外)
4. 操作: プログラムの開始
   - プログラム: `powershell.exe`
   - 引数: `-File C:\work\llmwiki\scripts\backup.ps1`
5. 「最上位の特権で実行」をチェック

### バックアップ対象

- DB ファイル (`state/feature_locator.db`)
- 設定ファイル (`config/*.toml`)
- DPAPI 暗号化済み鍵 (`state/keys/`)

### 3-2-1 ルール (推奨)

- **3 部**: 本番 / ローカル副本 / オフサイト (クラウドまたは別拠点)
- **2 種類のメディア**: 例: 本番 SSD + NAS / テープ
- **1 部はオフサイト**: 火災・水害・ランサムウェア対策

### 初回復旧テスト (月次必須)

本番に影響しない別 PC で月 1 回、復旧手順をシミュレーションしてください。手順 1〜4 (下記) を空 DB に対して実施し、検索とログインが動くかを確認します。失敗時は本番運用を保留し、バックアップ手順を見直してください。

**完了条件**: 翌朝、バックアップフォルダに当日日付のファイルが生成される。

## 復旧手順 (通常時)

DB 破損やデータ消失時:

1. サービス停止
   ```powershell
   make stop
   ```
2. DB を最新バックアップから戻す
   ```powershell
   Copy-Item <backup>\feature_locator.db state\feature_locator.db
   ```
3. サービス起動
   ```powershell
   make serve
   ```
4. ログインして検索が動作することを確認

Wiki の再生成が必要な場合:

```powershell
python -m feature_locator.tools.regenerate_wiki --all
```

**完了条件**: 全ユーザがログインし検索結果を取得できる。

## DPAPI 鍵紛失時 (完全再構築)

DPAPI 鍵 (Windows 固有の暗号鍵) が失われると、暗号化済みデータの復号は不可能です。詳細手順は `doc/runbooks/dpapi_key_rotation.md` を参照してください。

### 失われるもの (内挿サマリ)

- `users.totp_secret`: 全ユーザの TOTP 再登録が必要
- 暗号化済 `audit_log` の DPAPI ラップ部分 (機能名ハッシュ化部分は復旧可)
- `ACL snapshot` の DPAPI ラップ部分

### 主な流れ

1. 全ユーザのパスワード / TOTP を再発行
2. DB を空から再構築
3. スキャンを最初から実行

復旧には数時間かかる可能性があります。事前にバックアップ先を分散保管してください。

---
用語集: [../glossary.md](../glossary.md) | 困ったら: 社内 IT ヘルプデスク

> **改善余地**: 月次復旧テストの自動化スクリプト化を T22 で検討予定。
