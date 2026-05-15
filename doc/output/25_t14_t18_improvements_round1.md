# T14 + T18 Round 1 DR 修正レポート

**作成日**: 2026-05-15
**対象レポート**: `doc/output/24_code_quality_review_t14_t18_round1.md`
**対象コミット ベース**: ebb904c (T14 + T18 完了時点)

---

## サマリ

| 区分 | 指摘件数 | 適用 | 見送り |
|------|----------|------|--------|
| Critical | 4 | 4 | 0 |
| Major | 7 | 7 | 0 |
| Minor | 5 | 5 | 0 |
| 合計 | 16 | 16 | 0 |

- pytest: **528 passed / 9 skipped / 0 failed** (baseline 521 から +7 件、新規テスト追加分)
- ruff: 修正範囲内で新規違反なし (2 件は既存指摘 N818/RUF022、本 PR と無関係)
- mypy: 修正範囲内で 0 件 (utf-8 強制、`Success: no issues found in 13 source files`)
- import-linter: 既存 config 問題により直接実行不可。新規 import 経路 (`acl_service` → `acl_repo` は既存ゲートウェイ経由) で契約違反なし

---

## Critical 修正の要点

### C-1 AskService Pre 検証の有効化

**問題**: `visible_feature_ids` を `structured_results` 由来で構築しており、`verify_pre` が常に ok を返すトートロジー状態だった。

**修正**:
- `feature_locator.application.acl_service.AclQueryService` に `get_visible_feature_ids(sid)` を新設。`feature_acls` (積集合派生) を一次ソース、空時は `visible_file_ids` → `feature_mentions` JOIN による派生を二次ソースとする (Fail Closed)。
- 新規 gateway メソッド `SqlAlchemyAclGateway.get_feature_ids_for_file_ids` + raw repo `acl_repo.get_feature_ids_for_file_ids` を追加 (bind param による IN 句、SQL Injection 不可)。
- `AskService._resolve_visible_feature_ids` で取得 → `LlmRequest.visible_feature_ids` に渡す。`_collect_visible_feature_ids` (トートロジー関数) は削除。
- 単体テスト `test_ask_pre_violation_blocks_llm_call` を、`visible_features={1}` / `hits=[feature_id=99]` の独立シナリオに再構築し、status=validation_failed + 監査 pre_failed + LLM 非呼出 + sources=() の 4 条件を断言。

### C-2 ルート競合 + HTMX CSRF

**修正**:
- API JSON 経路を `POST /api/v1/ask` に分離 (`API_ASK_PATH` 定数化)。Web UI HTMX Form POST `/ask` (handlers/web.py) と URL 衝突しないように分割。`audit_middleware._classify_action` も `/api/v1/ask` を `ask` と認識するよう拡張。
- `base.html.j2` に `<meta name="csrf-token">` + `htmx:configRequest` リスナで全 HTMX リクエストに `X-CSRF-Token` を自動付与する仕組みを実装。
- `tests/integration/test_ask_e2e.py` / `tests/e2e/test_ac_21_25_llm.py` を新 path に更新。

### C-3 AC-23 真の Pre 違反シナリオ

**修正**:
- `test_ac_23_llm_pre_condition_violation_returns_422` を新規追加。`feature_acls` に alice の `feature_id=10` のみを登録し、`feature_mentions` に `feature_id=99` (機密機能) を file_id=10 で紐づける。SearchService が hit を返すが、`get_visible_feature_ids` の独立クエリで 99 が除外されることで Pre 違反 → 422 を確認。`fake_llm.call_count == 0` も併せて検証。
- 旧 `test_ac_23_llm_unauthenticated_returns_401` は補足テストとして残置。
- `doc/output/22_acceptance_criteria_matrix.md` AC-23 / AC-25 行を新テスト関数名に更新。

### C-4 verify_post regex 強化

**修正**:
- `_FEATURE_NAME_PATTERN` のサフィックスに `サービス` / `モジュール` / `コンポーネント` を追加。
- ひらがな主体機能名を取り逃さないため、専用 `_HIRAGANA_FEATURE_PATTERN` を追加 (prefix 2 文字以上、`と / の / は / を / が / に / で / から / まで` を negative lookbehind で除外し、連結文 `…と売上…` の助詞絡みを安全に切り出す)。
- 部分一致を「prefix 一致 + 最小長 3 文字 (`_MIN_PARTIAL_MATCH_LEN`)」に限定し、短い canonical_name (例 `在`) による偽陰性を排除。
- path 比較は `\\` / `/` 区切りを正規化して照合。
- ガードレールテストにひらがな / 英数字 / 短 canonical_name / Windows-POSIX 混在の 5 ケースを追加。

---

## Major 修正の要点

| ID | 修正 |
|----|------|
| M-1 | `DisabledLlmAdapter` を新設し `LlmMode.NONE` を返す。`_build_llm_adapter` で `mode=none` 分岐を有効化。 |
| M-2 | `app._build_ask_services` のフォールバック値 `30 / 20` を撤廃し `AskServiceConfig()` 既定をそのまま渡す。 |
| M-3 | `_FakeLlmAdapter` に `call_count` / `raise_timeout` を追加。`test_ac_25_llm_timeout_does_not_retry` を新規追加し `call_count == 1` を断言。 |
| M-4 | `AskService.ask` の `validation_failed` 戻り値で `sources=()` に変更。docstring/コメントで「外部出力禁止」と明示。 |
| M-5 | `_resolve_endpoint_from_env` がポート付き host (`...:443`) を suffix 検証前に切り落とすよう修正。 |
| M-6 | 旧 `test_ask_pre_violation_blocks_llm_call` を C-1 に合わせた真の Pre 違反シナリオに書き換え。 |
| M-7 | `_safe_error_message` で `api-key=…` / `Bearer …` / 32+ hex を伏字化し、TimeoutError / RuntimeError ログ + 監査メタ書込で利用。`re.Pattern` をモジュール定数として保持。 |

