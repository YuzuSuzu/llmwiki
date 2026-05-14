# T10〜T16 コード品質レビュー (Phase 4-9)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-003 |
| 対象 | T10/T11/T12/T13/T15/T16 で追加されたコード約 15,700 行 (src 約 13,000 行 + テスト + Jinja2 テンプレ) |
| 実施日 | 2026-05-15 |
| 前提 | 15_code_quality_review.md (T01-T06)、16_t08_quality_review.md (T08)、17_t08_improvements_applied.md (T08 修正反映) を参照済。本レビューは差分箇所 (T10/T11/T12/T13/T15/T16) のみを対象とする。 |
| 規約出典 | `claude/rules/python.md`、`claude/rules/logging.md`、`claude/rules/testing.md`、`.importlinter`、`01_requirements.md` v1.0 (NFR-S-*, NFR-Q-*, NFR-P-*, NFR-R-*)、`04_architecture.md` (ADR-005/013/014/017) |

---

## 0. エグゼクティブサマリ

### タスク別総合スコア (100 点満点、A〜E の単純平均)

| タスク | 範囲 | 総合 | A: PEP 8 | B: 設計 | C: 例外 | D: セキュリティ | E: テスト容易性 | Critical | Major | Minor |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| T10 類似 + 影響範囲 | similarity / impact | **84** | 88 | 80 | 80 | 86 | 86 | 0 | 4 | 6 |
| T11 Wiki 生成 | wiki / atomic_swap | **88** | 92 | 88 | 88 | 86 | 88 | 0 | 2 | 5 |
| T12 Query API | api/ + search | **81** | 86 | 78 | 78 | 80 | 82 | 1 | 6 | 9 |
| T13 Web UI | handlers/web + templates | **78** | 82 | 76 | 74 | 76 | 80 | 1 | 5 | 8 |
| T15 ACL 3 層 | acl / cache | **86** | 88 | 86 | 82 | 90 | 86 | 0 | 3 | 5 |
| T16 Hardening | audit / credential / logging_setup | **85** | 90 | 86 | 78 | 88 | 84 | 0 | 4 | 6 |
| **合計** | 約 15,700 行 | **83.6** | — | — | — | — | — | **2** | **24** | **39** |

### 観点別スコア表 (タスク別、A〜E)

| 観点 | T10 | T11 | T12 | T13 | T15 | T16 | 観点平均 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A. PEP 8 / Pythonic | 88 | 92 | 86 | 82 | 88 | 90 | 87.7 |
| B. 単一責任 / 設計 | 80 | 88 | 78 | 76 | 86 | 86 | 82.3 |
| C. 例外処理 | 80 | 88 | 78 | 74 | 82 | 78 | 80.0 |
| D. セキュリティ | 86 | 86 | 80 | 76 | 90 | 88 | 84.3 |
| E. テスト容易性 | 86 | 88 | 82 | 80 | 86 | 84 | 84.3 |

### 主な所感
- T16 で `MaskingFilter` / `configure_logging` が本実装されたため、15_code_quality_review.md Critical-1 (logging_setup スタブ) は解消済。本レビュー対象差分のみで残る Critical は 2 件、いずれも T12/T13 のセキュリティ系。
- T11 atomic_swap は同一 FS / tmp suffix / OSError ハンドリングが綺麗で race condition のリスクは小さい。半生成検出は ``page.content.strip()`` ガードで対応済。
- T12/T13 は HTTPS / Cookie secure フラグ / CDN 依存 / impact_service の `getattr` 多用などで Major〜Critical が集中している。
- T15 は 3 層キャッシュ orchestrator の thundering herd 抑制 (`asyncio.Lock` + dedupe Future) が良実装。Fail Closed の意図も明文化。
- T16 hash chain / DPAPI / anchor sync の構造はクリーンだが、`HttpAnchor` が NotImplementedError なまま本番想定とされている点は要注意。

---

## 1. 観点別スコア (A〜E、タスク別)

### A. PEP 8 / Pythonic
- **T10 (88)**: `from __future__ import annotations`、`Final`、`dataclass(frozen=True)` 適用。`# type: ignore[no-untyped-def]` が 4 件あり、これは gw 型情報を保持できないので Major-T10-2 で改善案を出す。
- **T11 (92)**: docstring Google スタイル統一。f-string、`Path` 使用、行長 100 字遵守。最高水準。
- **T12 (86)**: middleware / handler / schema の責務分離良好。ただし `from typing import Any` を handler で多用しており、`Depends` の戻り型を `Any` で受けるパターンが Minor。
- **T13 (82)**: `Any` 型での `Depends` 受け取りが顕著 (web.py 全箇所)。pydantic モデルへ揃えるべき。
- **T15 (88)**: Protocol/Port 設計と命名は徹底。`pyroaring` import に `# type: ignore` あるが許容範囲。
- **T16 (90)**: hash chain / DPAPI / anchor sync いずれも docstring + 型ヒント完備。`datetime.utcnow()` が deprecated 系の警告候補。

### B. 単一責任 / 設計
- **T10 (80)**: `SimilarityService.run_once` が 3 phase を抱える (file_groups / cooccurrence / similarity)。レポート/ロギング辺りで責務集中。
- **T11 (88)**: WikiService.run_once の `_safe_write` 抽象化が綺麗。MarkdownWikiRenderer の `_build_feature_body` は 80 行超でやや長いが、セクション単位で読める。
- **T12 (78)**: `api/app.py` の `_build_container` は db_path から service 全 6 種を作るので結合点が多い。`_install_exception_handlers` も含めると create_app 1 箇所に集中しすぎ (改善余地)。
- **T13 (76)**: `admin_audit_page` が "audit-log なのに users.html を使う" workaround (web.py:434-446) を残しており設計違反候補。
- **T15 (86)**: `AclCacheOrchestrator` / `L1BitmapCache` / `L2AclCache` / `AclSyncService` / `AclQueryService` の責務分離が明快。
- **T16 (86)**: `HashChainAuditWriter` / `AnchorSyncService` / `AuditService` / `DriftDetectionJob` / `SidReuseDetectionJob` / `WfpPreflightCheck` の責務切り出しが良い。

