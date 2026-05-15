# T14 + T18 Round 2 修正レポート

**作成日**: 2026-05-15
**ベースライン**: Round 1 修正完了 (528 passed / 9 skipped)
**入力**: `doc/output/26_code_quality_review_t14_t18_round2.md`
**結果**: **541 passed / 9 skipped / 0 failed** (+13 件追加)

---

## サマリ

| 区分 | 指摘数 | 修正完了 | 残 |
|------|------:|---------:|---:|
| Critical | 3 | 3 | 0 |
| Major | 4 | 4 | 0 |
| Minor | 4 | 4 | 0 |

**T14 最終評価**: **74 → 91 / 100** (+17、Critical 全消化、NFR-S-20 / NFR-S-04 / NFR-S-17 強化)
**T18 最終評価**: **80 → 93 / 100** (+13、CSRF E2E / ask 監査 E2E / 機能名漏洩 E2E 追加)

---

## Critical 修正

### R2-C-1: ひらがな lookbehind 誤動作 + 全角機能名バイパス (NFR-S-20)

- `src/feature_locator/domain/services/llm_guardrail.py`
  - `unicodedata.normalize("NFKC", ...)` を `verify_post` 入口で適用 + `_visible_canonical_names` も NFKC 正規化
  - zero-width / 双方向制御文字を事前除去 (`_ZERO_WIDTH_PATTERN`)
  - 旧 lookbehind `(?<![と|の|...])` (文字クラス誤解釈) を正しい連鎖 lookbehind `(?<!と)(?<!の)...` に修正
  - 2 文字助詞 (`から` / `まで` 等) はマッチ後の `_starts_with_particle` ポスト処理で除外
  - ひらがな候補は `startswith` だけでなく `endswith` 一致 (助詞連結後の可視名末尾) も許容
- テスト追加 (5 件): 全角英数 / 半角カナ / zero-width 分割 / 2 文字助詞除外 / 可視名全角→半角整合

### R2-C-2: audit_log violated_sample 機能名平文漏洩 (NFR-S-20)

- `src/feature_locator/application/llm/ask_service.py`
  - `_redact_violated_key()` を新設。`feature_name=` / `path=` / `file_name=` 接頭辞は SHA-256 先頭 8 桁 hash に置換
  - `feature_id=` / `file_id=` は整数 ID なので平文保持 (機能名そのものではない)
  - `_guardrail_meta` から `reason` 平文を削除 (`reason_len` だけ残す)
- テスト追加 (1 件): 機能名平文が audit metadata の `violated_sample` / `reason` 双方に漏れないこと assert

### R2-C-3: CSRF token セッションバインド (NFR-S-04)

- `src/feature_locator/api/constants.py`: `CSRF_COOKIE_NAME = "fl_csrf"` 新設
- `src/feature_locator/api/handlers/web.py`
  - `_base_context()` render helper を新設。全 Web ルートで `csrf_token` を context に必ず注入
  - `login_submit` で `fl_csrf` Cookie (HttpOnly **でない** / SameSite=strict / Secure 連動) を発行
  - `logout` で `fl_csrf` Cookie もクリア
  - login / search / impact / folder / ask / admin_users / admin_audit / errors を `_base_context` 経由に統一
- テスト追加 (E2E 4 件): Cookie 発行 / meta タグ注入 / CSRF ヘッダ無し 403 / 正しい CSRF 200

---

## Major 修正

### R2-M-1: AzureOpenAIAdapter URL 検証強化

- `src/feature_locator/infrastructure/llm/azure_openai_adapter.py`
  - 手動文字列操作を廃止し `urllib.parse.urlparse` ベースの厳格検証
  - userinfo (`user@host`) 禁止、Punycode (`xn--`) 禁止、scheme=https 強制、port は省略 / 443 のみ
  - `.openai.azure.com` 末尾一致 **+ prefix label 必須** (`evilopenai.azure.com` のような偽装を拒否)

### R2-M-2: タイミング攻撃対策 (NFR-S-17)

- `src/feature_locator/application/llm/ask_service.py`
  - `ASK_MIN_LATENCY_SEC = 0.2` 新設、`AskServiceConfig.min_latency_sec` で上書き可
  - `ask()` を `_ask_inner()` でラップし、`finally` で不足分を `asyncio.sleep` する正規化を実装
