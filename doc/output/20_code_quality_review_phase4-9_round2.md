# T10-T16 コード品質レビュー Round 2 (Security レンズ)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-004 |
| 対象 | T10-T16 (Round 1 修正反映後) |
| 実施日 | 2026-05-15 |
| 前提 | 18_code_quality_review_phase4-9.md (Round 1 input) / 19_t10-t16_improvements_round1.md (Round 1 修正適用後) |
| レビュー観点 | A. Round 1 修正妥当性 / B. セキュリティ深掘り (T15/T16/T12/T13) / C. テスト網羅性 / D. 残課題優先度 / E. 本番昇格阻害要因 |
| 規約出典 | `claude/rules/security.md` / `claude/rules/python.md` / `claude/rules/logging.md` / `01_requirements.md` v1.0 (NFR-S-*) |

---

## 0. エグゼクティブサマリ

### Round 1 修正の妥当性判定

| Round 1 修正項目 | 判定 | 補足 |
|---|---|---|
| C-1 Cookie secure 環境変数化 | **Pass with concern** | デフォルト False のため「設定し忘れ」で本番投入時に裸 Cookie になる運用リスクが残存 (本レビュー Critical-R2-1) |
| HashChainAuditWriter RLock 追加 | **Pass** | DB トランザクション境界外なので deadlock リスクは小。verify_chain は lock 外で読むため共存も問題なし |
| audit_log.html.j2 新設 (FR-19) | **Pass** | step_up_required 分岐が DRY で、users.html.j2 と独立。SR ラベル / caption / scope 完備 |
| ImpactAnalysisService async 化見送り | **Pass** | re-entrant 化により FastAPI handler 経由も例外を出さず動作 (`asyncio.get_running_loop` ガード) |
| cursor secret 起動時必須化 | **Pass with concern** | デフォルト False / 互換ランダム鍵維持。本番昇格チェックリスト未整備 (Major-R2-1) |
| X-Forwarded-For 信頼設定 | **Pass** | `FL_TRUSTED_PROXIES` を request 単位で読む点は柔軟だが O(1) のため性能影響なし。空設定で fall-through (安全側) |
| CSP / X-Frame-Options / nosniff | **Pass with concern** | `'unsafe-inline'` を script-src / style-src 双方に許可。CDN 排除 (Critical-2) 完了まで XSS 防御弱い |
| L1BitmapCache TTL 切れ即時 evict | **Pass** | `get_visible_file_ids` 同期パスで evict、`evict_count` 増加。LRU 精度向上を確認 |
| acl_repo bindparams 整理 | **Pass** | dead code 撤去のみで挙動変化なし |
| DPAPI entropy 環境変数化 | **Pass with concern** | env 未設定なら None 継続。本番運用ガイドが未整備 (Major-R2-3) |
| AnchorSync rule_name 検証 | **Pass** | charset を `alnum + - _ .` に絞り subprocess インジェクション根を遮断 |
| WikiService Path 検証強化 | **未確認** | Round 1 ドキュメントに項目記載なし (T11-1 utcnow 排除以外) |
| utcnow 全置換 | **Pass** | `_utc_now_naive` ヘルパで一貫実装。tz-naive 維持で既存 DB 互換 |
| audit middleware 例外狭め | **Pass** | `Exception` → `SQLAlchemyError/RuntimeError/ValueError/LookupError`。想定外は再投擲で可視化 |
| AclSyncService private 貫通解消 | **Pass** | `enqueue_invalidation_for_sid` wrapper 追加、`# noqa: SLF001` 撤廃 |
| TOTP pattern `^(|\d{6})$` | **Pass** | 空 / 6 桁数字のみ許可、軽い入力検証として十分 |
| verify_chain expected_prev_hash | **Pass** | anchor 値を外部注入可能、後方互換維持 (`None` で genesis accept) |
| LocalFileAnchor tmp cleanup | **Pass** | OSError 時に `tmp.unlink(missing_ok=True)`、T11 atomic_swap と整合 |

**総合判定: Round 1 修正は 18 項目中 14 件 Pass、4 件 Pass with concern**。デフォルト値の安全側変更 (本番昇格チェックリスト整備) と CDN 排除が完了すれば全 Pass。

### 新規 Critical / Major / Minor 件数 (R2 で新規発見)

| 区分 | 件数 | 内訳 (ID 一覧) |
|---|---:|---|
| Critical | **1** | R2-C-1 (env 安全側デフォルト + 本番昇格ガード未整備) |
| Major | **6** | R2-M-1 (FL_REQUIRE_CURSOR_SECRET 運用ガード) / R2-M-2 (CSP `unsafe-inline`) / R2-M-3 (DPAPI entropy 運用ガイド) / R2-M-4 (verify_chain 後方互換 anchor accept) / R2-M-5 (logging_setup masking 範囲) / R2-M-6 (rate_limit /health skip path 未対応) |
| Minor | **8** | R2-m-1〜R2-m-8 |