### C. 例外処理 / エラーハンドリング
- **T10 (80)**: `except Exception` が 4 箇所、いずれも NFR-R-01 部分失敗の許容で意図的だが `# noqa: BLE001` 付与 + chain (`from`) が部分的に抜けている。
- **T11 (88)**: `_safe_write` で `LookupError` と `Exception` を分離。例外メッセージを report に保存。`atomic_write` の OSError 用 tmp cleanup も丁寧。
- **T12 (78)**: middleware の `except Exception:` (audit_middleware:71) が裸でかつ「audit 失敗で API を落とさない」狙い。`logger.exception("audit middleware write failed (non-fatal)")` で再投擲しない設計は妥当だが、`Exception` 範囲が広い。
- **T13 (74)**: `web.py` の `except (RuntimeError, ValueError)` は具体的だが、`impact_service.analyze` の戻り型不一致 (`getattr` でメンバアクセス) は無音失敗を招く。
- **T15 (82)**: `AclResolutionError` を raise → 上位で fail closed の流れが明確。`NtfsAclProvider._unpack_ace` 周りで `except Exception as exc:` (`ntfs_acl_provider.py:106,147,177,193`) が 4 箇所、いずれも `PermissionError` / `logger.debug` 等にスタイル統一余地。
- **T16 (78)**: anchor_sync, hardening_service, dpapi_provider で `except Exception` が複数。`HttpAnchor.submit` は `NotImplementedError`、生 ``str(exc)`` のログ出力で済ませている箇所がある。

### D. セキュリティ / 機密性
- **T10 (86)**: ACL filter を「類似計算前」に適用する設計が NFR-S-10 と整合。`SimilarityReport.errors` には型名のみ保存し平文は出さない。`similarity_service.py:198,209,220` で `f"{type(exc).__name__}"` のみ保存しているため exception message を漏らさない。
- **T11 (86)**: NFR-S-09 (atomic_write / 配信前サニタイズ) の遵守は徹底。``_safe_segment`` で Windows/Linux 禁則文字除去。``log.md`` に機能名が入る可能性があり、これは NFR-S-20 と微妙 (Minor)。
- **T12 (80)**: Cookie `secure=False` ハードコード (handlers/auth.py:89, handlers/web.py:181)、`# 本番 HTTPS 化は T22` コメントあり。`tailwind CDN` 経由 (NFR-S-02 egress block と整合確認要)。
- **T13 (76)**: 同上 + base.html.j2 から `cdn.tailwindcss.com` / `fonts.googleapis.com` / `unpkg.com/htmx.org` への外部依存。WFP rule で塞ぐ前提なら開発時のみ動く。
- **T15 (90)**: Fail Closed (`AclResolutionError`) / SID 再利用検知 / L1 thundering herd 抑制 / pyroaring BitMap で大規模 SID 対応など、設計水準が高い。
- **T16 (88)**: hash chain で canonical_payload (sort_keys=True) を用い決定論的に hash 化。DPAPI で TOTP secret wrap、`MaskingFilter` で path / 機能名を sha256[:8] にマスクする実装が完備。`audit` logger は伝播 OFF + masking 除外。

### E. テスト容易性 / 保守性
- **T10 (86)**: BkTreeIndex / NamingScorer 単独テスト可能。`EditDistanceIndex` Port 経由で DI 可。
- **T11 (88)**: `atomic_write(write_func, replace_func)` で FileSystem Port を介さずに注入可能 (ADR-017 抜け道だが意図的)。
- **T12 (82)**: `RateLimiter(clock=...)` で時計注入。`encode_cursor` 用 secret は env / module list で差替可。
- **T13 (80)**: `setup_web` が 1 関数で完結、`get_templates(request)` が Depends 互換。`_admin_user_to_view` / `_mask_sid` は単体テスト容易。
- **T15 (86)**: `Clock` / `AclProvider` / `SidReuseDetector` 全部 Protocol で抽象化。FakeAclProvider / FakeSidReuseDetector 完備。
- **T16 (84)**: `HashChainAuditWriter(gateway)` で gateway を fake 差替可。`AnchorSyncService(retry_max, backoff_sec)` で再試行設定を test 化。`DpapiCredentialProvider(allow_missing_pywin32=True)` で CI 環境対応。

---

## 2. Critical 指摘

### Critical-1: ログイン Cookie に `secure=False` をハードコード (HTTPS で送信されない)
**タスク**: T12 / T13
**ファイル**: `src/feature_locator/api/handlers/auth.py:89`、`src/feature_locator/api/handlers/web.py:181`
**問題**: セッショントークン入り Cookie (`fl_session = <session_id>.<token>`) を発行する際に `secure=False` がハードコードされている。本番 HTTPS 環境でも HTTP リクエストに Cookie が乗ってしまい、中間者攻撃で session_id + plaintext token + CSRF token (Cookie 経由でないが同レスポンスに含む) が漏洩する。コメントは「本番 HTTPS 化は T22」だが、`secure=True` の切替を環境変数化しないまま本番ステップへ進むと NFR-S-04 (CSRF) / NFR-S-14 (機密) の前提が崩れる。
**規約**: `NFR-S-04` (CSRF 防止)、`NFR-S-14` (機密値漏洩防止)、`claude/rules/security.md` (最小権限・暗号化)
**修正案**:
```python
# api/constants.py
COOKIE_SECURE: Final[bool] = os.environ.get("FL_COOKIE_SECURE", "1") != "0"
COOKIE_SAMESITE: Final[str] = "strict"

# handlers/auth.py / handlers/web.py
response.set_cookie(
    key=SESSION_COOKIE_NAME,
    value=cookie_value,
    max_age=_COOKIE_MAX_AGE_SEC,
    httponly=True,
    secure=COOKIE_SECURE,      # env で本番は必ず True
    samesite=COOKIE_SAMESITE,
    path="/",
)
```
**影響**: 本番 HTTPS でも token が平文網路に漏れ、session hijack の可能性。最も優先度の高い指摘。

