# Secret Inventory (T24-BW-6)

最終更新: 2026-05-25
適用範囲: Feature Locator 全環境 (PoC / Staging / Production)
関連要件: NFR-S-20 (機密ハッシュ化), NFR-S-21 (Secret 管理), AC-05a/b
監査担当: T20 監査レビュー前に本ドキュメントを確認のこと

## 1. このドキュメントの目的

`.env` / 環境変数 / Windows Credential 経由で受け取る **すべてのシークレット**
を一覧化する。インシデント時のローテーション手順、漏洩時の対応、ローカル開発時
の取扱い注意を 1 箇所に集約する。

> **重要**: `.env` ファイル自体は `.gitignore` 済 + CLAUDE.md グローバルルール
> で「Never read / display / commit」と明示。本 Runbook は **変数名と用途** のみ
> を文書化し、**実値は絶対に記載しない**。

## 2. シークレット一覧

### 2.1 LLM 連携 (`feature_locator.api` / `application/llm`)

| 環境変数 | 必須条件 | 用途 | デフォルト |
|---------|---------|------|-----------|
| `FL_OPENAI_API_KEY` | `llm.mode=openai_api` (T24-BY) | OpenAI 公式 API (api.openai.com) 認証 | `(未設定)` |
| `FL_AZURE_OPENAI_API_KEY` | `llm.mode=embedded` | Azure OpenAI Chat Completions 認証 | `(未設定)` |
| `FL_AZURE_OPENAI_ENDPOINT` | `llm.mode=embedded` | Azure OpenAI tenant endpoint (`https://*.openai.azure.com`) | config.yaml `llm.azure_endpoint` 優先 |
| `FL_AZURE_OPENAI_ALLOWED_HOSTS` | optional | L2 URL allowlist 追加 host (社内承認手続き必要) | `(未設定)` |
| `FL_LLM_EXTERNAL_SEND_DISABLED` | optional | T24-BW-1 kill-switch。`true`/`1` で外部 LLM 呼出を runtime 完全ブロック | `false` |
| `FL_LLM_MIN_RESPONSE_LATENCY_SEC` | optional | NFR-S-17 タイミング攻撃対策の padding (秒) | `0.2` |
| `FL_LLM_MODE` | optional (CLI のみ) | `tools/ask.py` 経由で mode 上書き | config 優先 |

### 2.2 認証 / Session (`feature_locator.api.auth`)

| 環境変数 | 必須条件 | 用途 | デフォルト |
|---------|---------|------|-----------|
| `FL_CURSOR_SECRET` | production 推奨 | 検索結果 cursor (offset) の HMAC 署名鍵 | dev 用 fixture |
| `FL_REQUIRE_CURSOR_SECRET` | production | `1` で `FL_CURSOR_SECRET` 未設定時に起動拒否 | `0` |
| TOTP secret (per-user) | TOTP 有効時 | `DpapiCredentialProvider` (DPAPI 暗号化) / FakeCredentialProvider | DB に暗号化保存 |

### 2.3 監査 (`feature_locator.audit_service`)

| 環境変数 | 必須条件 | 用途 | デフォルト |
|---------|---------|------|-----------|
| `FL_AUDIT_QUESTION_SALT` | production 推奨 | `/ask` 質問本文の HMAC-SHA256 ハッシュ化 salt (NFR-S-20) | プロセス起動時のランダム |

### 2.4 ネットワーク / Observability

| 環境変数 | 必須条件 | 用途 | デフォルト |
|---------|---------|------|-----------|
| `METRICS_ALLOWED_IPS` | production | `/metrics` の IP allowlist (CIDR カンマ区切り) | `127.0.0.1` |
| `FL_ENV` | optional | `production` で fail-fast / strict モード | `(未設定 = dev)` |
| `FL_CONFIG_PATH` | optional | config.yaml の絶対パス上書き (serve コマンド以外) | `state/config.yaml` 推定 |
| `FL_DB_PATH` / `FEATURE_LOCATOR_DB_PATH` | optional | DB ファイルパス上書き | `state/index.db` |
| `FL_ADMIN_SID` | dev | admin user 初期化用 SID | `(未設定)` |

### 2.5 ログ・運用

| 環境変数 | 必須条件 | 用途 | デフォルト |
|---------|---------|------|-----------|
| `LOG_LEVEL` | optional | logging level (`INFO` / `DEBUG`) | `INFO` |
| `LOG_DIR` | optional | log 出力ディレクトリ | `logs` |
| `LOG_RETENTION_DAYS` | optional | TimedRotatingFileHandler 保持日数 | `3` |
| `INCIDENT_LOG_PATH` | optional | incident_logger 出力先 | `logs/incidents/` |
| `FL_USE_SCIPY` | optional | calibration で scipy 使用フラグ | `0` |