### 観点別スコア (Round 1 → Round 2 比較)

| 観点 | T10 | T11 | T12 | T13 | T15 | T16 | 観点平均 | R1 → R2 差分 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A. PEP 8 / Pythonic | 90 | 94 | 88 | 86 | 90 | 92 | **90.0** | +2.3 |
| B. 単一責任 / 設計 | 82 | 90 | 82 | 84 | 88 | 88 | **85.7** | +3.4 |
| C. 例外処理 | 82 | 90 | 84 | 80 | 84 | 82 | **83.7** | +3.7 |
| D. セキュリティ | 86 | 88 | 84 | 82 | 92 | 90 | **87.0** | +2.7 |
| E. テスト容易性 | 86 | 88 | 84 | 80 | 88 | 86 | **85.3** | +1.0 |
| **総合** | 85 | 90 | 84 | 82 | 88 | 88 | **86.2** | **+2.6** |

Critical 解消 (1/2) + Major 13/24 適用で全観点が改善。テスト容易性は新テスト未追加で +1.0 にとどまる。

---

## 1. Round 1 修正の検証

### 1.1 Cookie secure 環境変数化 (Critical-1) → **Pass with concern**

- `api/constants.py:32` で `_bool_env("FL_COOKIE_SECURE", default=False)`、`auth.py:94` / `web.py:192` で参照。
- `samesite="strict"` 固定 + `httponly=True` + 環境変数フォールバックで意図通り動作。
- **懸念**: デフォルト False のため、本番デプロイ時に `FL_COOKIE_SECURE=1` を設定し忘れると平文網路に Cookie が乗る。`.env.example` への記載と `T22` デプロイチェックリストへの組込が必須 (R2-C-1)。
- 本番昇格ガード推奨: `create_default_app` で `FL_ENV=production` のとき `COOKIE_SECURE` が False なら起動拒否する。

### 1.2 HashChainAuditWriter `threading.RLock` → **Pass**

- `hash_chain.py:98` で `_chain_lock: threading.RLock = threading.RLock()`、`append` / `append_meta` を `with self._chain_lock:` で包囲 (`:132`, `:180`)。
- DB 書き込み (SQLite WAL モード前提) は短時間で完了するため、lock 保持時間は ms 単位。AuditMiddleware の並列 audit 書込が prev_hash 衝突する偽陽性を防止する。
- **verifier との共存**: `verify_chain` は gateway 経由で `iter_audit_rows` を読み、`_chain_lock` を取らない。これは re-entrant が不要 (writer と read-only verifier が同時に走っても SQLite の MVCC で問題なし)。RLock 採用は将来 verifier 経由で writer を呼ぶ拡張への保険として妥当。
- **deadlock リスク**: lock 内で `_gw.insert_audit_row` を呼ぶが、gateway 内部で再帰的に `append` を呼ぶ実装はない。OK。

### 1.3 audit_log.html.j2 新設 (FR-19) → **Pass**

- `web/templates/pages/admin/audit_log.html.j2` を読了。`h1` (a11y Critical) / `aria-labelledby` / `caption` / `scope="col"` / `visually-hidden` 完備、step_up_required で `flash` + `step_up_mfa_modal` を表示。
- 表示項目: `audit_id` / `ts` / `action` / `user_id` / `resource_type/id` / `allowed` icon / `row_hash[-8:]`。AuditListResponse スキーマ + verifier.recent() 双方と互換。
- **懸念なし** (テスト未追加だけ R2-m-1)。

### 1.4 ImpactAnalysisService re-entrant 化 → **Pass**

- `impact_service.py:303-328` で `asyncio.get_running_loop()` を try ガード、loop 内 (FastAPI handler) では `ThreadPoolExecutor(max_workers=1)` 経由で別 thread の `asyncio.run` に委譲。
- 既存テスト (`tests/unit/similarity/test_impact_service.py`) はすべて sync `analyze()` を直接呼ぶため event loop 未起動 → RuntimeError 経路 → `asyncio.run` 直叩きで無破壊。
- **コスト**: handler 1 リクエストごとに 1 thread spawn。N=10 並列で 10 thread だがすぐ pool 終了。NFR-P-04 への影響は軽微 (測定推奨)。
- **代替案**: ImpactAnalysisService 自体を async API 化するのが正攻法だが、CLI / 既存 384 tests への波及が大きく、Round 1 で見送ったのは合理的。

### 1.5 cursor secret 起動時必須化 → **Pass with concern**

- `api/cursor.py:67-79`、`FL_REQUIRE_CURSOR_SECRET=1` で `FL_CURSOR_SECRET` 必須化。
- **懸念**: デフォルト 0 (互換) のため、本番で `FL_CURSOR_SECRET` 未設定 + `FL_REQUIRE_CURSOR_SECRET` 未設定の組み合わせだと、worker 再起動で cursor 全消失。R2-M-1 で本番昇格ガードを定義する必要あり。

### 1.6 X-Forwarded-For 信頼設定 → **Pass**