### Critical-2: Web UI が外部 CDN (Tailwind / Google Fonts / HTMX) を直接読み込む
**タスク**: T13
**ファイル**: `src/feature_locator/web/templates/base.html.j2:13-15, 135`
**問題**: `cdn.tailwindcss.com?plugins=...`、`fonts.googleapis.com/css2`、`unpkg.com/htmx.org@1.9.12` を `<script>` / `<link>` で直接ロードしている。NFR-S-02 (WFP で egress block) / ADR-008 と矛盾し、Web UI 提供が稼働しないか、egress を開けてしまえば LAN 外抜けが発生する。また、CDN 改竄 (supply chain) で XSS。tailwind の playground CDN は本番非推奨と公式に明記。
**規約**: `NFR-S-02` (egress block)、`ADR-008`、`claude/rules/security.md` (最小ネットワーク権限)
**修正案**:
```
# 1. Tailwind を build-time pre-compile (pnpm tailwindcss -i src.css -o app.css)
# 2. HTMX / Inter / JetBrains Mono を web/static/vendor/ にコミット
# 3. base.html.j2:
<link rel="stylesheet" href="{{ STATIC_URL_PREFIX }}/css/app.css">
<link rel="stylesheet" href="{{ STATIC_URL_PREFIX }}/vendor/inter.css">
<script src="{{ STATIC_URL_PREFIX }}/vendor/htmx.min.js" defer></script>
# 4. tests で egress assert (requests を mock し外部 URL が出ないこと)
```
**影響**: NFR-S-02 違反、CDN ダウン時の Web UI 全断、XSS の supply chain リスク。

---

## 3. Major 指摘

### Major-T10-1: `similarity_service._compute_cooccurrence` は O(N^2) で features 数増大に弱い
**タスク**: T10
**ファイル**: `src/feature_locator/application/similarity_service.py:415-447`
**問題**: 全 feature_ids を二重ループしている (N=10k で 50M ペア)。`feature_files[fa] & feature_files[fb]` の dict 走査も毎回 O(|files|)。NFR-P-04 (検索 200ms) は事前計算側のため直接影響ではないが、TS06 で N=数万へ拡張すると数十分〜時間級に劣化する。
**規約**: `NFR-P-04`、設計 §4.2
**修正案**: 共通 file/folder を逆引きする hashmap (file_id → set[feature_id]) を組み、各 file/folder ごとに同居 feature ペアを `itertools.combinations` で列挙する逆インデックス方式へ。
**影響**: 性能スケール劣化。PoC では問題ないが本番昇格時に再計算窓を逸脱。

### Major-T10-2: `gw` パラメータが `# type: ignore[no-untyped-def]` で型情報を捨てている
**タスク**: T10
**ファイル**: `src/feature_locator/application/similarity_service.py:232-285, 396, 457`、`impact_service.py:276`
**問題**: 「import-linter 循環回避」のため遅延 import + `gw` を型注釈なしで受けている。レビュアからは中で何が呼ばれているかが追えず、リファクタ時の安全性が下がる。
**修正案**: `domain.ports` 側に `SimilarityGatewayPort` Protocol を切り、application は Protocol で受ける。具象 `SqlAlchemySimilarityGateway` は `feature_locator.similarity.db_gateways` に残し、構築時のみ局所 import。
**影響**: mypy strict で穴。新規開発者の learning curve も悪化。

### Major-T10-3: `_make_run_id` で UUID prefix 12 文字、衝突確率不明
**タスク**: T10
**ファイル**: `src/feature_locator/application/similarity_service.py:95`、`wiki_service.py:48`
**問題**: `uuid.uuid4().hex[:12]` で 48bit = 2^48 ≈ 2.8e14。同日 1k 実行で誕生日衝突確率 ≈ 1.8e-9 とほぼ無視可能だが、ログ照合キーとして使う運用なら full UUID を勧める。
**修正案**: `f"sim-{datetime.utcnow():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"` で時系列ソート + 衝突回避。
**影響**: 監査ログ突合時の混乱。

### Major-T10-4: `ImpactAnalysisService._resolve_visible_sync` が `asyncio.run` を呼ぶ (re-entrant 不可)
**タスク**: T10
**ファイル**: `src/feature_locator/application/impact_service.py:303-308`
**問題**: 同期 `analyze` から `AclQueryService.get_visible_file_ids` (async) を呼ぶために `asyncio.run` を使っている。FastAPI ハンドラ (event loop 内) から `analyze` を直接呼ぶと `RuntimeError: cannot run nested loops`。実際 web handler はこのサービスを呼ぶ予定 (web.py:289)。
**修正案**: ImpactAnalysisService 自体を async API にし、`async def analyze` を提供。web handler 側で await。
**影響**: 本番 Web 経由 impact 表示で例外発生 (T13/T20 で発覚予定)。

### Major-T11-1: WikiService.run_once が `datetime.utcnow()` を多用、tz-aware への移行未完
**タスク**: T11
**ファイル**: `src/feature_locator/application/wiki_service.py:109, 383`、`markdown_renderer.py:123, 188-193`
**問題**: Python 3.12+ で `datetime.utcnow()` は DeprecationWarning。`datetime.now(UTC)` に移行する必要あり。
**修正案**: `datetime.now(UTC).replace(tzinfo=None)` を共通 helper にし、application 全体で統一。
**影響**: 警告ノイズ、将来削除候補 API への依存。

### Major-T11-2: WikiService の `_produce_feature` / `_produce_folder` がループ内 def + デフォルト引数キャプチャ (B023 抑制目的)
**タスク**: T11
**ファイル**: `src/feature_locator/application/wiki_service.py:167-179, 191-203, 219-227`
**問題**: ループ内クロージャの早期束縛のためデフォルト引数を使う実装。動作はするが Python 構文的にはアンチパターン候補。
**修正案**: 上位に `def _produce_feature_factory(fid): def _():` の pure factory を切る、または `functools.partial`。
**影響**: 可読性、B023 (Function uses loop variable) リファクタの典型例。

### Major-T12-1: `lookup_acl_cache` (acl_repo.py:312-314) に死コード `sql = ... bindparams()`
**タスク**: T12 / T15
**ファイル**: `src/feature_locator/db/raw/acl_repo.py:306-314`
**問題**: 最初に作った `sql` 変数とその `.bindparams()` 呼出 (空) は実行されず、後続の `sql_expanded` だけが使われる。デッドコードでメンテ負債。
**修正案**:
```python
def lookup_acl_cache(engine, sid, file_ids):
    ids = [int(fid) for fid in file_ids]
    if not ids:
        return {}
    placeholders = ",".join(f":id{i}" for i in range(len(ids)))
    sql_expanded = text(
        f"SELECT cache_id, sid, file_id, can_read, evaluated_at "
        f"FROM acl_cache WHERE sid = :sid AND file_id IN ({placeholders})"
    )
    params = {"sid": sid, **{f"id{i}": fid for i, fid in enumerate(ids)}}
    ...
```
**影響**: 単純なミス。レビュー漏れの典型例。

