# T22-C mkdocs build + 実画像 placeholder 確認 レポート

- 担当: T22-C
- 実施日: 2026-05-15
- 関連タスク: #79

## 1. インストール状態

`.venv/Scripts/pip install mkdocs mkdocs-material` を実施 (開発依存として追加)。

| パッケージ                | バージョン |
|---------------------------|------------|
| mkdocs                    | 1.6.1      |
| mkdocs-material           | 9.7.6      |
| mkdocs-material-extensions| 1.3.1      |
| pymdown-extensions        | 10.21.3    |
| markdown                  | 3.10.2     |
| babel                     | 2.18.0     |

> pyproject.toml への正式追加は別タスク (devops 拡充) で実施。今回は実機検証目的の手動 install。

## 2. mkdocs.yml 構成

ファイル: `C:\work\llmwiki\mkdocs.yml` (56 行)

主要設定:

- `site_name`: `Feature Locator ユーザガイド`
- `docs_dir: docs` / `site_dir: site`
- `theme: material` / `language: ja` / `navigation.sections + navigation.indexes`
- `nav`: ホーム → ユーザ向け (README + 4 ページ) → 管理者向け (README + 4 ページ) → FAQ → 用語集
- `markdown_extensions`:
  - `attr_list` (明示的 `{#id}` 構文を有効化)
  - `toc` + `pymdownx.slugs.slugify` (Unicode 対応の slug 生成、日本語 anchor を保持)
  - `admonition`, `pymdownx.details`, `pymdownx.superfences`
- `plugins.search.lang: [ja, en]` (日本語検索対応)
- `strict: true` (CI でのリンク切れ検知を兼用)

## 3. build --strict 結果

ログ: `C:\work\llmwiki\state\run_logs\mkdocs_build.log`

```
INFO    -  Cleaning site directory
INFO    -  Building documentation to directory: C:\work\llmwiki\site
INFO    -  Documentation built in 0.48 seconds
```

- **warnings: 0**
- **errors: 0**
- ビルド時間: 0.48 秒
- 出力: `site/` 配下 (`.gitignore` に追加済)

## 4. リンク切れ修正件数

初回 build で **18 件** の日本語 anchor 解決失敗を検出。修正経緯:

| 段階 | 修正内容                                                                    | 解消件数 |
|------|-----------------------------------------------------------------------------|---------|
| 1    | `mkdocs.yml` の `toc.slugify` を `pymdownx.slugs.slugify` (Unicode 対応) に変更 | 17       |
| 2    | `docs/user/04_troubleshooting.md` の見出し `AIが「お答えできません」と返す` に明示 ID `{#aiが-お答えできません-と返す}` を付与 | 1        |

合計 **18 件 → 0 件**。既存 13 ドキュメントの本文・リンク参照側は **一切変更せず**、見出し 1 箇所への `{#...}` 追加のみで解決 (要件「既存大幅修正の最小限化」を満たす)。

## 5. 実画像 placeholder 確認

現状の placeholder (`[画像: ...]`) は 4 箇所:

| # | ファイル                       | 内容                       | 代替テキスト評価         |
|---|-------------------------------|----------------------------|--------------------------|
| 1 | `user/01_quickstart.md:21`    | ログイン画面               | 画面構成を 30 文字で描写、画像なしでも意味通る |
| 2 | `user/01_quickstart.md:42`    | 初回 QR コード画面         | QR + 「次へ」ボタン記載で OK |
| 3 | `user/02_search_basics.md:47` | 絞り込みパネル             | 縦並びチェックボックスを明示 OK |
| 4 | `user/03_ask_ai.md:18`        | AI 質問入力欄              | 入力欄 + ボタン構成記載 OK |

撮影手順書: **`C:\work\llmwiki\doc\runbooks\t22_screenshot_capture.md`** (80 行)

撮影対象は 8 枚 (placeholder 4 枚 + 新規 4 枚: 検索画面 / 検索結果 / 管理画面ユーザ一覧 / 監査ログ一覧)。403 / 404 / 用語集 anchor はテキストのみで意図が通るため画像不要と判定。

撮影手順書の主要項目:

- 撮影環境: Edge 最新 / 1280×800 / DPR 1.0 / ライトモード / 合成データのみ
- トリミング・解像度: PNG / 300 KB 以下 / alt 30〜60 文字
- マスキング: 顧客名 / 社員名 / 案件コードネーム / メール / Slack ID をぼかし or 黒塗り
- アクセシビリティ: WCAG 1.1.1 準拠の alt 必須・装飾画像は空 alt
- 撮影後チェックリスト 7 項目 (mkdocs build --strict 再走を含む)

## 6. `<repo-url>` 注記の再確認

`docs/admin/01_setup.md:15` を確認:

```
`<repo-url>` は **社内 IT ヘルプデスク** から受領した社内 Git の URL に置換してください
(例: `https://gitlab.your-company.local/it/feature-locator.git`)。
失敗時: Git 認証 / プロキシを社内 IT ヘルプデスクに確認。
```

Round 3 修正が維持されており **追記不要**。

## 7. 副次変更

- `.gitignore` に `site/` を追加 (mkdocs build 出力を除外)
- `state/run_logs/` ディレクトリを新規作成 (ビルドログ保存先)

## 8. 完了条件達成

- [x] mkdocs / mkdocs-material インストール完了
- [x] `mkdocs.yml` 作成 (nav 9 エントリ / 日本語対応 search プラグイン)
- [x] `mkdocs build --strict` warnings 0 / errors 0
- [x] リンク切れ 18 件解消 (見出し修正 1 件・設定修正 1 件のみ)
- [x] 実画像撮影手順書作成 (`doc/runbooks/t22_screenshot_capture.md`)
- [x] `<repo-url>` 注記再確認 (既存維持)
- [x] 行数上限維持 (`01_setup.md` 56 行 ≤ 100)
- [x] `site/` を `.gitignore` 追加

## 9. 次のアクション (T22 全体引継)

1. T22 実機環境で 8 枚スクリーンショット撮影 (`t22_screenshot_capture.md` 準拠)
2. `docs/_assets/img/` 配下へ画像配置・placeholder を `![alt](path)` に置換
3. axe-core で alt 検証 → CI に `mkdocs build --strict` を組み込み (T17 拡張)
4. SR 実機検証 (NVDA / VoiceOver) で読み上げ確認

---

レポート出力: `C:\work\llmwiki\doc\output\51_t22_mkdocs_build.md`
ビルドログ:   `C:\work\llmwiki\state\run_logs\mkdocs_build.log`
撮影手順書:   `C:\work\llmwiki\doc\runbooks\t22_screenshot_capture.md`
mkdocs 設定:  `C:\work\llmwiki\mkdocs.yml`
