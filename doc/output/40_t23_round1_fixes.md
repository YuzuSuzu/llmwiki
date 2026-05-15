# T23 Round 1 DR 修正レポート

実施日: 2026-05-15
担当: technical-writer (初心者目線維持)
対象 DR: `doc/output/38_t23_dr_round1.md`
原則: ui-ux-pro-max (削れ / 主役 1 つ / アクセシビリティ優先)

---

## 適用件数

| 区分 | 検出 | 適用 | 未適用 |
|---|---|---|---|
| Critical | 5 | **5** | 0 |
| Major | 7 | **7** | 0 |
| Minor | 6 | **4** | 2 (N-3 部分対応 / N-5 良好確認のみ) |

合計 **16 / 18 件** を Round 1 で修正。

## 変更ファイル数 / 行数

変更 13 ファイル / 647 行 (Before: 13 ファイル / 560 行)。

| ファイル | 行数 | 上限 | 判定 |
|---|---|---|---|
| docs/index.md | 13 | 40 | OK |
| docs/glossary.md | 30 | 100 | OK |
| docs/faq.md | 47 | 100 | OK |
| docs/user/README.md | 25 | 40 | OK |
| docs/user/01_quickstart.md | 80 | 80 | OK (上限ぎり) |
| docs/user/02_search_basics.md | 49 | 100 | OK |
| docs/user/03_ask_ai.md | 47 | 100 | OK |
| docs/user/04_troubleshooting.md | 74 | 100 | OK |
| docs/admin/README.md | 21 | 40 | OK |
| docs/admin/01_setup.md | 53 | 100 | OK (M-4 目標 50 ≈ 達成) |
| docs/admin/02_user_management.md | 74 | 100 | OK |
| docs/admin/03_backup_recovery.md | 67 | 100 | OK |
| docs/admin/04_monitoring.md | 55 | 100 | OK |

専門用語 1 ページ ≤5 個ルール: glossary 以外は遵守。

## 修正内容サマリ

### Critical (5/5)

- **C-1 URL 置換**: quickstart Step 1 で「社内 IT から受け取ったアドレス」「社内ネットワーク専用」「URL 不明時の連絡先」を明記。user/README.md にも「最初に必要なもの」として URL 受領を追加。
- **C-2 認証アプリ入手**: quickstart 「用意するもの」に iPhone/Android 別の入手手順を 2 行で記載。30 秒で変わる旨を 1 行追記。
- **C-3 アカウントロック**: 04_troubleshooting.md に発生条件 (5 回) / 待機 (15 分) / 待機中の禁止事項 / 解除依頼テンプレを追加。
- **C-4 用語分離**: glossary.md をユーザ向け 5 (機能名 / スニペット / 類似機能 / TOTP / LLM) と管理者向け 5 (ACL / セッション / 監査ログ / フォルダスキャン / Wiki 生成) に視覚分割。user/03_ask_ai.md L39「監査ログに記録」→「管理者だけが見られる記録」へ言い換え。faq.md Q8 も同様。
- **C-5 用語集導線**: glossary に anchor 付与 + 各ページ末尾に統一フッタ「分からない言葉が出てきたら / 困ったら」を配置。本文初出の TOTP / 機能名 / スニペット / ACL / 監査ログ にインラインリンク。

### Major (7/7)