### Major-T12-2: cursor secret がプロセスローカルランダム鍵 (再起動で全 cursor 無効)
**タスク**: T12
**ファイル**: `src/feature_locator/api/cursor.py:44-66`
**問題**: `FL_CURSOR_SECRET` 未設定時に `secrets.token_bytes(32)` を `_SECRET_CACHE` に保存している。マルチプロセス展開 (uvicorn workers > 1) で worker ごとに鍵が異なり、別 worker に hit すると 422 で hash mismatch。
**修正案**: 起動時に `FL_CURSOR_SECRET` 必須化 (`if not raw: raise RuntimeError`)、または DPAPI 経由でホスト固定鍵を発行する仕組みへ昇格 (T16 DPAPI と接続)。
**影響**: 本番 multi-worker で UX 劣化 / 502 相当。

### Major-T12-3: AuditMiddleware が `except Exception` で audit 失敗を握り潰し
**タスク**: T12
**ファイル**: `src/feature_locator/api/middleware/audit_middleware.py:71`
**問題**: `except Exception:` で「監査記録失敗を握り潰し API を落とさない」設計。NFR-R-01 と整合する一方、NFR-S-13 (改ざん検知の前提となる全件記録) は破綻する。少なくとも警報メトリクス (counter) を残すべき。
**修正案**:
```python
except (sqlalchemy.exc.SQLAlchemyError, RuntimeError, ValueError):
    logger.exception("audit middleware write failed (non-fatal)")
    AUDIT_FAILURE_COUNTER.inc()  # Prometheus 等
```
**影響**: hash chain 抜け穴の温床。

### Major-T12-4: middleware 順序が "AuthMiddleware が最内" だが PUBLIC_PATHS 判定の前に session=None が確定する
**タスク**: T12
**ファイル**: `src/feature_locator/api/app.py:148-154`、`auth_middleware.py:74-78`
**問題**: middleware 順序は `add_middleware` 逆順なので外側 = Audit → Delay → RateLimit → ACL → OBO → Auth (最内)。`/health` 等 public path も AuthMiddleware に到達するが、内部で skip する。RateLimit はそれより外で動くので /health にもレート制限が掛かる (`_AUDIT_SKIP_PATHS = ("/health",)` だけが skip)。
**修正案**: 健康エンドポイントは RateLimit middleware 側でも skip するか、/health を APIRouter 単体で middleware 適用外にする。
**影響**: 高頻度ヘルスチェックがレート制限に当たる運用事故。

### Major-T12-5: `Form(... pattern=...)` が無く、TOTP コードがフォームレベルで弱検証
**タスク**: T12 / T13
**ファイル**: `src/feature_locator/api/handlers/web.py:132`
**問題**: `totp_code: str = Form(default="", max_length=16)` で正規表現未指定。`pattern="^[0-9]{6}$"` 必須。
**修正案**: pydantic ConstrainedStr を Form に。
**影響**: 入力検証手薄。

### Major-T12-6: rate_limit_middleware の `ip_key = client.host if client and client.host else "0.0.0.0"` は X-Forwarded-For 未対応
**タスク**: T12
**ファイル**: `src/feature_locator/api/middleware/rate_limit_middleware.py:50`
**問題**: リバプロ越し本番では `request.client.host` が常に proxy IP (127.0.0.1) を返す。3 軸の IP 軸が機能しない。
**修正案**: `X-Forwarded-For` を信頼するかどうかは設計判断 (`TRUSTED_PROXIES` env)。本番運用前に必須。
**影響**: 本番でレート制限の効果半減。

### Major-T13-1: `admin_audit_page` が誤って `users.html.j2` を返す (テンプレ未実装の workaround)
**タスク**: T13
**ファイル**: `src/feature_locator/api/handlers/web.py:411-446`
**問題**: 監査ログ閲覧画面なのに `pages/admin/users.html.j2` を返している (audit_entries だけ追加)。テンプレ未実装の workaround で、ユーザは "ユーザ管理" UI が出ているのに audit を期待している。FR-19 違反。
**修正案**: `pages/admin/audit_log.html.j2` を新設 (axe-core CI 込み)。少なくとも T18 完了前に対応必須。
**影響**: 監査機能不全、機能仕様の不一致。

### Major-T13-2: `impact_page` が `getattr(raw, "cooccurring", ...)` で属性互換キャストしている
**タスク**: T13
**ファイル**: `src/feature_locator/api/handlers/web.py:289-297`
**問題**: `ImpactReport.co_occurring` (アンダースコア無し綴り) と異なる `cooccurring` を `getattr` で取り、見つからなければ `[]`。サイレント不整合の温床。
**修正案**: ImpactReport を Pydantic モデルへ移行 or `dataclasses.asdict` 経由でテンプレに渡す。
**影響**: UI に常に空リストが表示される無音バグ。

### Major-T13-3: `_redirect_to_login` の next_path に `?next=` を query で渡すが URL エンコードしていない
**タスク**: T13
**ファイル**: `src/feature_locator/api/handlers/web.py:76-83`
**問題**: `target = f"{LOGIN_PATH}?next={next_path}"` のように unescaped で結合。`next_path` に `&` `#` `%` が入ると壊れる。
**修正案**: `urllib.parse.urlencode({"next": next_path})`。
**影響**: redirect URL 不正、稀に open redirect ベクタ。

### Major-T13-4: `web.py` の handler が広範囲に `Any` 型 (`Depends(get_*)`)
**タスク**: T13
**ファイル**: `src/feature_locator/api/handlers/web.py:134, 191, 216-217, ...`
**問題**: 全 dependency 取り出しが `Any`。型補完 / mypy strict / IDE jump が全く効かない。
**修正案**: `deps.py` の `TYPE_CHECKING` ブロック内型を実体 import に昇格、`get_search_service: () -> SearchService` のように具象返却。
**影響**: 型安全性低下、長期保守性。

### Major-T13-5: base.html.j2 に CSP / X-Frame-Options が無く `meta name="referrer"` のみ
**タスク**: T13
**ファイル**: `src/feature_locator/web/templates/base.html.j2`
**問題**: HTML response に CSP header / X-Frame-Options / X-Content-Type-Options が無い。a11y というよりセキュリティの問題。
**修正案**: `setup_web` 内で `Response` middleware から共通 header を付与 (`Content-Security-Policy: default-src 'self'; ...`)。
**影響**: clickjacking / MIME sniffing / inline script リスク (Tailwind play CDN と矛盾するが、その問題は Critical-2 で別扱い)。