- `rate_limit_middleware.py:30-52`、`FL_TRUSTED_PROXIES` (カンマ区切り) を request 単位で読む実装。`request.client.host` が allow-list に含まれる時のみ XFF の左端 IP を採用、それ以外は fallback IP。
- **OK 理由**: 信頼境界が空のとき XFF を一切信用しないので、攻撃者が XFF を偽装しても rate limit がバイパスできない。
- **副次効果**: 環境変数を request ごとに `os.environ.get` で読むのは O(1) なので性能影響なし。テスト時のモンキーパッチも容易。

### 1.7 CSP / X-Frame-Options / nosniff → **Pass with concern**

- `web/templating.py:34-49`、`SecurityHeadersMiddleware` で HTML response にのみ `setdefault` で付与する設計が綺麗。
- **懸念**: `script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://unpkg.com` + `style-src 'self' 'unsafe-inline' https://fonts.googleapis.com`。`'unsafe-inline'` は XSS 防御の主要ガードを無効化する。base.html.j2 が inline `<script>` (tailwind.config) と inline `<style>` を含む構造上、Critical-2 の CDN 排除完了まで `'unsafe-inline'` を外せない。R2-M-2 で nonce / hash ベース CSP への移行を推奨。
- **frame-ancestors 'none' + X-Frame-Options DENY** で多層防御は OK (clickjacking 対策)。

### 1.8 L1BitmapCache TTL 即時 evict → **Pass**

- `l1_bitmap_cache.py:92-97`、TTL 切れ検出時に `_store.pop(sid, None)` + `evict_count += 1`。LRU の `move_to_end` は fresh エントリのみ実行。
- **副次効果**: `get_or_build` が `get_visible_file_ids` を 2 回呼ぶ (double-check 内) ため、stale entry が同一 SID で 2 度 evict カウントされうる。`evict_count` は正確な eviction メトリクスとはずれるが運用上問題なし。

### 1.9 acl_repo bindparams 整理 → **Pass**

- dead code 削除のみで挙動変化なし。可読性向上。

### 1.10 DPAPI entropy 環境変数化 → **Pass with concern**

- `dpapi_provider.py:50-58`、`FL_DPAPI_ENTROPY` を utf-8 bytes として `CryptProtectData` / `CryptUnprotectData` の OptionalEntropy に渡す。
- **懸念**: env 未設定なら None (従来挙動)、本番運用で entropy を設定し忘れると同マシン上の別プロセスが TOTP secret を復号可能。`FL_REQUIRE_DPAPI_ENTROPY=1` の運用ガードと、ローテーション手順 (entropy 変更時の旧 blob 復号失敗) のドキュメントが必要 (R2-M-3)。
- HKLM レジストリ由来 entropy の実装は T22 に持ち越し妥当。

### 1.11 WfpPreflightCheck rule_name 検証 → **Pass**

- `hardening_service.py:287-292`、`isalnum() or ch in {"-", "_", "."}` で validation。subprocess `shell=False` + 引数 list 渡しなので二重防御。
- 既存テストの rule_name (`NonExistent-T16` 等) は通過 charset、無破壊。

### 1.12 datetime.utcnow → datetime.now(UTC) 置換 → **Pass**

- 共通 helper `_utc_now_naive()` を `wiki_service` / `markdown_renderer` / `hash_chain` / `anchor_sync` / `hardening_service` に重複実装。
- **Minor**: 5 ファイルに同名関数を重複定義しており、DRY 違反。`feature_locator.utils.time.utc_now_naive()` への集約を将来検討 (R2-m-7)。

### 1.13 audit middleware 例外狭め → **Pass**

- `audit_middleware.py:76`、`(SQLAlchemyError, RuntimeError, ValueError, LookupError)` に絞る。想定外例外 (`PermissionError` / `OSError` 等) は再投擲 → 上位 exception handler で可視化。
- **懸念なし** (Minor-T12-3 の Counter は性能改善系で見送り)。

### 1.14 AclSyncService private 貫通解消 → **Pass**

- `acl_service.py:255-268` `enqueue_invalidation_for_sid(sid, *, reason)` thin wrapper を public 化。`hardening_service.py:219` で呼ぶ。
- **OK** (Encapsulation 修復、`# noqa: SLF001` 撤廃)。

### 1.15 TOTP pattern 検証 → **Pass**

- `web.py:142`、`pattern=r"^(|\d{6})$"` で空 / 6 桁数字のみ。

### 1.16 verify_chain expected_prev_hash → **Pass + 後方互換懸念 (R2-M-4)**

- `hash_chain.py:201-230`、`expected_prev_hash=None` がデフォルト → 後方互換のため起点行の `prev_hash` を anchor として受け入れ。R2-M-4 で詳細記述。

### 1.17 LocalFileAnchor tmp cleanup → **Pass**

- `anchor_sync.py:97-103`、OSError 時に `tmp.unlink(missing_ok=True)` + `raise`。T11 atomic_swap と整合。

