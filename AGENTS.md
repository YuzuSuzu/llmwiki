# AGENTS.md — Feature Locator プロジェクト指示書

このファイルは Codex CLI / Claude Code 等の AI コーディングエージェントが本プロジェクトで作業する際に最初に読むことを想定したガイドです。
(Codex CLI は `AGENTS.md`、Claude Code は `CLAUDE.md` を慣習的に参照します。本プロジェクトは AGENTS.md を正本とし、両ツール共通で利用します。)

---

## 1. プロジェクト概要

**Feature Locator** — Windows 11 オンプレ環境向け社内文書検索基盤。

- 用途: NTFS ACL と統合した可視性フィルタ付きの社内ドキュメント検索 / 影響範囲分析 / 自然言語問い合わせ (LLM)
- 形態: FastAPI Web UI + Typer CLI (両 entry point)
- 状態: PoC / Phase 6+ (T24 系 hardening 進行中)
- 対象ユーザ: 社内システム管理者 + 一般利用者

---

## 2. 技術スタック

| 区分 | 内容 |
|---|---|
| Python | 3.11+ (`pyproject.toml` 参照、3.13 未満) |
| Web | FastAPI 0.136+ / Starlette 0.49.1+ (CVE 対応) / uvicorn |
| Template | Jinja2 (`src/feature_locator/web/templates/`) |
| Static | Tailwind CSS / htmx |
| DB | SQLite + FTS5 (WAL mode) / SQLAlchemy 2.0 / Alembic |
| 認証 | Argon2id + Session Cookie + CSRF + TOTP (RFC 6238) + Step-up MFA |
| Windows 連携 | pywin32 (NTFS ACL / DPAPI / SID lookup / WFP) — 任意 (extras `[windows]`) |
| LLM | Azure OpenAI (mode=external) / DisabledLlmAdapter (mode=none) |
| CLI | Typer |
| Test | pytest / pytest-asyncio / hypothesis / pytest-benchmark / pytest-cov |
| Lint | ruff (PEP8) / mypy / import-linter (7 contracts) |

---

## 3. アーキテクチャ (Hexagonal / Ports & Adapters)

6 層構成 (import-linter で強制):

```
api → application → domain ← infrastructure
             ↓
            db (raw)
```

| 層 | 役割 |
|---|---|
| `api/` | FastAPI handlers / middleware / schemas (DTO) / 認証 / レート制限 |
| `application/` | ユースケースサービス (search / impact / similarity / admin / llm / scanner / wiki) |
| `domain/` | ビジネスエンティティ / ポート (抽象 IF) / ドメインサービス (TOTP / hash chain / guardrail) |
| `infrastructure/` | OS / 外部依存の具体実装 (NTFS ACL / DPAPI / Azure OpenAI / markitdown / WAL clock 等) |
| `db/` | SQLAlchemy engine + raw queries (application からは direct import 禁止) |
| `scanner/`, `wiki/`, etc | バッチ系 |

**import-linter 7 contracts (KEPT 必須)**:
1. `api.handlers → db.raw` 禁止
2. `application → db.raw` 禁止 (R2-M-1)
3. `domain → infrastructure / db` 禁止 (DIP)
4. `api → db.raw` 禁止
5. `application → api` 禁止
6. `feature_locator → tests` 禁止
7. `calibration / scripts → tests` 禁止

検査コマンド: `PYTHONUTF8=1 .venv/Scripts/lint-imports.exe`

---

## 4. ディレクトリ構造 (主要)

```
C:\work\llmwiki\
├── src/feature_locator/         ← ソース本体 (上記 6 層)
│   ├── api/                     ← FastAPI 層
│   ├── application/             ← ユースケース層
│   ├── domain/                  ← ドメイン層 (pure)
│   ├── infrastructure/          ← Adapter 層
│   ├── db/                      ← SQLAlchemy + raw queries
│   ├── scanner/                 ← ファイルシステム巡回 + ACL 同期
│   ├── web/templates/           ← Jinja2 テンプレ
│   ├── web/static/              ← CSS / JS / 画像
│   ├── cli.py                   ← Typer CLI (2,100+ 行、T24-Q で分割予定)
│   └── config.py                ← YAML config ローダ
├── tests/
│   ├── unit/                    ← 単体テスト (702+ ケース)
│   └── spikes/                  ← 探索 (PoC) スパイク
├── doc/                         ← 設計ドキュメント
│   ├── output/                  ← 番号付き正本 (01_requirements / 04_architecture 等)
│   ├── adr/                     ← Architecture Decision Records
│   └── runbooks/                ← 運用手順 (preflight / acl_sync / pywin32_setup)
├── state/                       ← runtime 状態 (.gitignore)
│   ├── index.db                 ← SQLite + FTS5
│   ├── config.yaml              ← 開発用 config (機密扱い、gitignore 内)
│   ├── CREDENTIALS.local.md     ← admin TOTP secret 等 (絶対 commit しない)
│   └── secrets/                 ← 鍵類
├── pyproject.toml               ← 依存 + lint 設定
├── mypy.ini, .importlinter      ← 型検査 / レイヤ規約
└── alembic.ini                  ← マイグレーション設定
```

---

## 5. 開発コマンド (Windows / PowerShell or git-bash)

⚠️ **重要**: `PYTHONUTF8=1` 環境変数が必須。mypy.ini / .importlinter が UTF-8 で書かれており、CP932 ロケールでは configparser が読めない。

### テスト
```bash
PYTHONUTF8=1 .venv/Scripts/python.exe -m pytest tests/unit -q --ignore=tests/spikes
# 期待値: 702 passed / 3 skipped (pywin32/openpyxl 環境依存 SKIPPED)
```