### Major-T15-1: `SidReuseDetectionJob` が `self._sync._gw.enqueue_invalidation` で private attribute を貫通
**タスク**: T15 / T16
**ファイル**: `src/feature_locator/application/hardening_service.py:212`
**問題**: `# noqa: SLF001` を付けて `_gw` (private) に直接アクセス。AclSyncService に `public enqueue_invalidation_for_sid(sid, reason)` を追加すべき。
**修正案**: AclSyncService に薄い wrapper method を追加。
**影響**: Encapsulation 違反。リファクタ脆弱。

### Major-T15-2: L2 `lookup_acl_cache_all_for_sid` で全行 SELECT (TTL 切れ含む)
**タスク**: T15
**ファイル**: `src/feature_locator/infrastructure/cache/l2_acl_cache.py:97-110`、`db/raw/acl_repo.py:338-357`
**問題**: SID あたりの全 ACL を SELECT してからメモリで TTL filter。1 SID あたりの file 数が大規模 (100k+) になると単純で重い。
**修正案**: SQL の WHERE 句で `evaluated_at >= datetime('now', :delta)` を併用、TTL 切れは事前除外。
**影響**: 大規模時の L2 lookup レイテンシ。NFR-P-04 と微妙な距離。

### Major-T15-3: `L1BitmapCache._is_fresh` が削除なし運用 (`get_visible_file_ids` で TTL 切れを return None する一方、`_store` には残る)
**タスク**: T15
**ファイル**: `src/feature_locator/infrastructure/cache/l1_bitmap_cache.py:91-99`
**問題**: TTL 切れエントリが `_store` に残ったままで、`size()` が真実を反映しない。`max_sids` の LRU 評価が古いエントリを無駄に保持する可能性。
**修正案**: `get_visible_file_ids` で TTL 切れ検出時に `_store.pop(sid)` を呼ぶか、定期 purge ジョブ。
**影響**: メモリ使用増、LRU 不正確。

### Major-T16-1: `HashChainAuditWriter.append` がスレッド safe でない (writer 単一化前提だが lock 無し)
**タスク**: T16
**ファイル**: `src/feature_locator/infrastructure/audit/hash_chain.py:90-149`
**問題**: docstring に「単一プロセス直列書込みを想定。並列書込みは呼出側が lock」とあるが、AuditMiddleware は async で並列呼び出される。実装 lock が必要 (`threading.Lock` または `asyncio.Lock`)。
**修正案**: AuditService 側に `_chain_lock = threading.Lock()` を持たせる。
**影響**: 並列 request で `prev_hash` が同一 → row_hash 衝突 → integrity violation 偽陽性。

### Major-T16-2: `LocalFileAnchor.submit` が atomic write を「.json.tmp → replace」だが parent.mkdir 失敗時の cleanup なし
**タスク**: T16
**ファイル**: `src/feature_locator/infrastructure/audit/anchor_sync.py:81-93`
**問題**: write_text 後 replace するが、replace 失敗時に tmp ファイルが残る (cleanup なし)。T11 atomic_swap と一貫性なし。
**修正案**: `try: ... except OSError: tmp.unlink(missing_ok=True); raise`。
**影響**: state/audit/anchor/ にゴミ蓄積。

### Major-T16-3: DPAPI provider が `DataDescr="feature_locator"` を hardcode、entropy なし
**タスク**: T16
**ファイル**: `src/feature_locator/infrastructure/credential/dpapi_provider.py:96-99`
**問題**: `CryptProtectData(plain, "feature_locator", None, None, None, flags)` で OptionalEntropy が None。同マシン上の他プロセスでも `CryptUnprotectData` で復号可能。
**修正案**: machine-bound entropy をユーザ提供 (FL_DPAPI_ENTROPY env) or HKLM レジストリから読む。NFR-S-23 の根拠強化。
**影響**: 同マシン上の悪意ある別プロセスが TOTP secret を復号可能。

### Major-T16-4: `verify_chain` が `prev_hash is None` の起点行を「anchor accept」してしまう
**タスク**: T16
**ファイル**: `src/feature_locator/infrastructure/audit/hash_chain.py:198-203`
**問題**: `from_audit_id=N` 指定時、初回行の `prev_hash` をそのまま受け入れる (アンカー扱い)。N より前が改竄されていても検知できない。NFR-S-13 の意図 (途中再開対応) は理解できるが、anchor 値を呼出側から渡す API にすべき。
**修正案**: `verify_chain(gateway, from_audit_id=N, expected_prev_hash=...)` を必須引数化。
**影響**: from_audit_id 経由検証で改竄をすり抜ける可能性。

---

## 4. Minor 指摘

### Minor-T10-1: `EDIT_DISTANCE_THRESHOLD` が定数として 3 にハードコード
**ファイル**: `similarity_service.py:53`
**問題**: 設定経由で上書き不可。FD §4.2 で 3 だが、運用で 2 に絞りたいケースがある。
**修正案**: `Config.similarity.edit_distance_threshold` を追加。

### Minor-T10-2: `_recency_score(target, newest, oldest)` で newest <= oldest 判定が冗長
**ファイル**: `similarity_service.py:126-132`
**問題**: `total = (newest - oldest).total_seconds(); if total <= 0` のチェックが 2 回 (上の `if newest <= oldest`)。

### Minor-T10-3: `_safe_segment` が複数ファイルに散在 (markdown_renderer / 別ロジック)
**ファイル**: `markdown_renderer.py:53`、(類似ロジック web.py:466 `_mask_sid`)
**問題**: SafeName 系 helper の集約場所が無い。`feature_locator.utils.text` 等の共通モジュール推奨。

### Minor-T10-4: `_make_group_key` で folder_id + index で UNIQUE 担保しているが、再計算時の差分追跡が弱い
**ファイル**: `similarity_service.py:384-391`

### Minor-T10-5: bk_tree の `_TIE_BREAK_BY_ITEM: Final[bool] = True` が定数だが分岐コードを残しているのは死コード気味
**ファイル**: `bk_tree.py:27, 164-167`

### Minor-T10-6: `naming_score.py` で `NamingScorer.from_dict_path` の例外で `cls()` を返す → 部分故障時にユーザが気付かない
**ファイル**: `naming_score.py:131-141`

### Minor-T11-1: `_format_log_line` が `|` を `/` に置換 (パイプ文字を Markdown 表で壊さない目的) だが path に `|` は通常含まれない
**ファイル**: `wiki_service.py:382`

### Minor-T11-2: `MarkdownWikiRenderer._build_folder_body` で `## 含まれるファイル (active: {len(files)} 件)` 見出しのみで本文無し
**ファイル**: `markdown_renderer.py:420-422`

