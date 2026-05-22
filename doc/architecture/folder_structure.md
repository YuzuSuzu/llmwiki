# フォルダ構成と命名の意図

本ドキュメントは Feature Locator (`llmwiki`) のフォルダ構成について「何を」「どのような意図で」「なぜその名前か」を整理したものです。
新しく参画する開発者が「どこに何があるか」「なぜそこにあるか」を理解できることを目的とします。

---

## 設計の根幹原則

このプロジェクトのフォルダ構成は次の 3 つの原則に基づいています。

### 1. ヘキサゴナル / Ports & Adapters アーキテクチャ

ビジネスロジック (Domain) を中心に置き、外部 (DB / FastAPI / OS API / LLM) はすべて「アダプタ」として周辺に配置します。
依存方向は **必ず外→内** (`api → application → domain ← infrastructure`)。`import-linter` で 7 つの契約として強制しています。

```
                    [外界: HTTP / DB / Windows API / LLM]
                              ↓ (adapter)
   src/feature_locator/
   ├─ api/             ← HTTP 入力アダプタ (FastAPI)
   ├─ application/     ← ユースケース層 (use case / orchestrator)
   ├─ domain/          ← 純粋ドメイン (依存ゼロ)
   ├─ infrastructure/  ← 出力アダプタ (DB / OS / LLM 実装)
   └─ web/             ← Jinja2 / 静的ファイル (UI 出力アダプタ)
```

### 2. レイヤごとの責務分離 (SOLID)

各レイヤは "一つの理由でだけ変更される" よう責務を絞っています。

| 層 | 変更理由 | 何を含むか |
|---|---|---|
| `domain/` | ビジネスルール変更 | エンティティ、値オブジェクト、ドメインサービス、Port (抽象 IF) |
| `application/` | ユースケース変更 | 横断的なシナリオ (検索 / 質問 / 影響範囲 / 管理) |
| `infrastructure/` | 技術選択変更 | SQLAlchemy / pywin32 / codex CLI など具体実装 |
| `api/` | プロトコル変更 | FastAPI ハンドラ / ミドルウェア / スキーマ |
| `web/` | 画面構造変更 | Jinja2 テンプレート / Tailwind CSS / HTMX |

### 3. ランタイム状態と成果物の物理分離

機密性・更新頻度・配布対象が異なるものは別フォルダに分けます。

- `src/` ＝ 配布対象コード (リポジトリ管理)
- `state/` ＝ ランタイム実態 (gitignore、ローカルのみ)
- `doc/` ＝ プロセス成果物 (要件・設計・レビュー)
- `docs/` ＝ ユーザー向け配布ドキュメント (mkdocs ビルド入力)
- `config/` ＝ サンプル設定 (リポジトリ管理、シークレットを含まない)

---

## トップレベル全体マップ

```
llmwiki/
├─ src/feature_locator/        本体コード (ヘキサゴナル 6 層)
├─ tests/                      pytest テスト (種別ごとに分離)
├─ doc/                        プロセス成果物 (本ドキュメントもここ)
├─ docs/                       ユーザー向けドキュメント (MkDocs)
├─ config/                     設定サンプル (リポ管理)
├─ state/                      ランタイム状態 (gitignore)
├─ scripts/                    運用 / セットアップ自動化
├─ tools/                      開発者向け CLI ユーティリティ
├─ logs/                       構造化ログ出力先 (gitignore)
├─ site/                       MkDocs ビルド成果物 (gitignore)
├─ benchmark_results/          性能計測アウトプット
├─ spike_results/              POC / Spike 結果
├─ test-results/               pytest / playwright 出力
├─ .github/                    CI ワークフロー
├─ .claude/                    Claude Code 設定 (ローカル)
├─ AGENTS.md                   Codex CLI / Claude Code 共通ガイド
└─ README.md                   プロジェクト概要
```

---

## `src/feature_locator/` — 本体コード

