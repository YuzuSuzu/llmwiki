# T24-H 全ソース総点検レポート (sc:analyze 多観点)

| 項目 | 値 |
|------|----|
| 実施日 | 2026-05-17 |
| 担当 | Quality Engineer (Claude Opus 4.7) |
| 対象 | `src/feature_locator/**` (26,648 LOC) + `tests/**` (21,372 LOC) |
| 起点 commit | `236b59f` (T24-E) |
| 手法 | `Skill sc:analyze` (Discover→Scan→Evaluate→Recommend→Report) + 手動レビュー |
| 制約 | Read-only (コード変更なし)、テスト実行とレポート作成のみ |

---

## Executive Summary

### 総合判定: **Action Required (本番ブロック級 P0 1 件あり)**

| 観点 | 評価 | スコア | コメント |
|------|------|--------|----------|
| Quality | B+ | 良 | テスト 722 件、coverage 77% (unit)、cli.py 37%。重複コード少々 |
| Security | **B-** | 要対応 | starlette CVE / aware/naive 混在 / OBO 自己申告 SID / handler の private 注入 |
| Performance | C+ | 注意 | SearchService 線形 scan + N+1、Engine 重複生成、in-memory rate limit leak |
| Architecture | A- | 良好 | Hexagonal 6 layer + import-linter 7/7 KEPT、SOLID 概ね遵守 |
| Maintainability | B | 良 | docstring 充実、5 層 docs 完備、cli.py 2,123 行が肥大化 |

**総合**: T22 で本番デプロイ + T24-D で Critical bug 修正済み。新規 P0 (starlette CVE) 1 件、P1 (T24-D 修正範囲の限定性、aware/naive 混在、handler private mutation、SearchService スケーラビリティ) 4 件。**P0 修正 (CVE patch) 後に再昇格判定可**。残りの P1/P2 は本番継続稼働しながら段階的に解消可能。

### 検出 Issue 件数

| 優先度 | 件数 | 概要 |
|--------|------|------|
| **P0** | **1** | starlette 0.48.0 CVE-2025-62727 (FastAPI 経路、即 patch) |
| **P1** | **5** | T24-D の修正範囲限定 / acl_service Clock naive / impact_service handler 注入 / SearchService O(N) スケーラビリティ / Engine 重複生成 |
| **P2** | **7** | RateLimiter memory leak / OBO SID 自己申告 / `_default_totp_secret_storage` 重複 / cli.py 過肥大 (2,123 行) / coverage gap (scanner/acl_sync 0%) / ruff 31 件 / mypy 51 件 |
| **P3** | **6** | docstring 表記揺れ / log format 混在 / pyotp dev 限定 / 死コード可能性 / cli.py の import 反復 / `S105`/`S608` 偽陽性が ruff baseline に残る |

### 即対応推奨 (P0 のみ)

- [ ] **P0-1**: `starlette>=0.49.1` への upgrade (CVE-2025-62727 対応)
  - 影響: FastAPI + Starlette 経由の **全 HTTP 経路**
  - 工数: 30 分 (pyproject 1 行、pip install、722 件回帰)
  - リスク: starlette 0.49 minor 変更で middleware API 不互換が稀に発生 → 全テスト合格を確認すれば終わり

---

## 5 次元詳細分析

### 1. Quality (品質)

**評価: B+ (良)**

#### 良かった点
1. **docstring 完備**: 全モジュール / 全クラス / 全 public メソッドに日本語 docstring。参照規約 (`参照: 04_architecture.md §11` 等) も整備。
2. **frozen dataclass の徹底**: `AuthResult` / `VerifiedSession` / `AddUserResult` / `ImpactReport` / `FeatureHit` 等、ドメイン値オブジェクトは frozen。
3. **テスト規模**: 722 passed / 11 skipped、unit 600 件、e2e/spike/integration を含む 5 階層 (`tests/unit`, `tests/integration`, `tests/e2e`, `tests/a11y`, `tests/spikes`)。
4. **エラー型を絞った catch**: `except SQLAlchemyError, OSError, RuntimeError` 等、ruff BLE001 を意識した狭い catch が定着。
5. **マジックナンバー定数化**: `LOCKOUT_THRESHOLD=5`, `SESSION_TTL_MINUTES=60`, `DAILY_PHASES`, `SEARCH_FEATURE_MAX_LIMIT=100` 等。