### Minor-T11-3: `MAX_INDEX_SIMILAR_ROWS = 200` で打ち切るが、それ以降を全体一覧として参照する手段なし
**ファイル**: `markdown_renderer.py:50, 458`

### Minor-T11-4: WikiRenderTarget.LOG を `render_index` で受けるのは概念ミスマッチ (log は index じゃない)
**ファイル**: `domain/models/wiki.py:22-32`、`wiki_service.py:151`

### Minor-T11-5: `WikiRenderReport.errors` が `list[dict[str, str]]` で型不安全 (TypedDict が望ましい)
**ファイル**: `domain/models/wiki.py:64-71`

### Minor-T12-1: `Unauthorized` / `AccessDenied` の `code` 文字列が API doc に出ない (OpenAPI examples 未設定)
**ファイル**: `api/schemas/errors.py`

### Minor-T12-2: `RateLimiter._take` の `peek then consume` ロジックが正確性を犠牲に簡潔さ優先 (高頻度時に redo 競合)
**ファイル**: `api/rate_limit.py:103-117`

### Minor-T12-3: `cursor.encode_cursor` の `issued_at` を float epoch にしている。ISO8601 推奨
**ファイル**: `api/cursor.py:81-83`

### Minor-T12-4: `OboMiddleware` が `request.state.obo = True` をセットするのみで、AuditMiddleware が記録時に `obo` フラグを metadata に入れていない
**ファイル**: `obo_middleware.py:60`、`audit_middleware.py:67-69`

### Minor-T12-5: `_install_exception_handlers` 内 `ApiError` 以外の `Exception` 用 fallback handler が未実装
**ファイル**: `api/app.py:95-114`

### Minor-T12-6: `search_handlers.search_feature` の `total_matching` が `gw.list_feature_names` を再度引き直す (重複クエリ)
**ファイル**: `search_service.py:133-155`

### Minor-T12-7: `SearchService.search` が `_score(name, query) > 0` filter ON のみで FTS5 BM25 未連携 (T17 task としてマーキング済)
**ファイル**: `search_service.py:41-59`

### Minor-T12-8: `FolderProfileResponse(folder_id=-1, label="(pending T11/T13)")` を 200 OK で返す→クライアントが pending を判別できない
**ファイル**: `handlers/search.py:91-111`

### Minor-T12-9: `EvidenceResponse` も pending T17 ダミー。Feature flag で 501 NotImplemented を返すのが正解
**ファイル**: `handlers/search.py:114-137`

### Minor-T13-1: ログイン画面のエラー時に 401 status を返すが、SR 通知 `aria-live` 設定が弱い
**ファイル**: `templates/pages/login.html.j2:23-27, 60`

### Minor-T13-2: TopAppBar / SideNav に skip link 以外の landmark `<nav aria-label="...">` 説明が無い (templates 内で別確認要)
**ファイル**: `templates/partials/header.html.j2`、`sidenav.html.j2`

### Minor-T13-3: app.js で `closer.classList.add('hidden')` するが、`hidden` 属性と class の二重管理
**ファイル**: `static/js/app.js:61-75`

### Minor-T13-4: `users.html.j2` のページング `pager(None, None, ...)` で常に "1 to N of N" 固定表記
**ファイル**: `templates/pages/admin/users.html.j2:121-122`

### Minor-T13-5: step_up_mfa_modal が常に DOM に存在 (`hidden` 属性なし)、JS 初期化で hide する設計
**ファイル**: `templates/partials/step_up_mfa_modal.html.j2`

### Minor-T13-6: search.html.j2 の `sort-select` が form 外にあり、サーバへ送信されない
**ファイル**: `templates/pages/search.html.j2:55-62`

### Minor-T13-7: error templates (403/404/500) の `<h1>` が「Forbidden」等の英語見出し (lang=ja と矛盾)
**ファイル**: `templates/pages/errors/*.html.j2`

### Minor-T13-8: `_redirect_to_login` の next_path が None のまま `?next=/search?q=...` のように 2 重 `?` を生成しうる
**ファイル**: `web.py:226`

### Minor-T15-1: `L1BitmapCache.dedupe_count` / `hit_count` / `miss_count` がメトリクスとして外部出力されない
**ファイル**: `l1_bitmap_cache.py:77-80`

### Minor-T15-2: `AclResolutionError(RuntimeError)` だが `ValueError` を継承するシナリオも想定 (Fail Closed のフラグだけが目的なら独自 base 推奨)
**ファイル**: `acl_cache_orchestrator.py:33`

### Minor-T15-3: `NtfsAclProvider.get_effective_rights` で DACL=None を「フルアクセス許可」と解釈。SQL spike_01 と一致しているが、ADR 文書化推奨
**ファイル**: `ntfs_acl_provider.py:113-116`

### Minor-T15-4: `L2AclCache.lookup_many` が結果 dict から TTL 切れを `result[fid] = rec.can_read` で落としているが、TTL 切れの存在を呼出側に伝えていない
**ファイル**: `l2_acl_cache.py:86-95`

### Minor-T15-5: `AclSyncService.pull_verify` が `source='drift_job'` で記録するが、`bulk_insert_file_acls` が `source="ntfs"` 既定値を上書き設定するのみ
**ファイル**: `acl_service.py:200-253`

### Minor-T16-1: `MaskingFilter._FEATURE_SUFFIXES` がハードコード ("機能", "画面", ...)。external dict (config) との一致を検証する仕組みなし
**ファイル**: `logging_setup.py:65-78`

### Minor-T16-2: `compute_row_hash` の payload に `metadata` を入れるが、metadata は dict なので順序非決定 → `sort_keys=True` で安定化済 (OK)。コメントを追加推奨
**ファイル**: `hash_chain.py:48-71`

### Minor-T16-3: `WfpPreflightCheck.run` が `subprocess.run(["netsh", ...])` を `shell=False` で呼ぶが、`rule_name` を コマンドに含める前に validation 無し (typed Final 定数のみ)
**ファイル**: `hardening_service.py:280-298`
※ 現状 `rule_name` がコンストラクタ引数で外部から指定可。validation 推奨。

### Minor-T16-4: `AnchorSyncService.sync_once` の time.sleep がブロッキング。スケジューラから async で呼ばれた場合に event loop ブロック
**ファイル**: `anchor_sync.py:176`

