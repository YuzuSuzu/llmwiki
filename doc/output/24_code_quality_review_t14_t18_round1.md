# T14 + T18 Code Quality Review Round 1

**作成日**: 2026-05-15  
**対象コミット**: ebb904c (T14 + T18 完了時点)  
**レビュー担当**: DR Round 1  

---

## サマリ

| 区分 | 件数 |
|------|------|
| Critical | 4 件 |
| Major | 7 件 |
| Minor | 5 件 |

**総評価点**  
- T14: **62 / 100**  
- T18: **74 / 100**  

---

## Critical 指摘

### C-1: AC-05b Pre-condition 検証がトートロジーで機能しない

- **対象ファイル**: 
- **観点**: A セキュリティ / B アーキテクチャ
- **問題**:  
   を  で構築しているため、
   は  に含まれる  と
  **完全に同一の集合**になる。 は常に  を返す。
  ACL から取得した  は  検証に使われるが、
   が  フィールドを含まないためこちらも常に通過する。
  結果として **Pre-condition 検証は実質的に無効化されている**。

  

- **影響**: AC-05b Pre-condition 違反の検出が完全に機能しない。不可視 feature が
  hits に混入した場合も LLM に送信される。NFR-S-20 の 1 次防衛線が崩壊している。
- **推奨修正**: ACL の  から feature の可視集合を別途構築するか、
   に  を含め Pre 検証で照合する。

---

### C-2: Web UI の POST /ask が API JSON エンドポイントに隠蔽されHTMX動作不全 + CSRF 設定漏れ

- **対象ファイル**: `src/feature_locator/api/app.py:233-236` /  
  `src/feature_locator/api/handlers/ask.py:78` /  
  `src/feature_locator/api/handlers/web.py:396`
- **観点**: A セキュリティ / C コード品質
- **問題**:  
  `ask_handler.router` (POST /ask, JSON body) が `setup_web(app)` より先に登録される。
  FastAPI は同一パス・メソッドで最初にマッチしたルートを使うため、HTMX Form POST が
  api/handlers/ask.py の JSON エンドポイントにルーティングされ 422 になる。
  `api/handlers/web.py:396` の POST /ask は到達不能 (dead route)。

  さらに HTMX が `X-CSRF-Token` ヘッダを送る設定 (`hx-headers`) が
  `base.html.j2` / `ask.html.j2` に存在しない。
  AuthMiddleware の CSRF 検証で 403 になる (NFR-S-04 違反)。
  E2E テストは `headers={"X-CSRF-Token": csrf_token}` を明示渡しするため検出されていない。

- **影響**: ブラウザからの LLM Ask 機能が完全に動作しない。CSRF 設定漏れは NFR-S-04 違反。
- **推奨修正**:  
  1. Web UI の ask を `/ui/ask` 等の別パスに分離する (ルート競合解消)。  
  2. `base.html.j2` に HTMX グローバル CSRF ヘッダを追加する。

---

### C-3: AC-23 が Pre-condition 違反を検証していない (マトリクス不整合)

- **対象ファイル**: `tests/e2e/test_ac_21_25_llm.py:229-236` /  
  `doc/output/22_acceptance_criteria_matrix.md:45`
- **観点**: A セキュリティ / D テストカバレッジ / E AC-38 突き合わせ
- **問題**:  
  マトリクスの AC-23 は「LLM Pre-condition 違反 (visible 外 feature が context に含まれた場合)」
  と定義されているが、対応テスト `test_ac_23_llm_unauthenticated_returns_401` は
  匿名アクセスの 401 確認にすぎない。Pre-condition 違反シナリオは E2E では一切テストされていない。
  C-1 の問題で Pre 検証自体が機能しないため、真の意味での AC-23 テストが存在しない。

- **影響**: AC-05b の Pre-condition 防衛が未検証のまま「Pass」と報告されている。
  監査上の虚偽報告に相当し、本番環境での ACL 越境を見逃すリスクがある。