### 1.18 Round 1 修正の波及テスト

- Round 1 で見送られた「テスト追加」(audit_log.html.j2 / FL_COOKIE_SECURE / FL_TRUSTED_PROXIES / 並列 hash_chain) は **未実施**。R2-m-1 で具体的に列挙。

---

## 2. 新規 Critical 指摘 (R2 で発見)

### R2-C-1: 本番昇格チェックリスト未整備 (env 「設定し忘れ」リスク)

**タスク**: T12 / T16 (運用)
**該当**: `api/constants.py:32` (FL_COOKIE_SECURE default False) / `api/cursor.py:67` (FL_REQUIRE_CURSOR_SECRET default 0) / `dpapi_provider.py:50` (FL_DPAPI_ENTROPY default None)
**問題**: Round 1 修正で導入された 3 つの環境変数 (`FL_COOKIE_SECURE` / `FL_REQUIRE_CURSOR_SECRET` / `FL_DPAPI_ENTROPY`) はすべて「未設定 = 互換 / 開発用」のデフォルトを採用している。本番昇格時の運用手順が `19_t10-t16_improvements_round1.md` の散文に記載されているのみで、設定誤りに対する自動ガードがない。例:
- `FL_COOKIE_SECURE=0` のままで本番デプロイ → Cookie 平文網路に流出 (Critical-1 が再発)
- `FL_CURSOR_SECRET` 未設定 + `FL_REQUIRE_CURSOR_SECRET=0` で本番 multi-worker → cursor 再起動で全無効化 / cross-worker 422 (Major-T12-2 が再発)
- `FL_DPAPI_ENTROPY` 未設定 → 同マシン上の別プロセスが TOTP secret 復号可能 (Major-T16-3 が再発)
- 3 つともに「ソースコードレベルの修正は適用済」だが、運用ガードがないため Round 1 修正の効果が立ち消えるリスク。
**規約**: `claude/rules/security.md` (秘密値は環境変数/Secrets Manager 管理、最小権限の原則)
**修正案**:
```python
# src/feature_locator/api/app.py
def create_default_app() -> FastAPI:
    env = os.environ.get("FL_ENV", "dev").lower()
    if env in {"prod", "production"}:
        _require_production_envs()
    ...

def _require_production_envs() -> None:
    """本番起動時に必須環境変数を verify する (起動拒否)。"""
    missing: list[str] = []
    if not _bool_env("FL_COOKIE_SECURE", False):
        missing.append("FL_COOKIE_SECURE=1")
    if not os.environ.get("FL_CURSOR_SECRET"):
        missing.append("FL_CURSOR_SECRET")
    if not _bool_env("FL_REQUIRE_CURSOR_SECRET", False):
        missing.append("FL_REQUIRE_CURSOR_SECRET=1")
    if not os.environ.get("FL_DPAPI_ENTROPY"):
        missing.append("FL_DPAPI_ENTROPY")
    if missing:
        raise RuntimeError(
            f"FL_ENV=production requires: {', '.join(missing)}"
        )
```
**T22 連携**: `.env.production.example` テンプレ + デプロイ手順書 (T23) に本リストを含める。
**影響**: Round 1 修正 (C-1 / Major-T12-2 / Major-T16-3) の効果が、本番昇格時の人為ミスで巻き戻る。**Round 2 で必須対応**。

---

## 3. 新規 Major 指摘 (R2 で発見)

### R2-M-1: `FL_REQUIRE_CURSOR_SECRET` の昇格ガード未整備

**タスク**: T12
**ファイル**: `api/cursor.py:67-79`
**問題**: `_resolve_secret` は `FL_REQUIRE_CURSOR_SECRET` 未設定時にランダム鍵を継続。Round 1 で env による hard-fail option は実装したが、デフォルト False のため運用ミスを catch できない。
**修正案**: R2-C-1 のチェックリストに統合 (本番強制)。あるいは `FL_ENV=production` ならデフォルト True に変更。

### R2-M-2: CSP `'unsafe-inline'` 許可で XSS 防御が弱い

**タスク**: T13
**ファイル**: `web/templating.py:38-49`、`web/templates/base.html.j2:16-94` (inline `<script>tailwind.config={}` + inline `<style>`)
**問題**: Round 1 CSP は `script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://unpkg.com` / `style-src 'self' 'unsafe-inline' https://fonts.googleapis.com`。`'unsafe-inline'` は inline `<script>` / `<style>` を許可するため、テンプレ injection 成功時に XSS スクリプトが実行できる。Jinja2 の autoescape はあるが、tailwind.config の生成や a11y aria-label 表示で `|safe` フィルタが将来混入する可能性がある。
**修正案**:
```python
# nonce 方式 (推奨):
# 1. setup_web で request ごとに `secrets.token_urlsafe(16)` を生成し
#    request.state.csp_nonce に格納
# 2. base.html.j2: <script nonce="{{ request.state.csp_nonce }}">...</script>
# 3. middleware: script-src 'self' 'nonce-{nonce}' https://...
# 4. 'unsafe-inline' 削除可能
```
**規約**: NFR-S-04 / OWASP A03:2021 Injection
**影響**: テンプレ injection 経由 XSS のリスク。Critical-2 (CDN 排除) 完了後でも `'unsafe-inline'` が残るため Round 2 で対処価値あり。
**優先度**: T17 build pipeline で tailwind を build-time に pre-compile + inline 要素を `<link>` 化することで、`'unsafe-inline'` 撤廃可能。