### Minor-T16-5: `DpapiCredentialProvider` の `protect` で entropy が hardcode (`"feature_locator"` 文字列でなく None) → 上記 Major-T16-3 と関連
**ファイル**: `dpapi_provider.py:96-98`

### Minor-T16-6: `TotpSecretStorage.retrieve` の except 範囲が `Exception` で広い
**ファイル**: `totp_secret_storage.py:76-79`

---

## 5. 良い実装の称賛 (タスク別)

### T10
- `BkTreeIndex` の 2 行 DP Levenshtein 実装 (`bk_tree.py:53-70`) はメモリ最適化が明確で、純 Python 依存ゼロを徹底。
- `SimilarityService.run_once` の 3 phase が独立 try/except + report.errors で NFR-R-01 を素直に表現。
- `ImpactReport.categorized` のカテゴリ不在補完 (`impact_service.py:201-202`) で UI 表示が安定。

### T11
- `atomic_write(write_func, replace_func)` の DI 設計 (`atomic_swap.py:46-85`) はテスト容易性が高い。
- `_safe_write` で `LookupError` と `Exception` を分離、empty content ガード (`wiki_service.py:313-326`) も NFR-Q-01 を意識。
- `_format_front_matter` (markdown_renderer.py:84-98) で軽量 YAML 風出力。Jinja2 不要時の代替として綺麗。

### T12
- `encode_cursor` / `decode_cursor` の HMAC-SHA256 + base64url 設計。TTL 込み (`cursor.py:119-163`)。
- middleware の責務分離 6 段の役割が docstring 冒頭で図式化済 (`api/app.py:1-15`)。
- `RateLimiter._take` の peek-then-consume ロールバック (`rate_limit.py:103-117`)。粗いが PoC として実用。

### T13
- a11y skip link / aria-live / `lang="ja"` 等 WCAG 系遵守 (`base.html.j2:6, 124-129`)。
- `step_up_mfa_modal.html.j2` の `role="dialog" / aria-modal / aria-labelledby / aria-describedby` が完備。
- `_mask_sid` / `_admin_user_to_view` の小粒関数化。

### T15
- `AclCacheOrchestrator.resolve_visible_file_ids` が L1 → L2 → DB を 1 メソッドで明示 (`acl_cache_orchestrator.py:58-110`)。
- `L1BitmapCache.get_or_build` の double-check + inflight Future dedupe (`l1_bitmap_cache.py:128-181`) は thundering herd を抑制する模範実装。
- `FakeAclProvider` / `FakeSidReuseDetector` の決定論的フェイク。

### T16
- `MaskingFilter` で audit logger を除外しつつ、message + extra を別個にマスクする実装 (`logging_setup.py:117-153`)。
- `compute_row_hash` の canonical_payload (sort_keys + ensure_ascii=False + default=str) で決定論担保。
- `verify_chain` がチェーン途中で `expected vs got` を 8 桁切詰めで表示 → 機密値漏らさず障害切分け可。

---

## 6. ファイル別サマリ