パッケージ名は機能を表す `feature_locator` (= 機能ロケータ)。
このプロジェクトは「機密文書に含まれる機能 (要件 / 設計 / 実装) を、ACL 越しに探し出して特定する」ためのものなので、その目的をそのままパッケージ名にしています。

### `api/` — HTTP 入力アダプタ

FastAPI でリクエストを受ける「入口」。プロトコル (HTTP/HTMX) に依存する処理だけをここに置き、ビジネスロジックは `application/` に委譲します。

| サブフォルダ | 意図 |
|---|---|
| `handlers/` | エンドポイント実装 (`/search`, `/ask`, `/impact/{id}` 等)。FastAPI の `APIRouter` を集約 |
| `middleware/` | 横断的処理 (認証、CSRF、ACL フィルタ、レート制限) |
| `schemas/` | Pydantic 入出力モデル。プロトコル境界で形を固定する |

なぜ `handlers/` で「routes」ではないか: FastAPI 公式が "path operation function" と呼ぶ機能を、より一般的な「ハンドラ」という用語にしています。プロトコル抽象化を進めても同じフォルダ名でいけるためです。

### `application/` — ユースケース層

「画面 1 つ＝ユースケース 1 つ」の粒度で、検索・質問・影響範囲・管理のシナリオを編成します。
ドメインサービスを呼び出して 1 つのユースケースを完結させるオーケストレーション層です。

| サブフォルダ | 意図 |
|---|---|
| `search/` | 機能検索 / ファイル検索 (FTS5 + ACL フィルタ) |
| `impact/` | 影響範囲調査 (機能間の依存・参照解析) |
| `llm/` | 自然言語質問 (`AskService` がガードレール + LLM 呼出を統括) |
| `admin/` | 管理機能 (ユーザ / 監査ログ) |

### `domain/` — 純粋ドメイン

外部依存ゼロのレイヤ。`requirements.txt` に列挙された外部ライブラリのインポートを禁止 (import-linter で強制)。
ここの変更は「ビジネスルール変更」を意味し、レビューが最も厳しくなります。

| サブフォルダ | 意図 |
|---|---|
| `models/` | エンティティ・値オブジェクト (User / Feature / FileEntity / LlmMode 等) |
| `services/` | ドメインサービス (`AuthenticationService` 等、エンティティに収まらないルール) |
| `repositories/` | リポジトリ抽象 (永続化 IF。実装は infrastructure 側) |
| `ports/` | 外向き Port (LLM / ACL / 時計など、外部協力者の抽象 IF) |

`repositories/` と `ports/` を分けている理由: リポジトリは「集約の永続化」、ポートは「外部協力者 (LLM API, OS API)」と概念が違うため。Ports & Adapters の文脈に合わせて明示分離しています。

### `infrastructure/` — 出力アダプタ

ドメインの抽象 IF を具体技術で実装する層。技術スタックを差し替えるならここだけが変わります。
サブフォルダ名は **技術ではなく「能力 (capability)」** で命名 (例: `storage` であり `sqlalchemy` ではない)。

| サブフォルダ | 担当能力 | 主な技術 |
|---|---|---|
| `storage/` | 永続化 (リポジトリ実装) | SQLAlchemy 2.0 |
| `search/` | 全文検索 / FTS5 検索 | SQLite FTS5 |
| `similarity/` | 類似度計算 (検索ランキング) | tf-idf / トークナイザ |
| `extraction/` | テキスト抽出 | (PDF/EPUB/ZIP 等の解析) |
| `conversion/` | 形式変換 | (バイナリ→テキスト) |
| `cache/` | キャッシュ層 | (L1 in-memory) |
| `acl/` | NTFS ACL 照合 | pywin32 |
| `audit/` | 監査ログ | 構造化 JSON ログ |
| `credential/` | 資格情報保護 | DPAPI (Windows) |
| `egress/` | 外部通信制御 | WFP (Windows Filtering Platform) |
| `llm/` | LLM アダプタ | external API / embedded / codex CLI |
| `wiki/` | Wiki ページ取得 | (社内 Wiki 連携) |
| `time/` | 時計抽象 | UTC aware datetime |

