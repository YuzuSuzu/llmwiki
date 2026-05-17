# T24c 本番デプロイ後 serve 動作検証レポート

- **日時**: 2026-05-17 (UTC 07:16-07:25)
- **検証担当**: Quality Engineer (Claude Opus 4.7)
- **対象**: `feature-locator serve` (FastAPI + uvicorn, host=127.0.0.1, port=8443)
- **環境**: Windows 11, Python 3.11.9 (.venv), `state/index.db` (260 features)
- **手法**: 直接 HTTP (curl) + Playwright MCP によるブラウザ自動化

---

## 1. 起動結果

| 項目 | 値 |
|---|---|
| 起動コマンド | `PYTHONUTF8=1 .venv/Scripts/python.exe -m feature_locator.cli serve -c config/default.yaml --host 127.0.0.1 --port 8443 --db state/index.db` |
| Bind | `http://127.0.0.1:8443` (TLS 未設定、平文 HTTP) |
| 起動所要時間 | 約 2 秒 (uvicorn `Application startup complete` まで) |
| 終了方法 | TaskStop (uvicorn を SIGTERM 相当で停止) |

### 起動ログ抜粋 (構造化 JSON)

```
{"timestamp": "2026-05-17T16:16:48", "level": "INFO", "logger": "feature_locator.infrastructure.credential.dpapi_provider", "message": "pywin32 (win32crypt) not available; DpapiCredentialProvider disabled"}
{"timestamp": "2026-05-17T16:16:49", "level": "INFO", "logger": "feature_locator.application.admin.auth_services", "message": "Auth TOTP storage: pywin32 unavailable, using FakeCredentialProvider"}
{"timestamp": "2026-05-17T16:16:49", "level": "INFO", "logger": "feature_locator.web.templating", "message": "templates initialized", "directory": "doc/screenshots/t24c/src/feature_locator/web/templates"}
{"timestamp": "2026-05-17T16:16:49", "level": "INFO", "logger": "__main__", "message": "serve starting", "host": "127.0.0.1", "port": 8443, "config": "config\\default.yaml"}
INFO:     Uvicorn running on http://127.0.0.1:8443 (Press CTRL+C to quit)
```

### 補足: 起動前に必要だった準備

1. `alembic upgrade head` で migration `0003_add_audit_viewer_role` を適用 (`users.role` カラム追加)。
2. `feature-locator user-add admin --admin ...` で admin ユーザを 1 件作成 (検証前は users 0 件)。