- **推奨修正**: C-1 修正後に、不可視 feature が混入した場合に /ask が 422 を返すシナリオで
  test_ac_23 を書き直す。マトリクスも更新する。

---

### C-4: verify_post の visible_names 部分一致に偽陰性リスク / ひらがな機能名が検出不能

- **対象ファイル**: `src/feature_locator/domain/services/llm_guardrail.py:193-195`
- **観点**: A セキュリティ / NFR-S-20
- **問題**:  
  `any(name and name in candidate_full for name in visible_names)` は
  visible_names に短い文字列 (例: "在", "Or") が含まれると、
  無関係な機能名候補 (例: "在庫管理機能", "OrderAPI") が誤通過する偽陰性を引き起こす。

  また `_FEATURE_NAME_PATTERN` はひらがなを含まないため、
  ひらがな主体の機能名 (例: "ちゅうもん処理") は Post 違反と判定されない。
  テストにひらがな・全角半角機能名のカバレッジがない。

- **影響**: 短い canonical_name が可視に存在する場合、不可視機能名がすり抜ける (NFR-S-20 違反)。
- **推奨修正**:  
  1. 部分一致を完全一致または十分長い prefix 一致 (len >= 3) に限定する。  
  2. `_FEATURE_NAME_PATTERN` にひらがなを追加する。  
  3. テストに英数字機能名 / ひらがな機能名 / 全角半角混在のカバレッジを追加する。

---

## Major 指摘

### M-1: none モードで NullLlmAdapter (mode=EXTERNAL) が使われ mode=NONE 分岐が dead code

- **対象ファイル**: `src/feature_locator/api/app.py:96-97` /  
  `src/feature_locator/application/llm/ask_service.py:158-160`
- **観点**: C コード品質 / B アーキテクチャ
- **問題**: `_build_llm_adapter` が `mode != "embedded"` に対して `NullLlmAdapter()` を返す。
  `NullLlmAdapter.mode` は常に `LlmMode.EXTERNAL` を返すため、
  `AskService.ask` の `mode == LlmMode.NONE` 分岐は dead code になっている。
  `mode=none` 設定時に "external mode: use Codex CLI" という誤メッセージが出る。
- **推奨修正**: `DisabledLlmAdapter` を別途作成するか、
  `NullLlmAdapter` がコンストラクタで mode を受け取れるようにする。

---

### M-2: app.py のフォールバック時にマジックナンバー 30, 20 をハードコード

- **対象ファイル**: `src/feature_locator/api/app.py:122-123`
- **観点**: C コード品質
- **問題**: `llm_cfg` が None のフォールバックで `30`・`20` をハードコードしているが、
  `ask_service.py` に `LLM_TIMEOUT_SEC = 30` / `LLM_MAX_SEARCH_CONTEXT = 20` 定数がある。
  すでに同ファイルから `AskServiceConfig` をインポートしているため定数も参照可能。
- **推奨修正**: `LLM_TIMEOUT_SEC` / `LLM_MAX_SEARCH_CONTEXT` をインポートして参照する。

---

### M-3: AC-25 タイムアウト + リトライ非発生の E2E 検証が代替テストに留まる

- **対象ファイル**: `tests/e2e/test_ac_21_25_llm.py:240-263`
- **観点**: D テストカバレッジ
- **問題**: AC-25 テストは「監査ログに ask が記録される」の代替検証になっており、
  タイムアウト後に 2 回目の `generate` 呼出が発生しないことを呼出カウンターで検証していない。
- **推奨修正**: `FakeLlmAdapter` に `call_count: int = 0` を追加し、
  タイムアウト時に 1 回だけ呼ばれることを単体テストで断言する。

---

### M-4: AskReport.sources が Post/Pre 違反時も canonical_name を含み呼び出し側の誤用リスク