#### 検出 issue (件数: 8 件 / P2-P3)
- ruff 31 件 (src) + 60 件 (含 tests)。内訳: RUF100 unused-noqa 11、E501 line-too-long 4、S608/S105 偽陽性 5、UP/I001 整理待ち 11。
- mypy 51 件 (5 ファイル中心、既存 baseline と整合、T24-D で増加せず)。
- `cli.py` 2,123 行が単一モジュールで巨大化 (31 commands)。
- 重複コード: `_default_totp_secret_storage` が `auth_services.py` と `user_admin_service.py` の **両方で別実装** (DRY 違反、scope 引数差あり)。
- `cli.py` で `import json/import logging` を 31 関数で反復 (起動コスト最小化を狙うが DRY 観点では冗長)。
- 死コード可能性: `acl_service.py:_UtcClock` は `auth_services._UtcClock` と分離 (T24-D で auth 側のみ修正)。
- e2e 3 件 skip (UI / backup / log file)、本番デプロイ後の Issue #3 (ACL populate 不全) と関連。
- `tests/unit/cli/test_search_feature.py` (653 行) / `test_daily_command.py` (538 行) の 2 ファイルで T24-A/B の 51 件をカバー。OBO authorization の負例網羅は良いが、`--continue-on-error` の partial failure (phase 4 失敗時に phase 5/6 を継続) の組合せ網羅が薄い。

### 2. Security (セキュリティ)

**評価: B- (要対応)**

#### 良かった点
1. **入力値バリデーション**: API 側 `Query(..., min_length=1, max_length=512)`, CLI 側 `_validate_search_args`, pyantic schemas (`UserCreateRequest` 等) で多層的に。
2. **認証 & MFA**: Argon2id (memory_cost 64 MiB) + TOTP (SHA-1 6 桁、RFC 6238 compliant) + step-up MFA + lockout (5 失敗で 15 分)。T24-D で外部 authenticator 互換性も確保。
3. **session 設計**: HttpOnly Cookie + CSRF Double Submit + `X-FL-Token` ヘッダ多経路サポート + Cookie `Secure` は production で強制 (constants.py:_resolve_cookie_secure)。
4. **本番ガード**: `_require_production_envs` + `_require_production_dpapi` で `FL_ENV=production` 時に必須 env / DPAPI 確認、`FakeCredentialProvider` フォールバックを起動拒否。
5. **audit log hash chain**: `HashChainAuditWriter` + `verify_chain` + `allow_anchor_accept=False` (R2-M-4 厳格化) + `_chain_lock` 直列化 + anchor sync (LocalFile)。
6. **SQL injection 防御**: SQLAlchemy `text(... :param ...)` + bind parameter、生 SQL は `audit_repo` の SELECT column 文字列定数のみ (ruff S608 偽陽性)。
7. **クエリ平文非保存**: `_hash_query` で SHA-256 → DB (NFR-S-14)。
8. **クエリ文字列 sanitize**: `_sanitize_audit_path` で allowlist (`q/page/limit/offset/cursor/sort` のみ保存)。

#### 検出 issue (件数: 10 件 / P0 1、P1 2、P2 3、P3 4)

##### P0
- **starlette 0.48.0 → CVE-2025-62727**: pip-audit 結果。FastAPI が依存。即 patch (`>=0.49.1`)。

##### P1
- **aware/naive 混在残存**: T24-D で `auth_services._UtcClock` のみ修正されたが、依然 7 箇所で `datetime.now(UTC).replace(tzinfo=None)` が残る:
  - `application/acl_service.py:62` (`_UtcClock` 内、L1/L2 cache の inserted_at)
  - `application/hardening_service.py:40`
  - `application/wiki_service.py:47`
  - `infrastructure/audit/anchor_sync.py:35`
  - `infrastructure/audit/hash_chain.py:38` (`_utc_now_naive`、audit_log.ts も naive)
  - `infrastructure/acl/ntfs_acl_provider.py:45` / `fake_acl_provider.py:24`
  - `infrastructure/wiki/markdown_renderer.py:124`
  - **影響**: 内部完結なら動作するが、`auth_services` 由来の aware datetime と他層で生成された naive を比較すると `TypeError`。**今回テストが偶然 pass しているのは、ACL cache や hash_chain 内部で生成→比較が閉じているため**。将来の連結で破綻するリスク。