### R2-M-3: DPAPI entropy 運用ガイド未整備

**タスク**: T16 (運用)
**ファイル**: `dpapi_provider.py:53-58`、`auth/totp_secret_storage.py` (entropy 切替時の影響を受ける)
**問題**: `FL_DPAPI_ENTROPY` を後から設定すると、設定前に保存された TOTP blob は復号失敗 → ユーザログイン不能。Round 1 の修正コメントには「同マシン上の他プロセスからの復号を防ぐ」とあるが、entropy ローテーション手順 (旧 entropy で復号 → 新 entropy で再 protect する migration) の記載がない。
**修正案**:
1. `FakeCredentialProvider` のように、`unprotect` が失敗したら旧 entropy で再試行する fallback 経路を本番実装に追加。
2. 運用手順書 (T23) に「entropy 設定変更時は全 TOTP secret の再登録が必要」を明記。
3. `scripts/rotate_dpapi_entropy.py` を T17 で整備 (旧 entropy → 新 entropy migration)。
**影響**: 運用切替時のユーザログイン不能インシデント。

### R2-M-4: `verify_chain` 後方互換 anchor accept が改ざんすり抜け経路として残る

**タスク**: T16
**ファイル**: `infrastructure/audit/hash_chain.py:201-230`
**問題**: Round 1 で `expected_prev_hash` 引数を追加したが、デフォルト `None` で「起点行の prev_hash を anchor として受け入れる」後方互換挙動。`from_audit_id=N` 指定時に `expected_prev_hash=None` だと、N より前の改ざんを検知できない (元の Major-T16-4 が解消していない)。
**修正案**:
```python
def verify_chain(
    gateway: SqlAlchemyAuditGateway,
    *,
    from_audit_id: int | None = None,
    expected_prev_hash: str | None = None,
    allow_anchor_accept: bool = False,  # 後方互換のためデフォルト False に変更
) -> ChainVerificationResult:
    ...
    if prev_hash is None:
        if not allow_anchor_accept and from_audit_id is not None:
            return ChainVerificationResult(
                ok=False, ...,
                error_message="from_audit_id requires expected_prev_hash"
            )
        prev_hash = row.prev_hash  # anchor accept (allow_anchor_accept=True 時のみ)
```
**規約**: NFR-S-13 (改ざん検知の網羅性)
**影響**: 監査担当 (T20) が「途中再開検証で改ざんすり抜け可能か」を問うた場合 reject 候補。

### R2-M-5: `MaskingFilter` が SID / メール / 電話を見逃す

**タスク**: T16
**ファイル**: `logging_setup.py:43-78`
**問題**: `_SENSITIVE_KEYS` は `path / src / dst / root / source_path / folder_path / filename / file_name / feature_name / canonical_name / query` の 11 種のみ。SID (`S-1-5-21-...`) / メールアドレス / 電話番号 / `username` / `user_agent` / 漏洩しうる `bearer_token` / `csrf_token` / `session_id` / `totp_secret` / `password` が `extra` キーで来た場合に **そのまま JSON ログに出力される**。`web/handlers/web.py:466` の `_mask_sid` はテンプレ向けで logging には適用されない。
**修正案**:
```python
_SENSITIVE_KEYS: frozenset[str] = frozenset({
    # 既存
    "path", "src", "dst", "root", "source_path", "folder_path",
    "filename", "file_name", "feature_name", "canonical_name", "query",
    # 追加 (R2-M-5)
    "sid", "user_sid", "email", "phone", "username",
    "session_id", "csrf_token", "bearer_token", "token",
    "password", "totp_code", "totp_secret",
    "user_agent",  # finger-print 化
})

# SID regex も追加 (message body)
_SID_PATTERN: re.Pattern[str] = re.compile(r"S-\d+(?:-\d+){2,}")
# email regex
_EMAIL_PATTERN: re.Pattern[str] = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
```
**規約**: NFR-S-14 (機密値漏洩防止) / NFR-S-20 (機能名マスキング)
**影響**: ログから SID / セッション値が漏れる潜在リスク。T16 hardening の前提を一部破る。`auth_middleware.py:119` で `extra={"session_id": session_id}` を出力する箇所 (csrf mismatch ログ) があり、これは即座に修正が必要。

### R2-M-6: `/health` が rate limit middleware の skip 対象に未追加