- **対象ファイル**: `src/feature_locator/application/llm/ask_service.py:202-206, 254-258`
- **観点**: A セキュリティ / AC-05b
- **問題**: 違反時の `AskReport` が `sources=structured` (canonical_name 含む) を持つ。
  API ハンドラは raise するため現状は外部に出ないが、将来の誤用・CLI 経由での露出リスクがある。
- **推奨修正**: 違反時は `sources=()` で返し、
  docstring で「validation_failed 時の sources を外部出力に使うことを禁止」と明記する。

---

### M-5: ポート番号付き endpoint が allowlist で誤拒否される

- **対象ファイル**: `src/feature_locator/infrastructure/llm/azure_openai_adapter.py:71`
- **観点**: C コード品質
- **問題**: `host = endpoint.removeprefix("https://").split("/", 1)[0].lower()` は
  ポート付きの場合 `tenant.openai.azure.com:443` となり
  `.openai.azure.com` suffix 検証が False になって起動失敗する。
  セキュリティ上の問題はないが運用上の障害になりうる。
- **推奨修正**: `host = host.split(":")[0]` でポートを除去してから suffix 検証する。

---

### M-6: test_ask_pre_violation_blocks_llm_call がテスト名と逆の結果を期待する

- **対象ファイル**: `tests/unit/llm/test_ask_service.py:181-228`
- **観点**: D テストカバレッジ
- **問題**: 関数名は「Pre 違反で validation_failed」を主張するが、
  コメントに「pre 違反を起こせない」「ok=True を期待」と明記されており矛盾している。
  品質ゲートとして機能しない。
- **推奨修正**: C-1 修正後に実際の Pre 違反シナリオで作り直すか、
  テスト名を `test_ask_search_result_passes_pre_when_acl_consistent` に変更する。

---

### M-7: app.py の _build_ask_services が AskServiceConfig デフォルト値の知識を重複保持

- **対象ファイル**: `src/feature_locator/api/app.py:112-131`
- **観点**: C コード品質 / B アーキテクチャ (SRP)
- **問題**: `llm_cfg is None` のフォールバックで `AskServiceConfig(timeout_sec=30, max_search_context=20)`
  を内部構成するが、これは `AskServiceConfig` デフォルト値と重複している。
- **推奨修正**: `llm_cfg is None` のときは `AskServiceConfig()` を渡すだけにする。

---

## Minor 指摘

### N-1: tools/ask.py が手動 JSON フォーマット文字列を使用

- **対象ファイル**: `tools/ask.py:88-91`
- **観点**: C コード品質
- **問題**: `logging.basicConfig(format="{"level":...}")` は手動 JSON 文字列で
  他モジュールの JSON logger と整合しない。フィールドに特殊文字が入ると JSON 不正になる。
- **推奨修正**: プロジェクト共通の `configure_logging()` を呼び出す。

---

### N-2: LlmGuardrailResult.violated_keys で field(default_factory=tuple) は default=() が明確

- **対象ファイル**: `src/feature_locator/domain/models/llm.py:84`
- **観点**: C コード品質 (軽微)
- **問題**: `field(default_factory=tuple)` は動作するが `field(default=())` の方が可読性が高い。ruff B006 相当の警告対象になりうる。

---

### N-3: llm_response.html.j2 の Jinja2 autoescape 設定の明示確認が必要

- **対象ファイル**: `src/feature_locator/web/templates/partials/llm_response.html.j2:11`
- **観点**: A セキュリティ (Minor)
- **問題**: `{{ response.answer }}` は Jinja2 の autoescape が有効であれば XSS 安全だが、
  `web/templating.py` での `autoescape=True` の明示設定を確認・文書化する必要がある。
  whitespace-pre-wrap で LLM 出力を直接レンダリングしており autoescape OFF への変更時の影響が大きい。

---

### N-4: conftest.py で frozen dataclass を object.__setattr__ で強制変更