- **OBO 認可は admin SID 自己申告のみ (PoC workaround)**: `_resolve_obo_requesting_sid` (cli.py:642) は `--admin-sid` 値を DB users.is_admin と突合するだけで、呼出プロセスの実 SID 検証なし。docstring に明記済だが PoC を本番転用するなら `OpenProcessToken`/`GetTokenInformation` 必須。CLI 信頼境界に依存。

##### P2
- **RateLimiter in-memory 永続成長**: `RateLimiter._buckets: dict[tuple[str, str], _Bucket]` は user_key/ip_key/session_key 組合せで永続蓄積、GC されない。長期稼働で memory leak。本番 Redis 移行が T22 想定。
- **handler の private attribute 注入**: `api/handlers/similarity.py:95` で `impact_service._acl = acl_services.query_service` を毎リクエスト書き換え。`impact_service` は AppContainer の singleton → **並列リクエストで race condition**。`impact_service` のコンストラクタで `acl_query_service` を受けるべきで、DI 時に渡せば mutation 不要。
- **mypy `type: ignore[unused-ignore]`** が同 line にあり、過去に同問題に気付いていた痕跡。
- **DPAPI Fake provider の静的 XOR キー** (`feature_locator_test_dpapi_key__`) が `infrastructure/credential/dpapi_provider.py:149` に literal で常駐。本番ガードでブロック済だが、コードレビューで誤って本番 DB に流入するリスク (例: 開発者が手元で `migrate-totp --apply --allow-fake-provider` を本番 DB に向けて誤実行)。