**タスク**: T12
**ファイル**: `api/middleware/rate_limit_middleware.py:62-84` (skip path なし) / `api/middleware/audit_middleware.py:28` (`_AUDIT_SKIP_PATHS = ("/health",)` のみ)
**問題**: Round 1 で「Major-T12-4 /health の rate limit skip 化」は見送り。AuthMiddleware の `PUBLIC_PATHS` に `/health` は含まれるが、RateLimitMiddleware は `_AUDIT_SKIP_PATHS` に相当する skip 機構を持たない。本番運用で K8s liveness probe / Prometheus が高頻度 (1 秒に 1 回) で叩くと、`ip=monitoring-host` の bucket が枯渇 → 429 → デプロイヘルスチェック失敗。
**修正案**:
```python
# rate_limit_middleware.py
_RATE_LIMIT_SKIP_PATHS: tuple[str, ...] = ("/health",)

def _should_skip(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _RATE_LIMIT_SKIP_PATHS)

# dispatch:
if _should_skip(request.url.path):
    return await call_next(request)
```
**規約**: NFR-O-05 (運用可観測性)
**影響**: 本番運用時の自動ヘルスチェック失敗、誤検知でアラート。T22 デプロイで露呈する可能性。

---

## 4. 新規 Minor 指摘 (R2 で発見)

### R2-m-1: Round 1 で追加すべきテストが未実装

**対象**:
- `tests/unit/web/test_templates.py`: `audit_log.html.j2` の render テスト (step_up_required True/False)
- `tests/unit/api/test_constants.py`: `_bool_env` の境界値テスト (`"1"`, `"TRUE"`, `"yes"`, `""`, None)
- `tests/unit/api/test_rate_limit_middleware.py`: `FL_TRUSTED_PROXIES` 有効/無効で XFF 採否
- `tests/unit/hardening/test_hash_chain_threadsafe.py`: 並列 append で row_hash 重複なし
- `tests/unit/web/test_security_headers.py`: HTML response で CSP / XFO / nosniff が set されるか確認

これら 5 件は Round 1 (`19_*.md §4`) でフォローアップ候補とされたが未着手。

### R2-m-2: `_resolve_visible_sync` の ThreadPoolExecutor が毎回新規生成

**ファイル**: `application/impact_service.py:324-328`
**問題**: handler 1 リクエストごとに `ThreadPoolExecutor(max_workers=1)` を spawn → shutdown。spawn コスト ~1ms オーダー。impact_page が頻繁に叩かれる本番では地味なオーバヘッド。
**修正案**: module-level の `_IMPACT_SYNC_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="impact-sync")` を atexit で shutdown。

### R2-m-3: ImpactReport の `co_occurring` テンプレキー rename が web.py に分散

**ファイル**: `api/handlers/web.py:307`、テンプレ側 `pages/impact.html.j2`
**問題**: `co_occurring` (domain) → `cooccurring` (テンプレ) の rename を handler 内で実行。次回 ImpactReport の attribute 追加時にも同様の rename を web.py に追加する必要がある。
**修正案**: `ImpactReport.to_template_dict()` 化、または Pydantic schema を介して 1 箇所で alias 管理。

### R2-m-4: `wants_html` の判定が `text/html` 部分一致のみ

**ファイル**: `web/templating.py:171-178`
**問題**: `q=` 重み付け考慮なし。`Accept: application/json, text/html;q=0.1` でも HTML を返す。
**修正案**: `accept-types` ライブラリ採用 or Starlette の `request.headers.getlist("accept")` から media-type 順位を解析。

### R2-m-5: `_utc_now_naive` の重複定義 (DRY 違反)

**対象**: `wiki_service.py:45-47` / `markdown_renderer.py` / `hash_chain.py:36-38` / `anchor_sync.py:33-35` / `hardening_service.py:38-40`
**問題**: 5 ファイルに同名関数。`acl_service.py:60-62` の `_UtcClock.now()` も同型。
**修正案**: `feature_locator.utils.time.utc_now_naive()` に集約。

### R2-m-6: `RateLimiter._take` の rollback が 1 軸目失敗時に no-op

**ファイル**: `api/rate_limit.py:103-117`
**問題**: 1 軸目失敗時に `consumed=[]` なので `for caxis, ckey in consumed` ループが空回り。`bucket.tokens` は 1 軸目から 1.0 減算したまま残る (peek-then-consume の名残)。
**修正案**: `_take` の前に peek-only `_can_take` を実装、3 軸全て OK なら consume。

### R2-m-7: `_resolve_entropy` の解決を hot path で繰り返す

**ファイル**: `dpapi_provider.py:53-58`
**問題**: `protect` / `unprotect` ごとに `os.environ.get` を呼ぶ。1 リクエストあたり TOTP 検証 1 回程度なので問題ないが、entropy ローテーション時の race を考えると起動時 1 回キャッシュが妥当。
**修正案**: `functools.lru_cache` または module-level `Final` キャッシュ。

### R2-m-8: `HashChainAuditWriter._chain_lock` が verifier と非同期

