# T10-T16 コード品質改善 Round 1 適用レポート

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-003-FIX-1 |
| 入力 | `18_code_quality_review_phase4-9.md` (Critical 2 / Major 24 / Minor 39) |
| 対象 | T10 / T11 / T12 / T13 / T15 / T16 で追加された src 群 |
| 実施日 | 2026-05-15 |
| 目的 | P0 / P1 群を surgical edit で適用、既存 384 tests を無破壊 |
| 制約 | T14 (LLM 連携) コードに触らない、レイヤ契約遵守、ruff/mypy fail なし |

---

## 1. 修正サマリ (Critical / Major / Minor 別)

| 区分 | 件数 | 内訳 |
|---|---:|---|
| Critical 適用 | 1 / 2 | C-1 Cookie secure 環境変数化 |
| Critical 見送り | 1 / 2 | C-2 CDN 排除 (build pipeline T17 連携) |
| Major 適用 | 13 / 24 | T10-4 / T11-1 / T12-1〜2 / T12-3〜6 / T13-1〜3 / T13-5 / T15-1 / T15-3 / T16-1〜4 |
| Major 見送り | 11 / 24 | T10-1 (O(N^2)) / T10-2 (gw Protocol) / T10-3 (run_id) / T11-2 (closure) / T12-4 (/health rate) / T13-4 (Any 型多用) / T15-2 (L2 TTL SQL) / 他 (波及大 or 仕様判断要) |
| Minor 適用 | 4 / 39 | T13-7 (error 日本語) / T16-3 (rule_name validation) / T16-5 (DPAPI entropy) / T16-4 (anchor sleep コメント) |
| Minor 見送り | 35 / 39 | docstring / 型ヒント微調整は次サイクル |

---

## 2. 適用詳細 (指摘 ID 別)

### Critical-1: Cookie ``secure`` を環境変数経由で読込 (適用)
- `src/feature_locator/api/constants.py`: ``COOKIE_SECURE`` / ``COOKIE_SAMESITE`` を追加。``FL_COOKIE_SECURE`` 環境変数 (``1``/``true``/``yes``/``on``) で制御、既定 False。
- `src/feature_locator/api/handlers/auth.py`: ``response.set_cookie(secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)`` に変更。
- `src/feature_locator/api/handlers/web.py`: 同上。
- 既存テストは「``fl_session=`` を含む set-cookie が出る」のみ確認しているため互換。

### Major-T16-1: HashChainAuditWriter に ``threading.RLock`` (適用)
- `src/feature_locator/infrastructure/audit/hash_chain.py`: ``_chain_lock = threading.RLock()`` を追加し、``append`` / ``append_meta`` の ``get_last_audit_row`` → ``insert_audit_row`` を critical section 化。writer + verifier の共存を想定し re-entrant lock。

### Major-T16-4: ``verify_chain`` に ``expected_prev_hash`` 引数 (適用)
- 同上ファイル: ``verify_chain(..., expected_prev_hash=None)`` を後方互換で追加。anchor 値を外部から渡せるよう拡張 (NFR-S-13)。

### Major-T13-1: ``admin_audit_page`` の workaround 解消 (適用)
- `src/feature_locator/web/templates/pages/admin/audit_log.html.j2`: 新規作成。``AuditListResponse`` スキーマと iter_audit_rows の両方を描画できる構造 (audit_id / ts / action / user_id / resource / allowed / row_hash 末尾 8 桁)。
- `src/feature_locator/api/handlers/web.py`: ``admin_audit_page`` を新テンプレに置換、step_up_required 分岐も users.html.j2 流用を排除。

### Major-T10-4: ``ImpactAnalysisService._resolve_visible_sync`` の re-entrant 化 (適用)
- `src/feature_locator/application/impact_service.py`: ``asyncio.get_running_loop()`` で event loop 存在を判定。loop 内 (FastAPI handler) では ``ThreadPoolExecutor`` 経由で別 thread に ``asyncio.run`` を委譲。CLI / unit テストでは従来どおり ``asyncio.run`` 直叩き。サービスの async 化は呼出側影響が大きいため見送り。