### Lint
```bash
PYTHONUTF8=1 .venv/Scripts/python.exe -m ruff check src/ tests/        # PEP8 / RUF
PYTHONUTF8=1 .venv/Scripts/python.exe -m ruff format src/ tests/       # format (慎重に)
PYTHONUTF8=1 .venv/Scripts/python.exe -m mypy src/feature_locator/     # 型検査
PYTHONUTF8=1 .venv/Scripts/lint-imports.exe                            # レイヤ規約 (7/7 KEPT 必須)
```

### DB
```bash
PYTHONUTF8=1 .venv/Scripts/python.exe -m alembic upgrade head          # マイグレーション
PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli db-current
```

### サーバ起動 / バッチ
```bash
# config 必須。--db は省略可 (T24-W で修正済、cwd 起点 state/index.db を使う)
PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli serve --config state/config.yaml --port 8443
PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli scan --config state/config.yaml
PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli daily --config state/config.yaml
```

### ユーザ作成
```bash
PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli user-add USERNAME \
    --admin --sid "S-1-5-21-..." --password "..." \
    --display-name "..."
# TOTP は出力末尾の otpauth URI を Authenticator アプリ登録 (または state/get_totp.py で直接生成)
```

---

## 6. セキュリティ制約 (絶対遵守)

1. **`.env` / `state/secrets/` / `state/CREDENTIALS.local.md` の内容を読み出さない・表示しない・commit しない**
2. **GitHub remote への `git push` 禁止** — リポジトリは public、本プロジェクトは local commit のみ
3. **ADR-011 (Read-Only Source Policy)**: `config.scan.target_roots` 配下は厳格に読み取り専用。書き込み・移動・削除を一切しない
4. **本番では pywin32 必須** (`FL_ENV=production` で起動時 guard)。開発では fallback 動作 (Fake credential / null SID)

---

## 7. コーディング規約 (短縮版、詳細は CLAUDE.md / dotfiles 参照)

- すべての応答・コメント・docstring は日本語
- import 順: 標準ライブラリ → サードパーティ → ローカル (isort = ruff I)
- 型ヒント必須 (mypy strict 寄り)
- ファイルパスは `pathlib.Path` を使う
- 例外: `except Exception:` の広域捕捉禁止、想定例外を明示
- 構造化ログ (JSON) — `logger.info("event_name", extra={...})`
- 入力値バリデーション必須 (Pydantic schema + ガード節)
- 1 ファイル 1 commit (Conventional Commits 形式)
- コミット前に lint / pytest 実行
- T24-N 以降の新規ファイルは「初心者向け詳細コメント」基準で書く (rate_limit.py 参照)

### Conventional Commits 例
- `feat(api): add bulk feature search endpoint`
- `fix(auth): prevent username enumeration via timing equalization`
- `perf(search): replace O(N) scan with indexed query (T24-L)`
- `sec(auth): OBO SID OS-token verification (T24-O / P2 #2)`
- `chore(lint): ruff clean baseline (T24-P)`
- `docs(api): add beginner-oriented inline commentary to rate_limit.py`
- `i18n(web): translate remaining English text (T24-Y)`

---

## 8. 進行中タスク (2026-05-18 時点)

完了済みは `git log --oneline` で確認。pending:
- T24-Q: cli.py (2,100+ 行) sub-Typer 分割 + coverage 強化
- T24-X: 検索窓 placeholder 残留バグ (実行中、別 worktree)
- T24-Y: Web UI 全画面 日本語化 (実行中、別 worktree)
- Plan B: T24-N/O/P の DR×2 完全版 (Plan A で手動取り込み済、品質補完)

---

## 9. 主要ドキュメント (深掘り用)

- `doc/output/01_requirements.md` — 要件 (FR / NFR 一覧、v1.0)
- `doc/output/04_architecture.md` — アーキ全体図
- `doc/output/52_t22_deployment_report.md` — デプロイ手順
- `doc/output/55_t24h_source_audit_report.md` — 総点検レポート (P0-P3 全件)
- `doc/output/58_t24w_config_db_path_bug.md` — 最新 P1 bug fix
- `doc/runbooks/preflight_checks.md` — 起動前チェック
- `doc/runbooks/acl_sync.md` — ACL 同期手順
- `doc/runbooks/pywin32_setup.md` — Windows extras セットアップ
- `doc/adr/ADR-011-read-only-source.md` — Read-Only Source Policy

---

## 10. Codex CLI 利用時の追加メモ

### 初回セットアップ (一度だけ)
```bash
codex login                                  # ChatGPT 連携 (Pro / Team プラン)
# または環境変数 OPENAI_API_KEY を設定
cd C:\work\llmwiki
codex                                        # AGENTS.md が自動で読まれる
```

### 一般的な使い方
```bash
codex "Hexagonal レイヤ構成を変えずに similarity_service の N+1 を消して"
codex exec --output-last-message - "テスト走らせてレポート"
codex review                                 # PR/作業ブランチのコードレビュー
```

### MCP サーバ追加 (推奨)
```bash
codex mcp add filesystem   # ローカルファイル操作
codex mcp add github       # GitHub 連携 (push しないこと)
```

### 注意
- 本プロジェクトは `git push` 禁止 (上記セキュリティ制約 #2)。codex に "PR を作って" 等指示しない
- 機密ファイル (state/secrets/, .env) を読ませない (codex に質問内容で渡さない)
- 長期実行タスクは `codex exec` (非対話) 推奨