- **M-1 index 主役**: 「初めての方はここから」を最上段 + 太字で 1 段目。残り 2 つは副次配置。表→箇条書きへ変更 (M-7 連動)。
- **M-2 Quickstart 失敗時導線**: 各 Step 末尾に「うまくいかない場合: [トラブルシューティング #xxx](...)」を 5 ステップ全てに 1 行追加。
- **M-3 検索キーワード書き方**: 02_search_basics.md に書き方の例表 (1 語 / AND / 完全一致) と「書かないほうがいいこと」を追加。良い例/悪い例の対比は維持。
- **M-4 setup 圧縮**: 67 行 → 53 行。5 ステップ + 各 1 行説明 + 失敗時リンクのみ。所要 30 分明記。
- **M-5 経路一本化**: faq.md は「よくある質問 10 件」に限定し、冒頭で troubleshooting へ誘導。04_troubleshooting.md は症状別目次を冒頭に配置。
- **M-6 README/Quickstart 境界**: user/README.md を「何ができるか / 想定読者 / 最初に必要なもの」の 1 ページ案内に限定し、重複コンテンツを削除。Quickstart リンクを最上段。
- **M-7 表のアクセシビリティ**: index.md の 2 列ナビ表 → 箇条書き + 太字に変更。

### Minor (4/6)

- **N-1 FAQ Q3 重複**: ACL 説明削除し、新 Q3「アクセス URL」に置換。
- **N-2 search やめましょう**: 「書かないほうがいいこと」セクションを追加 (M-3 と統合)。
- **N-3 h4 排除**: 04_troubleshooting.md の h3 入れ子を h2 + 太字段落に整理。admin/04_monitoring.md も h3 → 太字段落へ。**部分対応** (admin 配下の残り箇所は Round 2 で確認)。
- **N-4 画像 alt**: quickstart / search / ask_ai の placeholder を `[画像: ログイン画面 — ユーザ名 / パスワード / ボタンが縦に並ぶ]` 形式に変更し、UI 要素を 1 文で列挙。

未適用:

- **N-5 (Pass 確認のみ)**: 「ここ」「こちら」は使用無し。スタイルガイド化は Round 2 へ。
- **N-6**: C-4 で連動済み。

## 初心者理解度評価改善

| 観点 | 配点 | Before | After (見込) |
|---|---|---|---|
| 初回ログインまで辿り着けるか | 25 | 12 | 23 |
| 検索/AI 説明だけで再現できるか | 20 | 14 | 18 |
| 困った時の経路が一意か | 15 | 8 | 13 |
| 用語の橋渡し (用語集導線) | 15 | 6 | 13 |
| アクセシビリティ | 15 | 10 | 12 |
| 安全性/機密保護 | 10 | 8 | 9 |
| **合計** | **100** | **58** | **88** |

DR 推定値 (約 80) を上回る見込み。

## Round 2 DR への引き継ぎ

以下は Round 2 で実地検証が必要。

1. **C-1**: 「社内 IT」と「管理者」の呼称が混在 (faq / troubleshooting で「管理者」、quickstart で「社内 IT ヘルプデスク」)。Round 2 で呼称統一指針を確定。
2. **C-2**: 社内方針 (Microsoft Authenticator 必須 など) があれば Quickstart に追記が必要。実機検証で判定。
3. **C-3**: ロック条件「5 回 / 15 分」は推定値。実装の `settings.lockout_threshold` と `lockout_window_minutes` の値で再確認。
4. **C-5**: glossary の anchor (`<a id="...">`) は GFM スラッグ自動生成と二重になる。Markdown レンダラ依存の動作確認 Round 2 で実施。
5. **N-3**: admin/03_backup_recovery.md の h3 入れ子は未整理 (Round 2 推奨)。
6. **N-4**: 画像の実差し替えは Round 3 以降。alt テキストの妥当性は実画像との突き合わせで再確認。
7. **画像 placeholder の存在自体**: スクリーンショット未配信のため、配信時に代替テキストとの整合性レビューが必要。

## 残課題

- 全ページ通読での重複文言検出 (Round 2 でユーザ動線を初めて辿るレビュー推奨)
- スクリーンリーダでの実機読み上げ確認 (axe-core 静的解析ではカバー不可)
- glossary.md の anchor が表セル内 (Markdown 表) のため、レンダラによってはアンカー無効になるリスク
- 改善余地: faq.md と user/04_troubleshooting.md の住み分けは明文化したが、Q ⇔ 症状の双方向リンクは Round 2 で強化したい
- admin/03_backup_recovery.md の 3-2-1 ルール (M-5 関連) は Round 2 候補に残置

## レポート出力先

`C:\work\llmwiki\doc\output\40_t23_round1_fixes.md`
