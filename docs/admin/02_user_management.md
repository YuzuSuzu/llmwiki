# ユーザ管理

このページを読むと、ユーザ追加・削除・TOTP 再発行・ロール変更ができるようになります。

## ロールの考え方

| ロール | 主な権限 |
|---|---|
| `admin` | ユーザ管理 / [監査ログ](../glossary.md#監査ログ) 閲覧 / 全文書検索 |
| `audit_viewer` | [監査ログ](../glossary.md#監査ログ) 閲覧のみ (ユーザ管理は不可) |
| `general` | 通常検索 / 自分の権限内の閲覧のみ |

最少人数 (2 名程度) を `admin` にしてください。`audit_viewer` は第三者監査担当向けの読取専用ロールです (T22-B で導入)。

> **新規セットアップ / バージョンアップ時の注意**: `audit_viewer` ロールは migration `0003_add_audit_viewer_role` で追加された `users.role` カラムに依存します。`alembic upgrade head` を未実行のまま `user-list` / `user-add` を呼ぶと `sqlite3.OperationalError: no such column: role` で失敗します。必ず `doc/runbooks/preflight_checks.md` Step 1〜2 を実施してから本ページのコマンドを使用してください。

## ユーザを追加する

```powershell
python -m feature_locator.admin user add --username alice --role general
```

実行後、初期パスワードと [TOTP](../glossary.md#totp) 登録用 QR が表示されます。本人に安全な方法で渡してください。

**完了条件**: 本人が初回ログインに成功する。

## ユーザを無効化する

退職・休職時は削除ではなく無効化を推奨します ([監査ログ](../glossary.md#監査ログ) 追跡のため)。

```powershell
python -m feature_locator.admin user disable --username alice
```

## ユーザを削除する

完全削除が必要な場合のみ:

```powershell
python -m feature_locator.admin user delete --username alice
```

監査ログのユーザ参照は匿名化されます。

## TOTP を再発行する

スマホ紛失・機種変更時の手順です。

### 本人確認チェックリスト (3 点すべて必須)

1. **社員番号確認** (本人提示)
2. **対面 または ビデオ通話で顔確認** (社員証の提示も可)
3. **上長承認** を Slack / メールで取得し、ログに残す

> **電話のみ / メールのみで再発行しないでください**。なりすまし対策の最低条件です。

### 実行手順

1. 上記チェックリストを完了
2. PowerShell で再発行
   ```powershell
   python -m feature_locator.admin user reset-totp --username alice
   ```
3. 表示された QR を本人がアプリで読み取る

**完了条件**: 本人が新しいスマホでログインに成功する。

## ロールを変更する

```powershell
python -m feature_locator.admin user set-role --username alice --role admin
```

ロール変更は [監査ログ](../glossary.md#監査ログ) に記録されます。

---
用語集: [../glossary.md](../glossary.md) | 困ったら: 社内 IT ヘルプデスク

> **改善余地**: T22 で SR (スクリーンリーダー) 実機検証予定。