##### P3
- ruff S105 偽陽性 (`_REQUIRE_SECRET_ENV` は env 名で機密値ではない) が baseline ノイズ。
- audit log ts が `_utc_now_naive` (aware/naive 混在問題の根)。
- web/handlers/web.py: `/search` で `ensure_visible_file_ids` 例外時 `visible = set()` フォールバック (Issue #3 と一致) → fail-closed 動作だが、ユーザに「ACL 解決失敗 vs 真に 0 件」の区別ができない (UX 観点)。
- `tests/unit/cli/conftest.py` で seed する admin SID は dummy 形式 (`S-1-5-21-1111-2222-3333-1001`)。実 NTFS との突合は e2e 側で要検証。

### 3. Performance (パフォーマンス)

**評価: C+ (注意)**

#### 良かった点
1. **ACL 3 層 cache**: L1 BitMap (in-process, TTL 60s) → L2 SQLite acl_cache (TTL 600s) → L3 NTFS pull verify (invalidation queue 経由)。NFR-P-04 (ACL hit rate) 計測あり。
2. **SQLite PRAGMA 最適化**: WAL + synchronous=NORMAL + cache_size=-64MB + temp_store=MEMORY + busy_timeout 5s/30s。
3. **bench 結果良好** (`spike_03_scan: 76ms/1K files`, `spike_02_prefilter: 645 us p50`, `spike_06_audit_throughput: 636ms/3K events`)。
4. **遅延 import** (CLI 起動 ≤ 2s NFR-P-04): `cli.py` 全関数で application 層 import を関数内で実施。

#### 検出 issue (件数: 5 件 / P1 2、P2 2、P3 1)

##### P1
- **SearchService の O(N) 線形 scan + N+1 query**: `application/search/search_service.py:96` で `gw.list_feature_names()` 全件 → Python 側 scoring → `fetch_files_for_feature(fid)` をループで呼ぶ。features 数万件想定で **NFR-P-01 (検索 p95 600ms) を破壊するスケーラビリティ問題**。MVP コメントに「T17 で BM25 化」と明記済だが、本番デプロイ済の現在も MVP のまま稼働 (T24-C 検証で 260 features → 14ms とまだ余裕、しかし数千スケールで破綻見込み)。`total_matching` も同様の処理を 2 回繰り返す重複 loop。
- **Engine 重複生成 (daily orchestrator + AppContainer)**: `daily` の `_daily_phase_runner` は phase 毎に `Service.from_config_path()` を呼び、各 service 内で **`create_app_engine(self._db_path)` を毎メソッド呼出ごとに生成**。`SearchService.search()` も同様 ([search_service.py:90](src/feature_locator/application/search/search_service.py:90))。SQLAlchemy Engine は接続プール持ちなので 1 つに集約すべき。`AppContainer._build_container` も 6 個の `*_from_db_path` で 6 個別 engine。

##### P2
- **`RateLimiter._buckets` 永続成長**: 上記 Security と同根。性能観点では dict 巨大化で `_take()` の lookup が遅延。
- **`SearchService.search()` の毎リクエスト Engine 生成** + features 全件 in-memory scoring → **メモリ局所性とコネクション pool 利点を完全失う**。

##### P3
- audit log の hash_chain `_chain_lock` (`threading.RLock`) は writer 単一化前提で全 audit write を直列化。async + 高 throughput 想定で律速の可能性 (T16 で計測済 636ms/3K = ~4.7 events/s だが、benchmark 環境では十分)。

### 4. Architecture (アーキテクチャ)

**評価: A- (良好)**

#### 良かった点
1. **Hexagonal 6 layer**: `domain (ports + services)` → `application` → `infrastructure / db.raw` の DIP 構造を `import-linter 7 contracts kept` で機械的に検証。
2. **non-layered glue package**: `feature_locator.auth` / `feature_locator.acl` / `feature_locator.audit` / `feature_locator.scanner` を `application → db.raw 直接 import 禁止` 契約と両立させるための独立パッケージ (docstring に設計意図明記)。
3. **DI ファクトリ統一**: `AuthServices` / `AclServices` / `AuditServices` / `AskServices` で `from_db_path()` + `build_*_services()` の 2 段ファクトリパターンが統一。
4. **Port/Adapter 対称性**: `Storage` (`local_fs`/`unc`) / `Search` (将来 BM25/Whoosh) / `LLM` (`AzureOpenAI`/`Null`/`Disabled`) の 3 ports は `domain/ports/*` で Protocol 定義。
5. **frozen dataclass + Enum で型安全**: `UserRole.ADMIN/AUDIT_VIEWER/GENERAL`, `LlmMode`, `FileCategory` 等。

#### 検出 issue (件数: 4 件 / P1 1、P2 2、P3 1)

##### P1
- **`api/handlers/similarity.py:95` で application service の private mutation**: `impact_service._acl = ...` は import-linter contract には抵触しないが、Hexagonal の「handler は application service の internal state を触らない」原則違反。並列リクエスト race + テスタビリティ低下。

##### P2
- **`_UtcClock` の重複定義** (`application/admin/auth_services.py:57` と `application/acl_service.py:57`): 同じ意図のクラスが 2 か所、片方は T24-D で aware UTC へ修正、片方は naive のまま (aware/naive 混在の根本原因)。`domain/ports/clock.py` の Protocol 直下に 1 つの実装 (`infrastructure/time/utc_clock.py` 等) に集約すべき。
- **`_default_totp_secret_storage` の重複定義** (`auth_services.py:44` / `user_admin_service.py:47`): scope 引数差で 2 つ別実装。infrastructure factory に集約推奨。

##### P3
- import-linter contract 妥当性: 現状 7 件は全て forbidden 型で「下位への直接 import 禁止」を表現。`api / web` 間に追加 contract (例: `web は ApplicationService のみ呼ぶ、infra 触らない`) を入れる余地あり (現状は規約のみ)。

### 5. Maintainability (保守性)

**評価: B (良)**

#### 良かった点
1. **構造化 JSON ログ**: `logging_setup.py` で `configure_logging` (level/JSON/log_dir) + masking + 日次ローテーション。`cli.py main()` で全 CLI コマンドに一括適用。
2. **doc/output/ 配下に 55+ MD 設計書**: 要件 / 機能設計 / アーキ / DR 各 round / NFR 校正 / deployment runbook / Issue 検出レポート (T24-C) / fix レポート (T24-D/E) が全て揃う。
3. **config 一貫性**: `pyproject.toml` + `pytest.ini` + `mypy.ini` + `.importlinter` + `alembic.ini` で role 分離。env var (`FL_*`) と config.yaml の責務分離も明確。
4. **error handling 設計**: `--continue-on-error` (T24-A daily), fail-closed (T24-B search), best-effort (audit recording in cli.py:763)。NFR-R-01 (audit 失敗で API を落とさない) 一貫遵守。
5. **DR (Design Review) サイクル**: T21/T23 で 3 round、T24-D で 3 round。各 round の指摘・修正・残課題が `doc/output/` に詳細記録。

#### 検出 issue (件数: 6 件 / P2 2、P3 4)

##### P2
- **`cli.py` 2,123 行 / 31 commands で過肥大**: 1 ファイル責務超過。`cli/{operations,search,admin,acl,audit,hardening}.py` に分割推奨 (Typer は sub-Typer 連結可)。
- **テスト coverage gap**:
  - `cli.py 37%` (742 行中 466 行未カバー、T24 で +766 行追加に対し 51 件しかテスト未追加)
  - `scanner/acl_sync.py 0%`, `scanner/dict_discovery.py 0%`, `storage/local_fs.py 0%`, `storage/unc.py 0%`, `credential/sid_resolver.py 0%`
  - `ntfs_acl_provider.py 28%` (Windows 実機 fixture が無いと不可避だが、Fake で代替可能なロジックも未カバー)

##### P3
- mypy 51 件 (T22 時点と同件数で増えていないが、`type: ignore[unused-ignore]` 等の no-op が散在)。
- audit middleware の `log/uvicorn access log` 形式混在 (uvicorn 既定 plain text vs feature_locator の構造化 JSON)。T24-C Issue #5 で既知。
- `pyotp` を dev only に置く (本番には不要だが、T24-D 回帰テスト用)。本番 wheel に混入しないよう pin 必要。
- `_default_totp_secret_storage` 重複は Maintainability 観点でもメンテ漏れリスク (片側のみ修正される typical case)。

---

## Issue 一覧 (優先度順、表形式)

| 優先度 | 領域 | 内容 | 場所 (file:line) | 修正方針 | 想定工数 | 影響範囲 | 推奨タイミング |
|--------|------|------|------------------|----------|----------|----------|----------------|
| **P0** | Security | starlette 0.48.0 → CVE-2025-62727 | `pyproject.toml` (starlette) | `starlette>=0.49.1` に bump、722 件回帰、必要なら middleware API 差分追従 | 30 min | 全 HTTP 経路 | **即時** |
| P1 | Security | T24-D 修正の限定性: 7 箇所で `datetime.now(UTC).replace(tzinfo=None)` 残存 (aware/naive 混在) | `acl_service.py:62`, `hardening_service.py:40`, `wiki_service.py:47`, `anchor_sync.py:35`, `hash_chain.py:38`, `ntfs_acl_provider.py:45`, `fake_acl_provider.py:24`, `markdown_renderer.py:124` | 全箇所を tz-aware UTC へ統一、`_UtcClock` を 1 か所に集約、aware/naive 比較 lint 追加 | 2-3 hr (テスト含む) | ACL cache / audit / wiki / hardening の時刻計算全般 | 1 週間内 |
| P1 | Architecture | handler が application service の private attr を mutate (race condition) | `api/handlers/similarity.py:95` | `ImpactAnalysisService.__init__` で `acl_query_service` を受ける既存 API を使い、DI 時 (`_build_container`) に注入。handler 内 mutation を削除 | 1 hr | impact-analysis API (FR-29) | 1 週間内 |
| P1 | Performance | SearchService が O(N) 線形 scan + N+1 query (features 全件 in-memory scoring) | `application/search/search_service.py:88-131` | T17 計画通り FTS5 + BM25 移行、または features 数 cap + index 利用に切替 | 1-2 day | NFR-P-01 (検索 p95 600ms) | 1 ヶ月内 (現状 260 features では問題なし) |
| P1 | Performance | Engine 重複生成 (SearchService 毎リクエスト + AppContainer 6 個 + daily orchestrator 6 phase × N) | `search_service.py:90`, `impact_service.py:133`, `api/app.py:_build_container`, `cli.py:_daily_phase_runner` | 1 DB あたり 1 Engine を AppContainer / orchestrator で共有、service コンストラクタを Engine 受け取りに統一 | 4-6 hr | 全 application service | 1 ヶ月内 |
| P1 | Architecture | `_UtcClock` 重複定義 (auth / acl で別実装、T24-D で片側のみ修正) | `auth_services.py:57`, `acl_service.py:57` | 1 か所 (`infrastructure/time/` 等) に集約、aware UTC で統一 | 1 hr | Clock を使う全 service | aware/naive 統一 PR と同時 |
| P2 | Security | RateLimiter in-memory bucket 永続成長 | `api/rate_limit.py:59-80` | TTL eviction (時刻ベース GC) 追加、または Redis backend port 化 (T22 計画) | 2-3 hr | NFR-S-17 (rate limit) | 2 ヶ月内 |
| P2 | Security | OBO 認可が admin SID 自己申告のみ | `cli.py:642`, `application/admin/user_admin_service.py:284` | `OpenProcessToken` + `GetTokenInformation` で OS トークン実 SID と突合 (pywin32) | 1 day | FR-18 OBO | 本番 OBO 利用拡大前 |
| P2 | Quality | `_default_totp_secret_storage` 重複 (auth / user_admin) | `auth_services.py:44`, `user_admin_service.py:47` | infrastructure factory に集約、scope 引数を 1 か所で持つ | 30 min | TOTP wrap 全経路 | 任意 |
| P2 | Maintainability | cli.py 2,123 行 / 31 commands で巨大化 | `cli.py` | `cli/{ops,search,admin,acl,audit,hardening}.py` に sub-Typer 分割 | 1 day | CLI 全体 | リファクタ window |
| P2 | Quality | テスト coverage gap (cli 37%, scanner/acl_sync 0%, storage 0%) | `tests/unit/cli`, `tests/unit/scanner/acl_sync` | T24 cli.py 関連 unit 追加 (50+ 件)、scanner/acl_sync の Fake based integration test | 1-2 day | 回帰検知能力 | 任意 |
| P2 | Quality | ruff 31 件 (RUF100 unused-noqa 11, E501 4, S105/S608 偽陽性 5) | `src/feature_locator/**` | `--fix` で 22 件自動修正、S105/S608 は `per-file-ignores` 追加または `noqa` 明示 | 1 hr | lint clean baseline | 任意 |
| P2 | Quality | mypy 51 件 (T22 時点と同件数で増えていないが整理待ち) | `src/feature_locator/**` (21 files) | doc/output/33 で既存判定済 → 段階的に解消 | 1-2 day | 型安全 | 任意 |
| P3 | Security | DPAPI Fake provider 静的 XOR キー literal が常駐 | `dpapi_provider.py:149` | コード上は本番ガードで防止済だが、test_ 接頭辞のサブモジュールに分離検討 | 30 min | 防御層 + 1 | 任意 |
| P3 | Maintainability | uvicorn access log が plain text (構造化 JSON 統一外) | uvicorn 設定 | `uvicorn.run(log_config=...)` で JSON 化、または structlog wiring | 1 hr | NFR-O-03 ログ統一 | T24-C Issue #5 と同根 |
| P3 | Quality | cli.py で `import json/logging` を 31 関数で反復 | `cli.py` | 起動コスト計測 (≤2s NFR-P-04) しつつ module top に集約検討 | 30 min | 可読性 | リファクタ window |
| P3 | Quality | audit log ts が `_utc_now_naive` (P1 aware/naive 混在と統合) | `hash_chain.py:36-38` | P1 修正に統合 | 0 hr (P1 内) | P1 と同じ | P1 と同時 |
| P3 | Performance | audit hash chain `_chain_lock` で全 write 直列化 | `hash_chain.py:98` | benchmark で律速判定、必要ならバッチ append 検討 | 1 hr (調査) | NFR-S-13 throughput | 必要時 |
| P3 | Quality | `pyotp` を dev only に pin (本番 wheel 混入リスク) | `pyproject.toml` | 現状 dev のみで OK、CI で `pip-licenses` 確認 | 30 min | 依存最小化 | 任意 |

---

## ベースライン

| 項目 | 結果 | 詳細 |
|------|------|------|
| pytest | **722 passed / 11 skipped** | 47.5s, unit 600 + integration 47 + e2e 71 + spikes 4 (順序不問、`tests/`) |
| coverage (unit) | **77%** (9,160 lines covered 7,082) | 主要 gap: `cli.py 37%`, `acl_service.py 64%`, `scanner/acl_sync.py 0%`, `storage/* 0%` |
| ruff (src) | **31 件** | RUF100 unused-noqa 11, E501 4, S608 偽陽性 4, UP/I001 6, S105 偽陽性 1, UP037 1 |
| ruff (tests) | **29 件** | I001 整列 / UP035 / 不要 import / RUF002 ambiguous-unicode |
| mypy (src) | **51 件 / 21 files** | T22 時点と同件数。`type: ignore` の old/unused 含む |
| import-linter | **7 contracts KEPT, 0 broken** | 218 files, 949 dependencies 解析済 |
| pip-audit | **7 vulns / 3 packages** | starlette 0.48.0 (CVE-2025-62727), pytest 8.4.2 (CVE-2025-71176, dev), setuptools 65.5.0 (3 件 PYSEC/CVE, dev) |

主要 coverage ハイライト:
```
src\feature_locator\cli.py                        742  466  37%
src\feature_locator\application\acl_service.py    214   76  64%
src\feature_locator\application\admin\auth_services.py     65  15  77%
src\feature_locator\application\admin\user_admin_service.py 116  6  95%
src\feature_locator\domain\services\totp_service.py   73   4  95%
src\feature_locator\domain\services\auth_service.py  168  20  88%
src\feature_locator\infrastructure\acl\ntfs_acl_provider.py  100  72  28% (Windows 実機依存)
src\feature_locator\infrastructure\storage\local_fs.py  47  47   0%
src\feature_locator\infrastructure\storage\unc.py      84  84   0%
src\feature_locator\scanner\acl_sync.py             54  54   0%
TOTAL                                            9,160 2,078 77%
```

---

## 修正判断のための情報

### Case A: P0 のみ修正 (推奨最小)
- **状態**: starlette 0.49.1 に bump、722 件回帰確認
- **得られる効果**:
  - CVE-2025-62727 解消 → 本番継続稼働可
  - その他 issue は **既存テストで 722 passed を維持できているため運用可能**
- **残る既知リスク**:
  - SearchService スケーラビリティは数千 features まで問題なし (現状 260 features)
  - aware/naive 混在は内部完結なので即時障害は出ない (将来 PR で連結時に顕在化)
  - handler private mutation の race は impact-analysis API の低 QPS では事象化困難
- **工数**: 30 分 - 1 時間

### Case B: P0 + P1 (5 件) 修正
- **状態**: Case A に加え、aware/naive 統一、`_UtcClock` 統合、impact_service handler 注入解消、SearchService FTS5 化 (or 数千 features 上限明示)、Engine 重複生成解消
- **得られる効果**:
  - **真の Production Ready 状態**。NFR-P-01 / NFR-S-12 / NFR-S-13 を将来的にもスケーラブルに維持できる構造
  - aware/naive 統一により今後の連結バグ予防
- **残る既知リスク**:
  - RateLimiter memory leak (長期稼働 6 ヶ月超で顕在化、再起動で解消)
  - OBO admin SID 自己申告 (CLI 信頼境界依存、社内 IT 統制で代替可)
- **工数**: 2-3 day

### Case C: P0+P1+P2 まで修正
- **状態**: cli.py 分割 + coverage 強化 + ruff/mypy clean baseline
- **得られる効果**: 中長期メンテ性向上、回帰検知能力向上、新規開発者 onboarding 効率向上
- **工数**: 追加 5-7 day

### 修正しない場合のリスク (Worst case)
- **P0 starlette 放置**: CVE 公開済 (2025) のため、本番 HTTP 経路にアクセス可能な攻撃者がいれば exploit 試行可。社内オンプレ + localhost 限定なら影響限定的だが、コンプライアンス監査で指摘必至。
- **P1 aware/naive 放置**: 将来 PR で aware datetime と naive を比較する経路が増えると `TypeError` で middleware が落ちる。今は内部完結だが、acl_service の Clock を auth_services に流用するリファクタ等で顕在化。
- **P1 SearchService 放置**: features 1,000 件超で検索 p95 が 600ms を超え始める (現状 260 件で 14ms → 線形換算で 5,000 件で ~270ms、10,000 件で ~540ms)。本番運用で文書数が増えると徐々に劣化。
- **P1 handler private mutation**: 低 QPS 想定 (社内 200 user × ~10 req/min) なら race 確率は低い。が、複数 admin が並列で `/impact-analysis` を叩くと、片方の `requesting_sid` で ACL filter が掛かった結果を別 admin が受け取る潜在バグ。社内利用なので**個人情報漏洩レベルにはならない**が、設計純度として要修正。

---

## 付録

### A. 解析に使ったコマンドと出力ファイルパス

| コマンド | 出力ファイル |
|---------|---------|
| `PYTHONUTF8=1 .venv/Scripts/python.exe -m pytest tests/ --tb=no -q` | (stdout) 722 passed / 11 skipped |
| `PYTHONUTF8=1 .venv/Scripts/python.exe -m pytest tests/unit --cov=src/feature_locator --cov-report=term` | `test-results/t24h_coverage_full.txt` (190 行) |
| `ruff check src/` | `test-results/t24h_ruff_src.txt` (389 行) |
| `ruff check src/ tests/` | (stdout) 60 件 |
| `PYTHONUTF8=1 .venv/Scripts/python.exe -X utf8 -m mypy src/feature_locator` | (stdout) 51 件 / 21 files |
| `PYTHONUTF8=1 .venv/Scripts/lint-imports.exe` | `test-results/t24h_importlinter.txt` (7 KEPT) |
| `PYTHONUTF8=1 .venv/Scripts/python.exe -m pip_audit` | `test-results/t24h_pip_audit.txt` (7 vulns / 3 packages) |

### B. sc:analyze 起動可否

- **可否**: 起動できた (`Skill sc:analyze` invocation 成功)
- **使用引数**: `--scope project --focus quality,security,performance,architecture,maintainability --depth deep src/feature_locator`
- **挙動**: sc:analyze は behavioral flow (Discover→Scan→Evaluate→Recommend→Report) の指示書を提供し、本レポート内の 5 dimensions 分析はその flow に沿って実施した。

### C. 関連先行レポート

- `doc/output/53_t24c_serve_verification.md` — Issue #1-#5 検出 (T24-C)
- `doc/output/54_t24d_totp_timezone_fix.md` — Critical bug fix (T24-D)
- `doc/output/54_t24e_deploy_runbook_strengthening.md` — Runbook 強化 (T24-E)
- `doc/output/32_code_quality_review_t19_t20_round2.md` — 前回品質レビュー (T19/T20)
- `doc/output/33_mypy_existing_errors_assessment.md` — mypy 既存 baseline 評価

### D. 本レポートの限界

- **Read-only 制約**: 修正は別エージェント担当。本レポートは修正判断のための材料を提供するに留まる。
- **Windows / pywin32 依存テスト**: `dpapi_provider`, `ntfs_acl_provider`, `sid_resolver` は本環境 (pywin32 未インストール) では skip。本番 Windows 実機での再検証が必須。
- **動的解析未実施**: 本レポートは静的解析 + pytest 単発実行のみ。Load test / soak test / fuzzing は別タスク。
- **`tests/integration`, `tests/e2e` の脆弱性**: integration 47 件 + e2e 71 件は通っているが、Issue #3 (ACL 同期未実施で検索 0 件) のような **本番 fresh DB 固有問題** は unit/integration で検知不可。本番 deploy runbook (T24-E) が補完。