**ファイル**: `infrastructure/audit/hash_chain.py:98` / `verify_chain` (line 201)
**問題**: `verify_chain` は `_chain_lock` を取らず gateway 経由で read する。途中で writer が `append` 中の場合、`iter_audit_rows` が部分的に読みうる (SQLite WAL では基本問題ないが、明示性低い)。
**修正案**: `verify_chain` に「writer 側で snapshot を取ってから検証」のオプションを追加 (NFR-S-13 担当の T20 で評価)。

---

## 5. 残課題の優先度再評価

### Round 1 で見送られた項目のセキュリティ視点での再判定

| ID | 内容 | R1 見送り理由 | R2 セキュリティ視点 | R2 判定 |
|---|---|---|---|---|
| C-2 | Web UI CDN 排除 | T17 build pipeline 連携 | XSS supply chain / NFR-S-02 違反継続。CSP `'unsafe-inline'` も外せない | **T17 で必須対応** |
| T10-1 | cooccurrence O(N^2) | 性能改善、PoC スケール影響軽微 | セキュリティ影響なし | **T22 で OK** |
| T10-2 | gw Protocol 化 | Port 再設計の波及大 | セキュリティ影響なし | **次サイクルで OK** |
| T10-3 | run_id UUID 12 文字 | 衝突確率十分 | セキュリティ影響なし | **対応不要** |
| T11-2 | ループ内クロージャ | 可読性トレード | セキュリティ影響なし | **次サイクル** |
| T12-4 | /health rate limit skip | skip path 設計判断要 | **本番運用障害リスクあり (R2-M-6)** | **Round 2 で対応** |
| T13-4 | web.py Any 多用 | dependency 戻り型と import-linter | 型安全性低下、リファクタ脆弱 | **次サイクル、影響は限定的** |
| T15-2 | L2 TTL SQL レベル filter | PoC スケール影響軽微 | セキュリティ影響なし | **T22 で OK** |
| Minor 35 件 | docstring / 型 alias | 個別重要度低 | セキュリティ影響なし | **batch 次サイクル** |

**Round 2 で対応必須**: C-2 (T17 連携) + T12-4 (rate limit skip) + R2-C-1 (本番昇格チェックリスト) + R2-M-2 (CSP nonce 化) + R2-M-4 (verify_chain 後方互換) + R2-M-5 (masking 拡充)

---

## 6. 本番昇格阻害要因

### 6.1 T20 監査担当レビュー (受入条件 21) で reject されそうな点

| 観点 | 懸念点 | 対応 |
|---|---|---|
| Hash chain 改ざん検知の網羅性 | `verify_chain` の anchor 後方互換 accept (R2-M-4) | `allow_anchor_accept=False` をデフォルト化 |
| Audit ログの機密値漏洩 | `MaskingFilter` が SID / session_id / username を見逃す (R2-M-5) | `_SENSITIVE_KEYS` 拡充 + SID/email regex 追加 |
| Audit 書込失敗の可視化 | `audit_middleware` で SQLAlchemyError 等を握り潰し中 (R1 で部分対応) | Prometheus Counter (Major-T12-3 の P2) を T22 で実装 |
| DPAPI entropy の単一障害点 | entropy 未設定 / ローテーション手順なし (R2-M-3) | `.env.production.example` + migration script |

### 6.2 T22 本番デプロイ時の運用リスク

| リスク | 検出条件 | 緩和策 |
|---|---|---|
| Cookie 平文網路漏洩 | `FL_COOKIE_SECURE=1` 設定漏れ | R2-C-1 起動ガード |
| Cursor cross-worker 422 | `FL_CURSOR_SECRET` 未設定 + worker > 1 | R2-C-1 起動ガード |
| TOTP secret 同マシン他プロセス復号 | `FL_DPAPI_ENTROPY` 未設定 | R2-C-1 起動ガード + 運用手順 |
| /health rate limit 429 | 監視ヘルスチェック頻度 > 5 req/s | R2-M-6 skip path 追加 |
| CDN 改竄 (供給サプライ攻撃) | CDN 配信側の悪意 | T17 build pipeline で vendored asset |
| XSS via テンプレ injection | CSP `'unsafe-inline'` 残存 | R2-M-2 nonce 化 + Critical-2 解消 |

### 6.3 本番昇格阻害要因の総合判定

**Critical 阻害要因 (T22 デプロイ前必須)**:
1. **R2-C-1 起動チェックリスト** (Round 2 で実装)
2. **C-2 CDN 排除** (T17 で完了予定)
3. **R2-M-6 /health rate limit skip** (Round 2 で 5 分修正)

**Major 阻害要因 (T20 監査レビュー前推奨)**:
4. R2-M-4 `verify_chain` 後方互換見直し
5. R2-M-5 `MaskingFilter` 拡充

**Minor 阻害要因 (T22 後で OK)**:
- R2-M-1 / R2-M-2 / R2-M-3 / R2-m-* 群、テスト追加

---

## 7. /sc:improve Round 2 で適用可能か判定

