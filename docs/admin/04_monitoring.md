# 監視

このページを読むと、日次・月次に何を確認すればよいかがわかります。

## 日々確認する 3 点 (毎営業日 5 分以内)

### アクセスログ

```powershell
Get-Content logs\access.log -Tail 50
```

確認: 同一 IP からの大量アクセス / 業務時間外の深夜アクセスがないか。

### エラーログ

```powershell
Get-Content logs\error.log -Tail 50
```

確認: `ERROR` レベルの繰り返し / スタックトレースの発生。続く場合は社内 IT ヘルプデスクへエスカレーション。

### [監査ログ](../glossary.md#監査ログ)

```powershell
python -m feature_locator.admin audit list --since 1d
```

確認: 管理者操作の不審な実行 / ログイン失敗の連続。

## 月次確認

**パフォーマンス指標**

```powershell
python -m feature_locator.admin metrics report --period 30d
```

レポート確認: 検索 95 パーセンタイル応答時間 (目標 1 秒以内) / AI 質問の応答成功率 (目標 95% 以上)。

**監査ログのハッシュチェーン整合性**

```powershell
python -m feature_locator.admin audit verify
```

`OK` 以外が出た場合は改ざんの疑い。社内 IT ヘルプデスクに即時連絡してください。

## 異常時の連絡先

- **平日業務時間内**: 社内 IT ヘルプデスク (内線 / Teams)
- **業務時間外 / 深夜**: 社内 IT ヘルプデスク オンコール窓口 (`doc/runbooks/oncall.md` 参照)
- 緊急時の手順は `doc/runbooks/` を参照

## ドキュメント整合性確認 (月次)

`docs/` 配下の日本語 anchor (`#監査ログ` 等) のリンク切れを月 1 回確認します。`mkdocs build --strict` または `markdown-link-check docs/**/*.md` を実行し、警告ゼロを確認してください。失敗時は該当ファイルの見出し / リンクを修正します。

---
用語集: [../glossary.md](../glossary.md) | 困ったら: 社内 IT ヘルプデスク

> **改善余地**: 月次レポートとリンク切れチェックの自動配信を T22 で検討予定。