---

## Minor 修正の要点

| ID | 修正 |
|----|------|
| N-1 | `tools/ask.py` が `logging.basicConfig(format='{...}')` 手書きを廃止し `feature_locator.logging_setup.configure_logging` を呼ぶ。 |
| N-2 | `LlmGuardrailResult.violated_keys` を `field(default_factory=tuple)` → `()` 直接デフォルトに変更。 |
| N-3 | `templating.py` docstring で `autoescape` が Jinja2 既定有効である旨を再確認 (変更なしの文書化判定)。 |
| N-4 | `E2EContext` を `frozen=True` から通常 dataclass に変更、`admin_totp_secret` を公式フィールド化。`object.__setattr__` のハック削除。 |
| N-5 | `test_ac_24_llm_post_violation_returns_422` の漏洩チェックを `if body.get('detail'):` ガードなしで `violated` / `売上管理` / `請求書発行機能` を含まないことを無条件断言。 |

---

## 主な修正コード差分 (top 3)

1. **`src/feature_locator/application/acl_service.py`**: `AclQueryService.get_visible_feature_ids` の新設。`feature_acls` → file 派生 のフォールバックで独立データソースを保証 (C-1)。
2. **`src/feature_locator/api/handlers/ask.py`**: `API_ASK_PATH = "/api/v1/ask"` 分離 (C-2) + 旧 `/ask` POST を web 用 (HTMX Form) と非衝突化。`audit_middleware` の action 分類拡張。
3. **`src/feature_locator/domain/services/llm_guardrail.py`**: regex 2 系統 (`_FEATURE_NAME_PATTERN` + `_HIRAGANA_FEATURE_PATTERN`)、部分一致を prefix + 3 文字以上に厳格化、path 区切り正規化 (C-4)。

副次的な大きい差分:
- `src/feature_locator/application/llm/ask_service.py`: `_safe_error_message` (M-7) / `_resolve_visible_feature_ids` (C-1) / `validation_failed` 時 `sources=()` (M-4) / 不要 `Iterable` import 削除。
- `src/feature_locator/infrastructure/llm/disabled_llm_adapter.py`: 新規ファイル (M-1)。
- `tests/e2e/test_ac_21_25_llm.py`: 4 テスト関数追加・置換 (C-3 / M-3 / N-5)。
- `tests/unit/llm/test_llm_guardrail.py`: ひらがな / 英数字 / 短 name / Windows-POSIX path 正規化の 5 ケース追加。

---

## 既存テスト無破壊性

- 修正前 baseline: 521 passed (T18 完了時点)。
- 修正後実測: **528 passed / 9 skipped / 0 failed**。
- 差分 +7 件はすべて Round 1 修正で追加した新規テスト:
  - guardrail unit +5 (ひらがな / 英数字 / 短 canonical_name 部分一致防御 / suffix 拡張通過 / path 区切り正規化)
  - ask_service unit +0 (置換)
  - e2e ac_21_25 llm +2 (`test_ac_23_llm_pre_condition_violation_returns_422` / `test_ac_25_llm_timeout_does_not_retry`)
- 既存 521 件の失敗は 1 件もない。skipped 件数 / 内訳とも baseline と同一。

---

## 適用しなかった指摘とその理由

なし。Critical 4 / Major 7 / Minor 5 件すべて適用。

---

## Round 2 DR (次段) に引き継ぐべき残課題

1. **HTMX CSRF token の実セッションバインド**: `base.html.j2` の `<meta name="csrf-token">` は現状 `default('')` 空文字フォールバック。本番 HTMX submit を 200 で通すには、認証済セッションから `csrf_token` を Web ハンドラの context にセットする実装が必要 (auth/handlers + `_render_*` 周辺)。本 PR では meta + JS 配線まで実装し、エンドツーエンドの埋め込みは Round 2 に委ねる。
2. **`feature_acls` テーブルの本番運用での生成**: `AclQueryService.get_visible_feature_ids` は `feature_acls` 優先 + ファイル派生フォールバック方式。現状テストでは派生フォールバックが主に動作している。本番運用では FR-17 の積集合派生で `feature_acls` を populate するバッチ ([Round 1 既存仕様] T15 関連) を確実に走らせる必要がある。
3. **API design doc (03_api_design.md) のパス更新**: API JSON 経路を `/api/v1/ask` に変更したが、`doc/output/03_api_design.md` 内の `/ask` 表記は未追従。Round 2 で OpenAPI 仕様まで含めて整合させる。
4. **既存 ruff 違反 2 件 (`ServiceUnavailable` の N818 / `azure_openai_adapter.__all__` の RUF022)**: 本 PR スコープ外の既存指摘だが、Round 2 で別途解消すべき (1 行修正で済む)。
5. **import-linter CLI の cp932 デコード問題**: Windows 環境で `lint-imports` が cp932 エラーになる。pyproject の `[tool.importlinter]` に `include_external_packages = true` 設定の検討 + Windows でも UTF-8 で読める設定見直しが Round 2 のインフラタスクとして残る。
6. **AC-25 タイムアウト時の HTTP ステータス**: 現状 `RuntimeError` 経路で 500 を返している。API design doc では `pre_condition_failed` の応答時間サイドチャネル抑制が明記されているため、timeout / generic error の応答時間正規化を Round 2 で測定 + 必要に応じて DummyDelay 連携を検討。

---

## 出力先

- 本レポート: `C:\work\llmwiki\doc\output\25_t14_t18_improvements_round1.md`
- pytest 結果ログ: `C:\work\llmwiki\test-results\round1_full_*.log` (528 passed)