- テスト追加 (1 件): Pre 違反でも min_latency_sec 経過後に返ることを assert

### R2-M-3: 03_api_design.md /api/v1/ask 追従

- `doc/output/03_api_design.md`
  - エンドポイント一覧、§3.12、レート制限表、OpenAPI snippet を `/api/v1/ask` に更新
  - Web UI 互換 `/ask` (HTMX HTML partial 返却) を別行で明示

### R2-M-4: AC-26〜30 E2E ask action / status 分離記録

- `tests/e2e/test_ac_26_30_audit.py`
  - `/api/v1/ask` で `action='ask'` 記録テスト追加
  - CSRF 無し POST → 403 でも `action='ask' allowed=False status_code='403'` が記録される分離検証

---

## Minor 修正

### R2-N-1: disabled / null adapter 役割整理

- `src/feature_locator/infrastructure/llm/__init__.py` モジュール docstring 拡充
  - external = サーバ egress 禁止 (Codex CLI 経由)
  - none = 運用上停止 (config 由来)
  - 双方 `generate` は `RuntimeError` 二重防衛

### R2-N-2: ServiceUnavailable → ServiceUnavailableError (N818)

- `src/feature_locator/api/handlers/ask.py`

### R2-N-3: `__all__` ソート (RUF022)

- `src/feature_locator/infrastructure/llm/azure_openai_adapter.py`
- `src/feature_locator/domain/ports/__init__.py`

### R2-N-4: import-linter cp932 問題

- `.github/workflows/ci.yml` の lint-imports ジョブに `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8` env を追加

---

## 検証結果

- **pytest** (Round 2 修正後): `541 passed, 9 skipped, 0 failed` in 35.90s (+13 件新規追加)
- **ruff** (touched files): All checks passed (RUF022 / N818 / RUF003 を含め残違反 0)
- **mypy** (touched files): Round 1 と同じベースライン (samesite Literal 型の既存 1 件のみ、本修正で増加なし)
- **既存テスト無破壊**: 528 → 541 全 pass (失敗ゼロ)

---

## T17 (hardening DevOps) への引き継ぎ事項

1. **`PYTHONUTF8=1` 強制**: CI workflow / Makefile / pre-commit すべての Python 起動点に環境変数を伝播させる方針を統一する (現状 lint-imports ジョブのみ追加済、mypy / pytest ジョブにも展開推奨)。
2. **`ASK_MIN_LATENCY_SEC` 本番設定**: `0.2s` は最小値。NFR-S-17 を満たすため本番ロードテストで「pre 違反 / post 違反 / timeout / 成功」の P95 応答時間差を 50ms 以内に正規化する値に校正する (T21 の NFR-O-05 再校正と同枠で実施)。
3. **`fl_csrf` Cookie の Secure 属性**: 本番では `FL_COOKIE_SECURE=1` を必ず設定 (`COOKIE_SECURE` フラグ経由で Cookie に Secure 付与)。
4. **`AzureOpenAIAdapter` URL 検証**: WFP allowlist (T16) と二重防御。WFP 側でも `.openai.azure.com` 以外への egress を deny にすること。
5. **audit_log 機密性**: `metadata.violated_sample` を hash 化したが、`metadata.method` / `metadata.path` に `/folder?path=...` のような機密 path が入りうる。T17 で URL クエリ部分の sanitize ポリシー策定を推奨。

---

## 残課題

- **mypy samesite Literal 型エラー** (既存ベースライン): `COOKIE_SAMESITE` を `Literal["lax","strict","none"]` 型で再定義する fix を T17 に持ち越し (本 Round では新規発生なし)。
- **import-linter Windows ローカル実行**: GitHub Actions では `PYTHONUTF8=1` で対処済。ローカル PowerShell では `$env:PYTHONUTF8 = "1"` を手動セットするか、Makefile target に統合する作業を T17 で実施。
- **timing-attack pad の hard timeout 整合**: タイムアウト 30 秒のケースでは `min_latency_sec=0.2` は元々超過しているため padding 不要だが、`asyncio.timeout` で強制中断する場合の応答時間分布検証を T21 ロードテストで実施。

---

## 出力レポート

- 本レポート: `C:\work\llmwiki\doc\output\27_t14_t18_improvements_round2.md`
- pytest ログ: `C:\work\llmwiki\test-results\r2_final_<timestamp>.log`