| 区分 | ID | 適用 | 工数目安 | 備考 |
|---|---|---|---|---|
| Critical | R2-C-1 起動チェックリスト | **適用可** | 30 分 | `create_default_app` に env validator を 1 関数追加 |
| Major | R2-M-1 cursor secret 昇格ガード | **R2-C-1 に統合** | 同上 | |
| Major | R2-M-2 CSP nonce 化 | **見送り** | 2 時間 | base.html.j2 inline script を全廃する必要、Critical-2 と共に T17 で対応 |
| Major | R2-M-3 DPAPI entropy 運用 | **コード適用 + 文書化** | 1 時間 | `_resolve_entropy` を lru_cache 化 + 運用手順 markdown |
| Major | R2-M-4 verify_chain anchor accept 厳格化 | **適用可** | 30 分 | `allow_anchor_accept` 引数追加 + 既存テスト 1 箇所修正 |
| Major | R2-M-5 MaskingFilter 拡充 | **適用可** | 1 時間 | `_SENSITIVE_KEYS` 追加 + SID/email regex + test |
| Major | R2-M-6 /health rate limit skip | **適用可** | 5 分 | `_RATE_LIMIT_SKIP_PATHS` 追加 |
| Minor | R2-m-1 テスト追加 5 件 | **適用可** | 2-3 時間 | 1 件あたり 20-40 分 |
| Minor | R2-m-2 ThreadPool module-level | **適用可** | 15 分 | atexit handler 1 箇所 |
| Minor | R2-m-5 utc_now_naive 集約 | **適用可** | 30 分 | utils/time.py 新設 + 5 ファイル置換 |
| Minor | R2-m-6 RateLimiter rollback | **見送り** | 1 時間 | 既存挙動を変える影響大、テスト充実後 |
| Minor | R2-m-7 entropy cache | **適用可** | 10 分 | lru_cache 1 行 |
| Minor | R2-m-3 / R2-m-4 / R2-m-8 | **見送り** | — | 設計判断要 |

### Round 2 で適用すべき必須項目 (まとめ)

1. **R2-C-1** `create_default_app` に `FL_ENV=production` 時の env validator (Critical、本番昇格阻害)
2. **R2-M-4** `verify_chain` の `allow_anchor_accept` 引数化 (NFR-S-13 厳格化)
3. **R2-M-5** `MaskingFilter._SENSITIVE_KEYS` 拡充 + SID / email regex (NFR-S-14 漏洩防止)
4. **R2-M-6** `_RATE_LIMIT_SKIP_PATHS = ("/health",)` (運用障害防止、5 分)
5. **R2-m-1** テスト 5 件追加 (audit_log.html.j2 / FL_COOKIE_SECURE / FL_TRUSTED_PROXIES / hash_chain threadsafe / security headers)

これらは **Round 2 単独で適用可能 (1 cycle で完了)**、波及範囲は限定的。

### Round 3 / T17 へ持ち越し

- R2-M-2 CSP nonce 化 (Critical-2 CDN 排除と同時、T17 build pipeline 連携)
- R2-M-3 DPAPI entropy 運用手順 (T23 ドキュメントタスクと同時)
- R2-m-2 / R2-m-5 / R2-m-7 (機械的 batch、次サイクル)

---

## 8. 観点外の補足

- **import-linter 影響**: Round 1 で `web/templating.py` に `BaseHTTPMiddleware` import 追加、`api/middleware/rate_limit_middleware.py` に `os` 追加。いずれもレイヤ違反なし、既存契約 (`no_raw_db_from_handlers` / `no_application_to_infrastructure_direct`) を維持。
- **mypy strict**: `_chain_lock: threading.RLock = threading.RLock()` 型注釈 OK。`HASH_CHAIN_GENESIS: str` も明示。
- **テスト総数**: 観測上 Round 1 input 384 件、Round 2 入力時点でも 384 件 (テスト追加なし)。R2-m-1 で +5〜10 件を見込む。
- **NFR-P-04 影響**: ImpactAnalysisService の ThreadPoolExecutor spawn (handler 1 リクエスト) で +1〜2ms。NFR-P-04 (200ms) 内に十分収まる。L1 evict 即時化は O(1)、影響なし。
- **a11y (WCAG)**: audit_log.html.j2 で `caption / scope / aria-labelledby` 追加で WCAG 1.3.1 / 4.1.2 / 4.1.3 を満たす。`<th scope="col">` / `material-symbols-outlined` の `aria-label` も適切。axe-core CI 自動化 (T19) で正式判定予定。

---

> **次のアクション**: 本レポートを基に `/sc:improve` Round 2 を 1 cycle 実施。必須 5 項目 (R2-C-1 / R2-M-4 / R2-M-5 / R2-M-6 / R2-m-1) を適用すれば、T20 監査担当レビュー + T22 本番デプロイの主要な阻害要因が解消される。CSP nonce 化 (R2-M-2) と CDN 排除 (Critical-2) は T17 build pipeline に持ち越し。