## 3. ローテーション手順

### 3.1 LLM API key (`FL_OPENAI_API_KEY` / `FL_AZURE_OPENAI_API_KEY`)

**推奨ローテーション周期: 90 日 (compliance に従う)**

1. プロバイダ管理画面 (OpenAI / Azure Portal) で新 API key 発行
2. `.env` を編集して新値を書き込む (旧値は 1 行コメントアウトで保持)
3. **kill-switch 一時有効化** (リスク削減のため): `FL_LLM_EXTERNAL_SEND_DISABLED=true`
4. サーバ再起動 (新値を読み込ませる)
5. 動作確認 (1 件の /ask テスト)
6. kill-switch 解除 (`FL_LLM_EXTERNAL_SEND_DISABLED=false`)
7. プロバイダ管理画面で **旧 key を失効**
8. `.env` のコメントアウト旧値を削除

### 3.2 Cursor secret (`FL_CURSOR_SECRET`)

**推奨ローテーション周期: 180 日**

1. 新 secret 生成: `python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. `.env` を編集 → サーバ再起動
3. 影響: 既存検索結果ページの cursor (`?cursor=...`) が無効化 → 再検索が必要 (UX 影響あり)

### 3.3 Audit question salt (`FL_AUDIT_QUESTION_SALT`)

**ローテーションは原則しない** (過去 audit_log の整合性確保のため)。やむを得ない場合:

1. 新 salt 生成
2. 旧 salt は監査担当に渡して保管 (過去 hash 再計算が必要な場合の備え)
3. `.env` 更新 → サーバ再起動

## 4. 漏洩時の即時対応

### 4.1 LLM API key 漏洩疑い

```powershell
# 即時 kill-switch ON
$env:FL_LLM_EXTERNAL_SEND_DISABLED="true"
# サーバ再起動 (orchestration script で kill + restart)
```

その後 §3.1 のローテーション手順を実施。OpenAI/Azure 管理画面で旧 key の **無効化 + 使用ログ確認** (異常使用の有無)。

### 4.2 Cursor secret 漏洩

- 即時新値に切替 (§3.2)
- 既存 session の cursor は全失効するが、副作用は再検索のみで安全

### 4.3 Audit salt 漏洩

- ハッシュ化質問本文の rainbow table 攻撃が可能になる
- audit_log の question_hash 列を `NULL` 更新するか、archive して新 salt で再運用

## 5. 開発機での取扱い

### 5.1 `.env` の場所

- **必ず** プロジェクトルート直下 (`C:\work\llmwiki\.env`) に置く
- `.gitignore` で除外済 (`*.env` パターン)
- `.env.example` は **値を含めず変数名のみ** で commit OK

### 5.2 禁止事項 (CLAUDE.md 整合)

- `.env` の内容を **コード上に表示** しない (`cat .env` / `Read` ツール禁止)
- `.env` を **commit** しない (`git add .env` は事故の元)
- API key を Slack / Email / issue tracker に **平文で貼らない** (必要なら短期 secret で共有)

### 5.3 dev / production 切替

```yaml
# state/config.yaml (dev)
llm:
  mode: codex_cli           # ChatGPT auth (codex login)
auth:
  totp_required: false
  acl_enforce: false
safety:
  external_send_disabled: false  # 通常運用
```

```yaml
# state/config.yaml (production 推奨)
llm:
  mode: embedded             # Azure OpenAI 本番 tenant
  azure_endpoint: "https://prod-...openai.azure.com"
auth:
  totp_required: true
  acl_enforce: true
safety:
  external_send_disabled: false  # 必要時のみ true (インシデント対応)
```

## 6. 関連参照

- `doc/runbooks/llm_egress_defense.md` — L1/L2 二重防御 + mode 別使い方
- `doc/runbooks/dpapi_key_rotation.md` — TOTP secret rotation
- `doc/runbooks/incident_logging.md` — インシデント時の audit 整合性
- `src/feature_locator/config.py` — `LlmConfig` / `SafetyConfig` 定義
- `src/feature_locator/api/constants.py` — `FL_COOKIE_SECURE` / `FL_ENV` 等
- CLAUDE.md / `.gitignore` — 多重防御 (read / commit 禁止)