`time/` を独立フォルダにしている理由: テスト時に時刻を固定するため `Clock` Port を切り出している。「小さく見えるが必須」のためトップに置きました。

### `db/` — DB 物理層

`infrastructure/storage/` と並ぶ低レイヤだが、**マイグレーション・生 SQL・スキーマ初期化** という DB そのものの管理は性質が違うため独立。

| サブフォルダ | 意図 |
|---|---|
| `migrations/` | Alembic マイグレーション (スキーマバージョン管理) |
| `raw/` | 生 SQL (FTS5 等 SQLAlchemy で書きにくいもの) |
| `repositories/` | DB 寄りのリポジトリ実装 (storage と統合検討余地あり) |

### `web/` — UI 出力アダプタ

サーバサイドレンダリング + HTMX の構成。フロントエンド資産はここに集約。

| サブフォルダ | 意図 |
|---|---|
| `templates/layouts/` | ベースレイアウト (default / blank) |
| `templates/pages/` | 画面単位テンプレート (search, ask, impact, login, admin/*) |
| `templates/partials/` | 部品テンプレート (sidenav, header, footer, search_results 等) |
| `templates/macros/` | Jinja2 マクロ (form, flash, pagination) |
| `static/css/` | Tailwind ビルド済 CSS + アプリ固有 CSS |
| `static/js/` | HTMX 本体 + CSRF / アプリ JS |

`partials/` で HTMX swap 対象のフラグメントを集約しています。`pages/` のテンプレートからは `{% include %}` で参照、HTMX リクエスト時はサーバが partial だけ返す設計です。

### その他のサブパッケージ

| フォルダ | 意図 |
|---|---|
| `scanner/` | ファイルシステムスキャン (NTFS 走査、ハッシュ計算、ACL 同期) |
| `auth/` | 認証ユーティリティ (Argon2id, セッション, TOTP) |
| `acl/` | ACL 関連の高レイヤ API (infrastructure/acl と connecting) |
| `audit/` | 監査ログ高レイヤ |
| `extraction/` | テキスト抽出ファサード |
| `similarity/` | 類似度ファサード (db_gateways など) |
| `calibration/` | 検索品質キャリブレーション |
| `wiki/` | Wiki 連携高レイヤ |

これらは **ファサード / ドメイン直結ユーティリティ** で、infrastructure 配下と「能力ペア」を組んでいます。
名前が重複しているのは「ファサード ↔ 実装」の対応を一目でわかるようにする意図です。

---

## `tests/` — テスト

テスト種別ごとに分け、CI でステージ別実行できるようにしています。

| サブフォルダ | 意図 |
|---|---|
| `unit/` | 単体テスト (高速、外部依存なし)。`src/feature_locator/<pkg>/` と対応する構造 |
| `integration/` | 統合テスト (DB / ファイルシステムあり) |
| `e2e/` | End-to-End (実サーバ起動 + Playwright) |
| `a11y/` | アクセシビリティ (axe-core 等) |
| `benchmark/` | 性能ベンチ (pytest-benchmark) |
| `spikes/` | 技術検証 / Spike (本流テスト対象外) |
| `fixtures/` | 共通フィクスチャ (サンプル DB / ダミーファイル) |

`unit/` 配下は本体パッケージ構造を **そのまま反映** することで、対応関係を機械的に追えるようにしています (例: `src/feature_locator/api/handlers/` ⇔ `tests/unit/api/`)。

---

## `doc/` — プロセス成果物

要件定義・設計・レビュー・実装報告など、開発プロセス上で生成されるドキュメントを格納します。
配布対象ではなく、開発履歴・意思決定記録です。

| サブフォルダ | 意図 |
|---|---|
| `input/` | 入力資料 (オリジナル仕様書 `codex_feature_locator_spec.md` 等) |
| `output/` | プロセス出力 (要件・設計・レビュー・実装報告。番号プレフィックスで時系列管理) |
| `output/desgin/` | Stitch UI モックアップ (HTML / Markdown / PNG) ※フォルダ名は表記揺れ |
| `runbooks/` | 運用手順書 (ACL sync, DPAPI rotation, CI failure 等) |
| `screenshots/` | テストエビデンス用スクリーンショット |
| `architecture/` | **本ドキュメント。アーキテクチャ / 構成解説** |

`doc/` (単数) と `docs/` (複数) の使い分け:
- **`doc/`** = プロセス成果物・履歴 (社内向け、リポ閲覧前提)
- **`docs/`** = ユーザー向け配布ドキュメント (MkDocs ビルド入力 → `site/` へ)

これは MkDocs / Sphinx 慣例 (`docs/`) と、プロセス成果物を分けたい要望の両立として `doc/` を別建てしました。

---

## `docs/` — ユーザー向けドキュメント (MkDocs)

`mkdocs build` の入力ディレクトリ。`index.md` / `glossary.md` / `faq.md` を含む。
ビルド結果は `site/` (gitignore) に出力されます。

---

## `config/` — サンプル設定

リポジトリ管理対象の **公開可能な** 設定サンプル。秘密情報は含めません。

| ファイル | 意図 |
|---|---|
| `default.yaml` | デフォルト設定テンプレート |
| `dummy.yaml` | テスト / デモ用ダミーデータ生成設定 |
| `dict/general.yaml` | カテゴリ判定用辞書 (要件 / 設計 / 実装 のキーワード) |

実運用設定は `state/config.yaml` (gitignore) に置く分離設計です。

---

## `state/` — ランタイム状態 (gitignore)

**コミット禁止** のローカル実体。DB / 設定 / 認証情報を含むため、`.gitignore` で完全に除外しています。

| ファイル / フォルダ | 意図 |
|---|---|
| `config.yaml` | 実運用設定 (`scan.target_roots`, `auth.totp_required`, `llm.mode` 等) |
| `index.db` / `*-wal` / `*-shm` | SQLite データベース本体 (WAL モード) |
| `CREDENTIALS.local.md` | 管理者ログイン情報・TOTP secret (**絶対にコミット禁止**) |
| `get_totp.py` | TOTP コード生成ヘルパ |
| `secrets/` | DPAPI で暗号化された資格情報 |

`state/` という名前にした理由:
- "data" だと "テストデータ" 等と混同しがち
- "var" は Unix 系命名で Windows プロジェクトには馴染まない
- "state" は「ランタイム状態」を最も直接的に表現する

---

## `scripts/` — 運用 / セットアップ自動化

ホスト OS 側で実行する PowerShell / Python スクリプト。アプリ起動前後の準備・運用作業を自動化します。

| カテゴリ | ファイル例 |
|---|---|
| 環境構築 | `dev_setup.ps1`, `setup_poc_env.ps1`, `dev_setup.sh` |
| OS 連携 | `configure_ntfs_acl.ps1`, `configure_gmsa.ps1`, `configure_wfp.ps1` |
| データ管理 | `backup.ps1`, `restore.ps1`, `audit_purge_task.ps1` |
| 品質 / 計測 | `bench_search_scalability.py`, `calibrate_quality.py`, `validate_goldset.py` |
| 検証 | `check_acl_synced.py`, `check_wiki_visibility.py` |
| 開発支援 | `generate_dummy_data.py`, `copy_htmx.js` |
| スキーマ | `schemas/calibration_v1.json` |

CI / 本番運用で叩かれるのは `scripts/`、開発者が手動で叩くのは `tools/`、という棲み分けにしています。

---

## `tools/` — 開発者向け CLI ユーティリティ

`scripts/` が「運用」なら、こちらは「日常デバッグ・ad-hoc 実行」用。

| ファイル | 意図 |
|---|---|
| `ask.py` | LLM 質問の CLI 実行 (Web UI を介さず動作確認) |
| `scan_once.py` | 単発スキャン実行 (target_roots を即時取込) |
| `search_feature.py` | 機能検索の CLI 実行 |
| `similar_features.py` | 類似機能の CLI 検索 |
| `impact_analysis.py` | 影響範囲調査の CLI 実行 |
| `feature_projects.py` | 機能→プロジェクト集計 |
| `bench_l1_cold_start.py` | コールドスタート計測 |
| `check_imports.ps1`, `count_acl_lines.ps1` | 検査系 PowerShell |

---

## 成果物・キャッシュ系 (gitignore)

| フォルダ | 意図 |
|---|---|
| `logs/` | 構造化 JSON ログ出力先 (運用時の調査根拠) |
| `site/` | MkDocs ビルド出力 |
| `test-results/` | pytest / Playwright のアーティファクト |
| `benchmark_results/` | pytest-benchmark / 自前ベンチ結果 |
| `spike_results/` | Spike / POC の検証ログ |
| `.benchmarks/` | pytest-benchmark の履歴 (比較用) |
| `.import_linter_cache/` | import-linter キャッシュ |
| `.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/` | 各ツールのキャッシュ |
| `.venv/` | Python 仮想環境 |
| `node_modules/` | Tailwind ビルド等のための Node 依存 |

これらは **「再生成可能」** という共通点で gitignore 対象としています。

---

## 設定ファイル (リポジトリ管理)

| ファイル | 意図 |
|---|---|
| `pyproject.toml` | Python パッケージ + ruff / mypy / pytest 設定 |
| `.importlinter` | レイヤ依存契約 (7 契約) |
| `mypy.ini` | 型チェック設定 |
| `alembic.ini` | DB マイグレーション設定 |
| `mkdocs.yml` | MkDocs 設定 |
| `package.json` | Tailwind ビルド用 npm 依存 |
| `tailwind.config.js` | Tailwind 設定 |
| `playwright.config.ts` | E2E テスト設定 |
| `AGENTS.md` | Codex CLI / Claude Code 共通ガイド |
| `CLAUDE.md` | Claude Code プロジェクト指示 |

---

## "なぜこの構成にしたか" のサマリ

1. **依存方向を物理的に強制したい** → ヘキサゴナル 6 層 + import-linter
2. **テストを CI ステージ別に走らせたい** → `tests/` 配下を種別で分割
3. **シークレットの混入事故を構造で防ぎたい** → `state/` を完全 gitignore、`config/` は安全版のみ
4. **プロセス記録と配布ドキュメントを混同させたくない** → `doc/` (内向き) と `docs/` (外向き) を別建て
5. **運用と日常デバッグを分けたい** → `scripts/` (自動化 / CI) と `tools/` (開発者 ad-hoc)
6. **能力ベースで命名したい** → `infrastructure/` 配下は技術名でなく能力名 (storage / search / acl / llm 等)
7. **対応関係を機械的に追えるようにしたい** → `tests/unit/` は `src/feature_locator/` を反映

これらは互いに強化し合っており、たとえば「storage を SQLAlchemy から別 ORM に替える」変更は `infrastructure/storage/` だけに閉じる、というように **変更影響範囲をフォルダ境界で予見できる** ことを目指した設計です。

---

## 参考リンク (リポジトリ内)

- `doc/output/04_architecture.md` — 詳細アーキテクチャ設計
- `doc/output/01_requirements.md` — 要件定義
- `doc/output/10_implementation_workflow.md` — 実装ワークフロー
- `.importlinter` — レイヤ依存契約の実装
- `AGENTS.md` — エージェント (Codex / Claude Code) 向けガイド