| ファイル | 行数 | 観点 | Critical | Major | Minor | 一行コメント |
|---|---:|---|---:|---:|---:|---|
| similarity/bk_tree.py | 172 | A,E | 0 | 0 | 1 | 良実装。死コード TIE_BREAK 定数の二重分岐のみ |
| similarity/naming_score.py | 169 | A,B | 0 | 0 | 1 | 例外時 silent fallback がやや暗黙 |
| application/similarity_service.py | 550 | B,C | 0 | 3 | 2 | gw 型情報欠落、N^2 ループ、run_id 衝突可能 |
| application/impact_service.py | 392 | B,C | 0 | 1 | 1 | asyncio.run の re-entrant 問題 |
| db/raw/feature_cooccurrence_repo.py | 167 | A | 0 | 0 | 0 | クリーン |
| db/raw/file_groups_repo.py | 242 | A,B | 0 | 0 | 1 | re-grouping 差分追跡が弱い |
| db/raw/feature_similarity_repo.py | 142 | A | 0 | 0 | 0 | クリーン |
| wiki/atomic_swap.py | 139 | C,E | 0 | 0 | 0 | 模範的 |
| application/wiki_service.py | 405 | B,A | 0 | 2 | 2 | utcnow / loop closure |
| infrastructure/wiki/markdown_renderer.py | 509 | A,B | 0 | 0 | 2 | 構造良。索引上限明示推奨 |
| domain/models/wiki.py | 86 | A | 0 | 0 | 1 | errors TypedDict 化推奨 |
| api/app.py | 187 | B | 0 | 0 | 1 | exception fallback 未実装 |
| api/cursor.py | 167 | D | 0 | 1 | 1 | プロセスローカル secret |
| api/deps.py | 151 | A,B | 0 | 0 | 0 | クリーン |
| api/rate_limit.py | 127 | C,E | 0 | 0 | 1 | rollback 競合 |
| api/sidechannel.py | 56 | A | 0 | 0 | 0 | クリーン |
| api/middleware/auth_middleware.py | 137 | D | 0 | 0 | 0 | CSRF 実装明確 |
| api/middleware/obo_middleware.py | 65 | B | 0 | 0 | 1 | obo フラグの伝播未連携 |
| api/middleware/acl_middleware.py | 68 | E | 0 | 0 | 0 | lazy パターン良 |
| api/middleware/audit_middleware.py | 77 | C | 0 | 1 | 0 | except Exception 範囲広い |
| api/middleware/rate_limit_middleware.py | 73 | D | 0 | 1 | 0 | XFF 未対応 |
| api/handlers/health.py | (短) | A | 0 | 0 | 0 | — |
| api/handlers/auth.py | 140 | D | 1 | 0 | 0 | Cookie secure=False |
| api/handlers/search.py | 141 | A,B | 0 | 0 | 2 | pending ダミー応答 |
| api/handlers/similarity.py | — | A | 0 | 0 | 0 | クリーン |
| api/handlers/admin.py | 134 | A | 0 | 0 | 0 | クリーン |
| api/handlers/audit.py | 74 | A | 0 | 0 | 0 | クリーン |
| api/handlers/web.py | 543 | B,D,A | 1 | 4 | 4 | 設計違反 (audit→users.html) / Any 型多用 |
| api/schemas/* | 各 30-110 | A | 0 | 0 | 1 | OpenAPI examples 不足 |
| application/search/search_service.py | 172 | B | 0 | 0 | 2 | FTS 未連携 (T17 待ち) |
| web/templating.py | 140 | A | 0 | 0 | 0 | クリーン |
| web/templates/*.j2 | 計 600+ | D,A | 1 | 1 | 7 | 外部 CDN / CSP 未設定 / sort form 外 |
| web/static/js/app.js | 85 | A | 0 | 0 | 1 | hidden 属性と class の二重管理 |
| acl/db_gateways.py | — | A | 0 | 0 | 0 | クリーン |
| db/raw/acl_repo.py | 507 | A | 0 | 1 | 0 | dead code (bindparams) |
| infrastructure/acl/ntfs_acl_provider.py | 219 | C,D | 0 | 0 | 1 | pywin32 fallback 良 |
| infrastructure/acl/fake_acl_provider.py | 144 | E | 0 | 0 | 0 | テスト fixture 模範 |
| infrastructure/cache/acl_cache_orchestrator.py | 137 | B,D | 0 | 0 | 1 | Fail Closed 明示 |
| infrastructure/cache/l1_bitmap_cache.py | 181 | B,E | 0 | 1 | 1 | TTL 切れ残留 |
| infrastructure/cache/l2_acl_cache.py | 127 | B | 0 | 1 | 1 | TTL filter は app 側で重い |
| application/acl_service.py | 445 | B,D | 0 | 0 | 1 | DI factory クリーン |
| scanner/acl_sync.py | 141 | B | 0 | 0 | 0 | クリーン |
| logging_setup.py | 305 | D | 0 | 0 | 1 | MaskingFilter 完成度高 |
| infrastructure/audit/hash_chain.py | 252 | D | 0 | 2 | 1 | thread lock 無し / anchor accept 緩い |
| infrastructure/audit/anchor_sync.py | 188 | C | 0 | 1 | 1 | tmp cleanup なし |
| application/audit_service.py | 178 | B | 0 | 0 | 0 | クリーン |
| application/hardening_service.py | 336 | B,C | 0 | 1 | 1 | _gw private 貫通 |
| infrastructure/credential/dpapi_provider.py | 147 | D | 0 | 1 | 1 | entropy なし |
| auth/totp_secret_storage.py | 82 | D | 0 | 0 | 1 | except Exception 広い |
| db/raw/audit_repo.py | 225 | A | 0 | 0 | 0 | クリーン |

合計: **Critical 2 / Major 24 / Minor 39**

---

## 7. 推奨される修正アクション (優先度別)

### P0 (即時、本番昇格前必須)
1. **Critical-1** Cookie `secure` flag を env 化、本番 `secure=True` を保証 (auth.py + web.py)
2. **Critical-2** Web UI の CDN 依存を排除、pre-build 静的アセット化 (NFR-S-02)
3. **Major-T12-1** acl_repo.py `lookup_acl_cache` の dead code 削除 (誤読防止)
4. **Major-T13-1** `admin_audit_page` の workaround を `pages/admin/audit_log.html.j2` 新設で解消
5. **Major-T16-1** HashChainAuditWriter に `threading.Lock` を実装 (並列 audit で chain 衝突防止)
6. **Major-T10-4** ImpactAnalysisService を async API へ移行 (web handler 統合のため)

### P1 (PoC 段階で対応、T17/T18 のうち)
7. **Major-T12-2** cursor secret を起動時必須化 or DPAPI 経由ホスト固定鍵
8. **Major-T12-4** /health を RateLimit middleware から skip
9. **Major-T12-6** X-Forwarded-For 信頼設定 (`TRUSTED_PROXIES` env)
10. **Major-T13-2** ImpactReport 属性アクセスを Pydantic / asdict ベースに統一
11. **Major-T13-4** web.py の `Any` 型を具象型に
12. **Major-T13-5** CSP header / X-Frame-Options / X-Content-Type-Options を全 HTML response に
13. **Major-T15-1** AclSyncService に `enqueue_invalidation_for_sid` 追加、private 貫通解消
14. **Major-T16-3** DPAPI entropy を環境変数 / レジストリ由来に
15. **Major-T16-4** verify_chain の anchor 値を明示引数化

### P2 (T22 本番昇格に向けて)
16. **Major-T10-1** cooccurrence O(N^2) → 逆 index 化
17. **Major-T10-2** `gw` 型情報の Protocol 化
18. **Major-T11-1** `datetime.utcnow()` → `datetime.now(UTC)` 全置換
19. **Major-T12-3** AuditFailureCounter (metrics) 追加
20. **Major-T12-5** TOTP コード形式の Form 検証強化
21. **Major-T15-2** L2 SQL レベルでの TTL filter
22. **Major-T15-3** L1 TTL 切れ即時 evict
23. **Major-T16-2** anchor LocalFileAnchor の tmp cleanup
24. Minor 全件: コードレビュー時 incremental 対応

---

## 8. 観点外の補足

- **import-linter 検証**: 本レビューは `.importlinter` 契約 (no_raw_db_from_application / no_raw_db_from_handlers) との整合性を、各レイヤの import 列で目視チェック済。`scanner.acl_sync` のみ非レイヤ glue として `db.raw` 直接アクセスを正当化 (docstring に明記)。
- **テストカバレッジ**: tests/unit/{similarity, wiki, api, web, acl, hardening} 各層に conftest.py + 単体テスト揃い、 tests/integration/test_*_e2e.py で 1 layer ごとに e2e がある。pytest fixture / marker の妥当性は別途 `claude/rules/testing.md` 準拠と推定 (本レビュー範囲では深掘りせず)。
- **NFR-P-04 (200ms)**: T10 cooccurrence は事前計算なので Query API 経路には影響しない。Search の N^2 (search_service.py) は将来 FTS5 BM25 化 (T17) で解決予定 (Minor-T12-7 で言及)。
- **a11y (WCAG)**: base.html.j2 の skip link / aria-live / lang=ja / focus-visible CSS は WCAG 2.4.1, 4.1.3, 3.2.1 を意識した実装。axe-core CI 自動化 (T19) で再評価予定。error templates の英語 h1 (Minor-T13-7) は T19 で要再確認。
- **T17 改善版との関連**: 本レビューは T17 で T08 関連の Critical-1 (logging_setup) が解消された事実を前提に進めた。今回の Critical 2 件は T17 で着手されていない新規箇所。

---

> 次のアクション: 本レポートを基に `/sc:improve` で P0 / P1 群を 2 cycle 実施 (`T44 T10-T16 コードレビュー & 修正 (2 回)`)。Critical 2 件は人手レビュー必須 (Cookie secure / CDN 排除)。
