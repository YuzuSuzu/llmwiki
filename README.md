# llmwiki — Feature Locator

社内ドキュメント検索基盤 **Feature Locator** の設計ドキュメント群。

`C:\work` 等の大量ドキュメントから機能・要件・画面・API・業務用語に関連するフォルダ / ファイル / 類似機能 / 根拠スニペットを高速検索し、Web UI または CLI / API 経由で AI が説明できる検索基盤。

## ドキュメント構成

```
doc/
├── input/
│   └── codex_feature_locator_spec.md   # オリジナル実装指示書（Codex CLI 向け）
└── output/                              # 設計成果物
    ├── 01_requirements.md               # 要件定義書 v0.9
    ├── 02_functional_design.md          # 機能設計書 v0.3
    ├── 03_api_design.md                 # API 設計書 v0.3
    ├── 04_architecture.md               # アーキテクチャ設計書 v0.3
    ├── 05_poc_spike_plan.md             # PoC スパイク計画書 v0.3
    ├── stitch_ui_prompt.md              # Stitch UI 生成プロンプト v0.3
    ├── FINAL_REPORT.md                  # 全体統合レポート
    └── *_review_*.md                    # 各種レビュー履歴
```

## 設計のポイント

- **オンプレ単一サーバ** (Windows Server) + LAN 内の複数クライアント PC からアクセス
- **NTFS ACL を真実の源**とした機密対応認可
- **完全自前認証** (Argon2id + セッション + TOTP MFA + step-up MFA)
- **Read-Only Source Policy** — target_roots への書込・更新・削除を一切行わない
- **LLM 2 モード** (external デフォルト / embedded with Azure OpenAI)
- **多層防御** + 監査ログ (hash chain + 外部 anchor sync)
- **Hexagonal Architecture** (Storage / Search / LLM の 3 ポート)

詳細は `doc/output/FINAL_REPORT.md` を参照。

## 開発環境セットアップ

Windows ローカル開発時は **UTF-8 source mode を必ず有効化** すること (H-1 / T17):

```powershell
# 永続化
[Environment]::SetEnvironmentVariable("PYTHONUTF8", "1", "User")
[Environment]::SetEnvironmentVariable("PYTHONIOENCODING", "utf-8", "User")
```

または個別シェルで `setx PYTHONUTF8 1` / `$env:PYTHONUTF8="1"` を設定する。

設定しない場合、`import-linter` / 日本語 docstring を含む `pytest` / `ruff` で
``UnicodeDecodeError: 'cp932'`` が発生する (Windows の既定 cp932 デコード経路に
落ちるため)。`Makefile` および `.github/workflows/ci.yml` では本変数を強制設定
しているため、CI および `make` 経由は影響を受けない。

Tailwind CSS / HTMX の本番ビルドは `npm install && npm run build` で生成し、
`src/feature_locator/web/static/css/tailwind.css` および
`src/feature_locator/web/static/js/htmx.min.js` としてリポジトリにコミットする
(CDN 依存ゼロ運用、H-7)。

## ステータス

設計フェーズ完了。PoC スパイク 8 項目の実施 → PoC 実装 → 本番昇格 の段階へ。

## ライセンス

未定。