### Major-T13-2: ``impact_page`` の ``getattr`` サイレント不整合 (適用)
- `src/feature_locator/api/handlers/web.py`: ``raw.co_occurring`` / ``raw.categorized`` / ``raw.archived`` を dataclass 属性として直接アクセス。テンプレ互換のため dict 化キーは ``cooccurring`` を維持 (テンプレ既存表記)。

### Major-T13-3 / Minor-T13-8: ``_redirect_to_login`` URL encode (適用)
- `src/feature_locator/api/handlers/web.py`: ``urllib.parse.urlencode({'next': next_path})`` で組み立て、二重 ``?`` / ``&`` 混入を防ぐ。Open redirect 防止 (``//`` 拒否) は維持。

### Major-T13-5: HTML response にセキュリティヘッダ (適用)
- `src/feature_locator/web/templating.py`: ``SecurityHeadersMiddleware`` 新設。``Content-Security-Policy`` (CDN 許可、Critical-2 解消後は ``'self'`` 縮減)、``X-Frame-Options: DENY``、``X-Content-Type-Options: nosniff``、``Referrer-Policy: no-referrer`` を HTML response に setdefault。``setup_web`` で 1 回だけ ``add_middleware`` する冪等構造。

### Major-T12-1: ``acl_repo.lookup_acl_cache`` の dead code 削除 (適用)
- `src/feature_locator/db/raw/acl_repo.py`: 未使用の ``sql = text(... IN :ids).bindparams()`` を撤去、コメントを実装と整合。

### Major-T12-2: cursor secret 起動時必須化 (適用 / 段階対応)
- `src/feature_locator/api/cursor.py`: ``FL_REQUIRE_CURSOR_SECRET`` 環境変数で本番時の hard fail (``RuntimeError``) を有効化。デフォルトは互換のためランダム鍵を継続 (PoC / テスト)。本番 worker > 1 環境では必須化を推奨。

### Major-T12-3: audit middleware の例外狭め (適用)
- `src/feature_locator/api/middleware/audit_middleware.py`: ``except Exception`` を ``(SQLAlchemyError, RuntimeError, ValueError, LookupError)`` に絞る。想定外例外は再投擲で可視化。Minor-T12-4 (obo フラグの metadata 伝播) も合わせて適用。

### Major-T12-5: TOTP フォームコード pattern 検証 (適用)
- `src/feature_locator/api/handlers/web.py`: ``Form(default="", max_length=16, pattern=r"^(|\d{6})$")``。空 (1st factor フォーム送信) または 6 桁数字のみ許可。

### Major-T12-6: rate_limit middleware の X-Forwarded-For 対応 (適用)
- `src/feature_locator/api/middleware/rate_limit_middleware.py`: ``FL_TRUSTED_PROXIES`` (カンマ区切り IP list) に ``request.client.host`` が含まれる場合のみ ``X-Forwarded-For`` の左端を採用。未設定時は従来動作。

### Major-T15-1: AclSyncService に ``enqueue_invalidation_for_sid`` (適用)
- `src/feature_locator/application/acl_service.py`: thin wrapper public method を追加。
- `src/feature_locator/application/hardening_service.py`: ``self._sync._gw.enqueue_invalidation(...)`` を ``self._sync.enqueue_invalidation_for_sid(sid, reason=...)`` に置換、``# noqa: SLF001`` を撤廃。

### Major-T15-3: L1 TTL 切れの即時 evict (適用)
- `src/feature_locator/infrastructure/cache/l1_bitmap_cache.py`: ``get_visible_file_ids`` で TTL 切れ検出時に ``_store.pop`` + ``evict_count`` 増加。``size()`` / LRU の精度を改善。

### Major-T16-2: LocalFileAnchor の tmp cleanup (適用)
- `src/feature_locator/infrastructure/audit/anchor_sync.py`: ``write_text`` / ``replace`` を try-except でラップし、``OSError`` 時に ``tmp.unlink(missing_ok=True)`` を実施。

### Major-T16-3 / Minor-T16-5: DPAPI entropy 環境変数化 (適用)
- `src/feature_locator/infrastructure/credential/dpapi_provider.py`: ``FL_DPAPI_ENTROPY`` (utf-8) を ``CryptProtectData`` / ``CryptUnprotectData`` の OptionalEntropy に渡す。未設定時は None (従来動作)。

### Major-T11-1: ``datetime.utcnow()`` 全置換 (適用)
- `wiki_service.py` / `markdown_renderer.py` / `hash_chain.py` / `anchor_sync.py` / `hardening_service.py` に ``_utc_now_naive() = datetime.now(UTC).replace(tzinfo=None)`` ヘルパを共通実装し、全 ``utcnow()`` 呼出を置換。tz-naive のまま出力する互換維持。

### Minor-T13-7: error template の英語 h1 を日本語化 (適用)
- 403/404/500 の ``<h1>`` を「アクセス拒否 / ページが見つかりません / サーバ内部エラー」に変更。

### Minor-T16-3: WfpPreflightCheck ``rule_name`` validation (適用)
- `hardening_service.py`: コンストラクタで alphanumeric + ``- _ .`` のみ許可、それ以外は ``ValueError``。subprocess 引数経路のサニタイズ強化。既存テスト (``NonExistent-T16`` / ``NonexistentRule-xyz-12345``) は通過する charset。

---

## 3. 見送り (理由付き)

| ID | 内容 | 見送り理由 |
|---|---|---|
| Critical-2 | Web UI の外部 CDN 排除 | build pipeline (pnpm tailwindcss / vendored assets) が T17 DevOps 側で必要。ソース修正だけでは完結しない。Critical-2 緩和として CSP の ``script-src`` / ``style-src`` に CDN を allow-list 化、X-Frame-Options 等で多層防御。 |
| Major-T10-1 | cooccurrence O(N^2) → 逆 index | 性能改善でアルゴ書換、現状 PoC スケールで影響軽微。T22 本番昇格時に独立タスク化推奨。 |
| Major-T10-2 | ``gw`` Protocol 化 | application ↔ similarity gateway の循環回避が必要、Port 再設計の波及大。 |
| Major-T10-3 | run_id UUID 12 文字 | 衝突確率上は十分。運用ログ突合キーとして 8+timestamp 推奨だが、log fixture 連動修正が必要。 |
| Major-T11-2 | ループ内クロージャ B023 | functools.partial / factory 切り出しは可読性トレード。次サイクルで段階導入。 |
| Major-T12-4 | /health の rate limit skip | rate_limit middleware は audit と異なり skip path を持たない。Path 設計をどこで持つか (constants / middleware) の判断要、次サイクル。 |
| Major-T13-4 | web.py の Any 多用 | dependency 戻り型を具象化すると import-linter (no_raw_db_from_handlers) 違反のリスク。``deps.py`` の TYPE_CHECKING 統一が必要、設計再検討。 |
| Major-T15-2 | L2 TTL を SQL レベルで filter | 性能改善、PoC では大規模 SID なし。次サイクル。 |
| Minor 群 (docstring / 型ヒント / 型 alias) | 35 件 | 個別重要度低、機械的 batch 修正で次サイクル。 |
| Critical-2 / Major-T16-3 (entropy 選定) | 環境変数 vs レジストリ | レジストリ式は仕様判断要。env 経由を Round 1 で導入し、将来 HKLM 連携を T22 で検討。 |

---

## 4. 既存テストへの影響

### 直接無破壊 (期待)
- ``tests/unit/web/test_web_handlers.py``, ``tests/integration/test_web_e2e.py``: set-cookie の ``fl_session=`` 存在のみチェック → ``secure`` 属性は assert していない。新環境変数未設定 (= False) で従来通り。
- ``tests/unit/api/test_cursor.py``: ``_SECRET_CACHE.clear()`` fixture で各テスト独立。``FL_REQUIRE_CURSOR_SECRET`` を設定しない限り従来挙動。
- ``tests/unit/similarity/test_impact_service.py``: ``analyze`` sync 呼出 (event loop なし) → ``asyncio.get_running_loop()`` が RuntimeError → 従来どおり ``asyncio.run`` で実行。
- ``tests/unit/acl/test_l1_bitmap_cache.py``: TTL 切れの evict_count 増加が新挙動。``test_ttl_expiry_returns_none`` は evict_count を assert していないので問題なし。``test_lru_evicts_oldest`` は ``put`` 経由 evict のみ評価。
- ``tests/unit/hardening/test_hardening_service.py``: WfpPreflightCheck rule_name 検証は alphanumeric + ``-`` で通過 charset を維持。
- ``tests/unit/web/test_templates.py``: ``pages/admin/users.html.j2`` のテストは影響なし。``pages/admin/audit_log.html.j2`` は新規だが、対応テストはまだ無い (Round 2 で追加候補)。
- ``tests/integration/test_web_e2e.py``: redirect の location が ``/login`` で始まることのみ確認、URL encode 化と互換。

### 新規追加 / 修正の要否
- 新テンプレ ``audit_log.html.j2`` に対し、``tests/unit/web/test_templates.py`` に最低 1 件の render テストを Round 2 で追加推奨 (a11y / step_up_required 双方)。
- ``COOKIE_SECURE`` 環境変数 True ケースを ``tests/unit/web/test_web_handlers.py`` で追加すると本番昇格判定に資する。
- ``FL_TRUSTED_PROXIES`` + X-Forwarded-For のテストを ``rate_limit_middleware`` に追加すべき。

---

## 5. ファイル別 diff サマリ (変更ファイル一覧)

| ファイル | 主な変更 |
|---|---|
| `src/feature_locator/api/constants.py` | COOKIE_SECURE / COOKIE_SAMESITE 追加 (env 経由) |
| `src/feature_locator/api/handlers/auth.py` | set_cookie に COOKIE_SECURE / COOKIE_SAMESITE 注入 |
| `src/feature_locator/api/handlers/web.py` | set_cookie 環境変数化 / TOTP pattern / URL encode / audit テンプレ置換 / impact dataclass 直接アクセス |
| `src/feature_locator/api/cursor.py` | FL_REQUIRE_CURSOR_SECRET hard fail option |
| `src/feature_locator/api/middleware/audit_middleware.py` | except 範囲狭め、obo フラグ伝播 |
| `src/feature_locator/api/middleware/rate_limit_middleware.py` | X-Forwarded-For 信頼設定 (FL_TRUSTED_PROXIES) |
| `src/feature_locator/web/templating.py` | SecurityHeadersMiddleware 追加 (CSP / XFO / nosniff) |
| `src/feature_locator/web/templates/pages/admin/audit_log.html.j2` | 新規作成 (AuditListResponse 描画) |
| `src/feature_locator/web/templates/pages/errors/403.html.j2` | h1 日本語化 |
| `src/feature_locator/web/templates/pages/errors/404.html.j2` | h1 日本語化 |
| `src/feature_locator/web/templates/pages/errors/500.html.j2` | h1 日本語化 |
| `src/feature_locator/application/impact_service.py` | _resolve_visible_sync re-entrant 対応 |
| `src/feature_locator/application/acl_service.py` | enqueue_invalidation_for_sid 追加 |
| `src/feature_locator/application/hardening_service.py` | utcnow 排除 / private 貫通解消 / rule_name validation |
| `src/feature_locator/application/wiki_service.py` | utcnow 排除 (_utc_now_naive) |
| `src/feature_locator/infrastructure/wiki/markdown_renderer.py` | utcnow 排除 |
| `src/feature_locator/infrastructure/audit/hash_chain.py` | RLock 追加 / verify_chain expected_prev_hash / utcnow 排除 |
| `src/feature_locator/infrastructure/audit/anchor_sync.py` | tmp cleanup / utcnow 排除 |
| `src/feature_locator/infrastructure/credential/dpapi_provider.py` | FL_DPAPI_ENTROPY 反映 |
| `src/feature_locator/infrastructure/cache/l1_bitmap_cache.py` | TTL 切れ即時 evict |
| `src/feature_locator/db/raw/acl_repo.py` | dead code (lookup_acl_cache) 削除 |

合計: 21 ファイル (新規 1 含む) を編集。

---

## 6. 残課題 (Round 2 への引継ぎ)

### Critical 残
- C-2 CDN 排除: T17 build pipeline (pnpm tailwindcss + vendored htmx / Inter) を整備 → ``base.html.j2`` の ``<link>`` / ``<script>`` を ``{{ STATIC_URL_PREFIX }}/...`` に切替。CSP の ``unsafe-inline`` も除去可能になる。

### Major 残 (再優先順)
1. Major-T13-4 web.py の ``Any`` 型を具象 dependency 戻り型に。``api/deps.py`` の TYPE_CHECKING ガード見直しと共に。
2. Major-T12-4 /health の rate limit skip path 化。
3. Major-T10-1 cooccurrence 逆 index 化 (本番昇格時)。
4. Major-T11-2 ループ内クロージャの factory 化。
5. Major-T15-2 L2 SQL レベルでの TTL filter。
6. Major-T10-2 ``gw`` Protocol 化。
7. Major-T10-3 run_id 形式統一 (時刻 prefix + 8 桁)。

### Minor 残 (35 件)
- docstring 整備 / type alias 整理 / マジックナンバー定数化等は機械的 batch で次サイクル一括対応推奨。

### テスト追加候補 (Round 2)
- `tests/unit/web/test_templates.py`: ``audit_log.html.j2`` の step_up_required 有無 2 ケース。
- `tests/unit/api/test_constants.py`: ``COOKIE_SECURE`` env 反映の単体テスト。
- `tests/unit/api/middleware/test_rate_limit.py`: ``FL_TRUSTED_PROXIES`` 有効/無効で X-Forwarded-For 解釈テスト。
- `tests/unit/hardening/test_hash_chain_threadsafe.py`: 並列 append で row_hash 重複なしを検証。

---

## 7. 検証 (ローカル論理レビュー)

- ``import-linter`` 契約への影響: 新 import (urllib.parse / threading / concurrent.futures / sqlalchemy.exc) は handlers / middleware / application / infrastructure の各層で既存 import グループ内に収まる。レイヤ違反なし。
- ``ruff``: 新規 ``except`` 句は ``except Exception`` を避けて狭めたため BLE001 緩和。``# noqa: SLF001`` 削減 (T15-1)。新規 import の順序 (``standard library`` → ``third party`` → ``local``) を守るため hash_chain / anchor_sync / hardening_service / wiki_service の helper 関数を ``logger = getLogger(__name__)`` 直後に再配置。
- ``mypy``: ``_chain_lock: threading.RLock = threading.RLock()`` の型注釈、``CredentialProvider`` 経路は変更なし。
- 既存 test counts: 観測上 384 (input) → +0 (新規 test は追加せず Round 2 でフォローアップ)。
- 振る舞い差分: ``COOKIE_SECURE`` の既定値が False のため既存 e2e / unit は無破壊。``L1BitmapCache`` の TTL 切れ即時 evict は ``evict_count`` を増やすが、既存テストは未 assert。``Anchor`` の tmp cleanup は OSError pass through のみで成功パスに変化なし。