これらは **指示書では「適用済」と記載されていたが、実 DB では未適用** であった (Issue #1 参照)。

---

## 2. ヘルスチェック結果

| エンドポイント | 結果 |
|---|---|
| `GET /health` | `HTTP/1.1 200 OK`, `{"status":"ok","component":"feature-locator-api"}` |
| `GET /healthz` | 未実装 (404 想定、未確認) |
| `GET /metrics` | 未実装 (本リポジトリの handlers 上に router なし) |

- 実装場所: `src/feature_locator/api/handlers/health.py` (router prefix なし、`/health` のみ)。
- 認証不要 (AuthMiddleware の `PUBLIC_PATHS` に含まれる)。
- レスポンス content-type は `application/json`。

---

## 3. 認証フロー結果

### 3.1 admin ユーザ作成

```
created user_id=1 username=admin
sid=S-1-5-21-0-0-0-*** role=admin is_admin=True
TOTP provisioning URI: otpauth://totp/Feature%20Locator%3Aadmin?secret=<REDACTED>&issuer=Feature%20Locator&algorithm=SHA1&digits=6&period=30
```

(scope: 検証専用ダミー SID, password は本レポート末でローテーション対象)

### 3.2 Web UI ログイン

| ステップ | 結果 | エビデンス |
|---|---|---|
| `GET /login` 表示 | 200 OK, フォーム描画 (ユーザ ID / パスワード / TOTP) | `doc/screenshots/t24c/login_form.png` |
| `POST /login` (初回試行、外部 UTC TOTP) | 401 Unauthorized, reason=`totp_invalid` | **Issue #2** |
| `POST /login` (server-clock TOTP) | 302 → `/search`, セッション Cookie + CSRF Cookie 発行 | `doc/screenshots/t24c/search_initial.png` |
| `GET /search` (authenticated) | 200 OK, header に `admin admin` 表示 | snapshot 確認済 |
| Cookie 属性 | `HttpOnly`, `SameSite=Lax` (FL_COOKIE_SECURE 未設定なので `Secure` なし) | 観測 |

### 3.3 未認証アクセス

| リクエスト | 結果 | 備考 |
|---|---|---|
| `GET /search` (Web UI) | `302 Found` → `/login?next=%2Fsearch` | 期待通り redirect |
| `GET /search-feature?q=FastAPI` (API) | `401 Unauthorized`, body=`{"code":"unauthorized","message":"session is required"}` | 期待通り |

---

## 4. 検索 3 クエリ結果

### 4.1 Web UI 経由 (`GET /search?q=...`, fetch API で 3 回測定)

| クエリ | HTTP | hit 件数 | avg latency | max latency |
|---|---|---|---|---|
| `FastAPI` | 200 | **0** (画面: 「該当する機能が見つかりませんでした」) | 50.5 ms | 60.3 ms |
| `ブラシ機能` | 200 | **0** | 57.6 ms | 66.0 ms |
| `Junko-API` | 200 | **0** | 50.3 ms | 61.1 ms |

スクリーンショット: `doc/screenshots/t24c/search_fastapi_zero_result.png`

### 4.2 SearchService 直接呼び出し (ACL bypass、参考値)

| クエリ | hit 件数 | avg latency (5回) | 上位 hit |
|---|---|---|---|
| `FastAPI` | 1 | 13.6 ms | feature_id=6, canonical=`FastAPI`, score=1.000, files=14 |
| `ブラシ機能` | 1 | 2.1 ms | feature_id=4, canonical=`ブラシ機能`, score=1.000, files=5 |
| `Junko-API` | 1 | 1.8 ms | feature_id=3, canonical=`Junko-API`, score=1.000, files=2 |

→ **検索エンジン (FTS5 + ranker) 自体は正常動作**。Web UI 経由で 0 件になっているのは、`feature_acls` / `file_acls` テーブルが空 (count=0) で、ACL middleware が fail-closed (config: `acl.fail_mode: closed`) により `visible_file_ids=set()` を渡しているため。これは Issue #3 参照。

### 4.3 Wiki 詳細ページ表示

- `GET /impact/6` (FastAPI feature) → 200 OK、サマリ指標 / 共起機能 / 機能メタデータ region が描画。
- スクリーンショット: `doc/screenshots/t24c/impact_fastapi.png`

### 4.4 XSS / 不正クエリ

- `GET /search?q=<script>alert(1)</script>` (URL encoded) → 200 OK, body 内に raw `<script>` タグなし (`&lt;script&gt;` に escape)。`document.querySelector('main script')` は null。
  - Jinja2 autoescape が機能していることを確認。

---

## 5. 発見した Issue

### Issue #1 [Medium]: migration `0003_add_audit_viewer_role` が未適用

- **症状**: `feature-locator user-list` 実行で `sqlite3.OperationalError: no such column: role` が発生。
- **原因**: `state/index.db` の alembic revision が `0002_audit_action_calibrate_quality` 止まりで、`0003` 未適用。
- **指示書との差分**: 指示書には「audit_viewer migration 適用済」とあるが、本検証時点 (2026-05-17 16:15 JST) の DB では未適用。
- **対処**: `python -m alembic upgrade head` で `0003` を適用 (本検証で実施済)。
- **本番リスク**: 同様の差分が残ると、user-list / user-add 全 admin CLI が即座に落ちる。本番デプロイ runbook に `alembic upgrade head` の事前実行を明示すべき。

### Issue #2 [**Critical**, Production Blocker]: TOTP 検証が外部 authenticator アプリと不整合

- **症状**: 標準的な TOTP authenticator アプリ (Google Authenticator 等) が生成するコードが常に「totp_invalid」で拒否される。当環境 (Windows JST = UTC+9) では 9 時間 (32400 秒) のズレが生じる。
- **再現手順**:
  1. UTC 時刻ベースで TOTP コード生成 (`pyotp` / 実機 authenticator と同等)
  2. Web /login にコード入力
  3. → 401 `totp_invalid` (window=±1 step 程度では救済されない)
- **原因 (コード調査結果)**:
  - `src/feature_locator/application/admin/auth_services.py:60-63` の `Clock.now()` は `datetime.now(UTC).replace(tzinfo=None)` で **tz-naive UTC** を返す。
  - `src/feature_locator/domain/services/totp_service.py:106-108`, `139-140` は受け取った datetime に対し `int(now.timestamp())` を呼ぶ。
  - tz-naive datetime の `.timestamp()` は POSIX 仕様で **ローカルタイムとして解釈** される → JST 環境では UTC より +9h ずれた counter が算出される。
  - 結果: サーバ内部で生成/検証する場合は naive=naive で一貫し動作するが、UTC ベースの外部 authenticator とは恒久的に不一致。
- **エビデンス**:
  ```
  aware ts: 1779002493
  naive ts: 1778970093  (diff=-32400s = -9h)
  ```
- **影響範囲**:
  - 全 admin (TOTP 必須) の本番ログイン不可。
  - step-up MFA (`/ui/admin/audit-log` 等) も同様に不可。
  - 検証は「サーバ内部の naive clock で生成したコード」を入力することで暫定 bypass したが、運用上は実機認証アプリが必須。
- **修正方向 (コード修正は別エージェント担当)**:
  - `Clock.now()` を tz-aware UTC で返す (現在の `.replace(tzinfo=None)` を削除)。あるいは
  - `TotpService._compute_code` 内で `now.replace(tzinfo=UTC).timestamp()` または `calendar.timegm(now.utctimetuple())` を使用して naive を強制 UTC 解釈する。
  - いずれにせよ tz-aware/naive の境界を明確化する単体テスト追加が必須 (`zoneinfo("Asia/Tokyo")` を `os.environ['TZ']` で固定して走らせる回帰テスト推奨)。

### Issue #3 [High]: ACL テーブル空による Web UI 検索 0 件

- **症状**: 全クエリ Web UI 経由で 0 件 hit。同条件で SearchService 直叩きは正常に hit。
- **原因**: `feature_acls` / `file_acls` テーブル count=0。 config の `acl.fail_mode: closed` により、ACL 未登録 file は不可視。
- **本番リスク**: `scan` 完了後に ACL 同期 (push on scan + pull verify) が走る設計だが、本実機データでは ACL 同期が実行されていない / 結果が persist されていない可能性が高い。本番デプロイ手順で `feature-locator scan` 後に ACL 同期完了を確認するゲートが必要。
- **対処指針**: `feature_acls` の populate を runbook に追加、または fail-mode を `dev` 用に `open` に切り替えて再検証。

### Issue #4 [Low]: pywin32 未インストールによる本番 guard 抵触

- **症状**: `pywin32 (win32crypt) not available; DpapiCredentialProvider disabled` 警告。本検証は `FL_ENV=production` 未設定で起動したため pass したが、本番起動時は `_require_production_dpapi()` で `RuntimeError` となる。
- **対処**: 本番ホストでは `pip install pywin32` を必須として runbook 化、もしくは別途 conda 環境を用意。

### Issue #5 [Info]: `/healthz`, `/metrics` 未実装

- 指示書に「`/healthz` か `/health` か `/metrics`」とあるが、現状実装は `/health` のみ。
- 構造化ログでは uvicorn の access log 行が **非 JSON** (uvicorn 既定 plain text フォーマット)。ヘルスチェックそのものは JSON だが、サーバ全体としては log フォーマット混在。
- Kubernetes / 監視基盤連携時は liveness/readiness 分離 (`/health/ready` の TODO がコメントに残存) と、uvicorn の `access_log` を logging dictConfig で JSON 化する作業が必要。

---

## 6. 総合判定

### **Action Required (本番ブロック)**

**根拠**:

1. **Issue #2 (Critical)**: 外部 authenticator アプリで admin がログインできない。本番では admin 操作が一切不可になる。tz-naive vs aware の混在は単純な bug fix で解消可能だが、修正前は production 昇格不可。
2. **Issue #3 (High)**: 検索結果 0 件は ACL 未同期が原因。「実機データ 260 features」が見えない状態では検索機能が事実上機能しない。ACL 同期手順の整備が必須。
3. **Issue #1 (Medium)**: deploy runbook に migration 適用ステップが抜けている可能性。

### 動作確認できた事項 (Production Ready 側)

- uvicorn 起動 / `/health` 応答 / 認証 middleware (302 redirect / 401 JSON) / Cookie 発行 / XSS escape / SearchService 単体性能 (avg < 15 ms) / Impact ページ描画。

### 次アクション

1. `Clock.now()` 修正 (Issue #2) → TOTP 回帰テスト追加。
2. `feature_acls` populate の runbook 化 (Issue #3)。
3. `alembic upgrade head` を deploy script の必須ステップに昇格 (Issue #1)。
4. pywin32 を deploy ホストにインストール (Issue #4)。
5. 修正後、本検証を fresh ホストで再実行し Production Ready 判定を取り直す。

---

## 付録: 取得アーティファクト

- `doc/screenshots/t24c/login_form.png` (login form 描画)
- `doc/screenshots/t24c/search_initial.png` (login 直後の /search ページ)
- `doc/screenshots/t24c/search_fastapi_zero_result.png` (FastAPI クエリ 0 件結果)
- `doc/screenshots/t24c/impact_fastapi.png` (Impact analysis for feature_id=6)
- `logs/serve_verify.log` (uvicorn / 構造化ログ、一時保管・gitignore 対象)
- Playwright snapshots: `.playwright-mcp/page-2026-05-17T07-*.yml` (検証セッション後に削除済、gitignore 追加)

(機密情報: TOTP secret, 検証用 admin パスワードは本レポートからマスク済。Provisioning URI 内の secret は redacted。)