- **対象ファイル**: `tests/e2e/conftest.py:181`
- **観点**: C コード品質 / テスト設計
- **問題**: `object.__setattr__(ctx, "_admin_totp_secret", ...)` は frozen dataclass の
  安全性保証を破る。テスト目的では許容範囲だが、`E2EContext` の公式フィールドとして
  定義する方が安全で意図が明確になる。

---

### N-5: AC-24 の情報漏洩チェックが条件付きで弱い

- **対象ファイル**: `tests/e2e/test_ac_21_25_llm.py:224-226`
- **観点**: D テストカバレッジ / A セキュリティ
- **問題**: `if body.get("detail"):` ガードにより `detail` が None の場合は
  アサーションをスキップする。violated_keys / 機能名が response に含まれないことを
  無条件に検証すべき。
- **推奨修正**:

  

---

## Round 2 までに必ず対応すべき項目

| 優先度 | 指摘 | 対応内容 |
|--------|------|----------|
| 1 | **C-1** | visible_feature_ids をトートロジーではなく ACL 可視集合から構築し Pre 検証を機能させる |
| 2 | **C-2** | POST /ask のルート競合を解消 + HTMX CSRF ヘッダ設定を追加 |
| 3 | **C-3** | AC-23 テストを真の Pre-condition 違反シナリオで書き直す |
| 4 | **C-4** | verify_post の部分一致ロジック修正 + ひらがな機能名検出を追加 |
| 5 | **M-3** | FakeLlmAdapter に呼出カウンターを追加し AC-25 非リトライを検証 |
| 6 | **M-6** | test_ask_pre_violation_blocks_llm_call をリネームまたは修正 |
| 7 | **N-5** | AC-24 の漏洩チェックを無条件アサーションに強化 |

---

## Pass している良い実装

- **external モード egress 遮断**: `NullLlmAdapter.generate` が `RuntimeError` で二重防衛し、
  `AskService` の `mode == EXTERNAL` 早期リターンが正しく機能している (AC-05a)。
- **Azure OpenAI allowlist**: `_resolve_endpoint_from_env` が https:// 強制 +
  `.openai.azure.com` suffix 検証を起動時に実施する設計は堅牢。
- **Post-condition 全体破棄**: `verify_post` 違反時に `ValidationFailed` を raise し
  回答が API レスポンスに一切出ない設計は AC-05b.3 に準拠している。
- **API キーログ漏洩防止**: `RuntimeError` メッセージに API キー値が含まれず
  環境変数名のみを記録する設計は適切。
- **CSRF 検証 (API JSON 経路)**: api/handlers/ask.py への JSON POST は
  `AuthMiddleware` の CSRF 検証が正しく機能する (C-2 は Web UI Form POST 経路の問題)。
- **構造化ログ**: すべての `logger.warning/info` に `extra={}` を使い
  JSON structured logging に準拠している。
- **型ヒント / docstring**: T14 新規ファイルはほぼ完全に型ヒント + docstring が付いており
  mypy / ruff の基準を満たしている。
- **Hexagonal 分離**: domain/ports, infrastructure/llm, application/llm の 3 層分離が
  Hexagonal 3 ports 設計に準拠している。import-linter 契約に違反する直接依存がない。
- **監査ログ二重記録**: `AskService._record_audit` (action 単位の詳細) と
  `AuditMiddleware` (リクエスト単位) の二重記録は NFR-S-13 の冗長性要件を満たす。
- **hash chain 改竄検知 E2E**: `test_ac_28` は実際に row_hash を SQL 直書きで改竄し
  verify が NG を返すことを確認する堅牢なテスト。
- **Skip 1 件 (AC-20) の妥当性**: バックアップ CLI 経路の T22 延期は合理的な理由がある。
- **_guardrail_meta の情報隠蔽**: violated_keys / reason を audit_log 側だけに記録し
  API レスポンスに出さない設計は AC-05b.3 に正しく準拠している。
