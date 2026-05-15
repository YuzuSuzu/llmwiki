# T14 + T18 Code Quality Review Round 2

**作成日**: 2026-05-15
**ベースライン**: Round 1 修正適用済 (528 passed / 9 skipped / 0 failed)
**レビュー担当**: DR Round 2

---

## サマリ

| 区分 | 件数 |
|------|------|
| Critical | 3 件 |
| Major | 4 件 |
| Minor | 4 件 |

**Round 1 残課題のうち未解決**: 4 件 (残課題 1・3・4・6)
**Round 1 修正で新規に発生した問題**: 2 件 (R2-C-2 / R2-M-1)

**Pass / Pass with concern / Fail**:
- T14: **Pass with concern** (セキュリティ上の重大な懸念 1 件を含む)
- T18: **Pass with concern** (残課題の未解決とテスト網羅の欠落)

**各タスク最終評価点**:
- T14: **74 / 100** (Round 1 から +12、R2-C-1 全角バイパス問題で上限)
- T18: **80 / 100** (Round 1 から +6、残課題テスト反映待ち)

---

## Critical 指摘

### R2-C-1: `_HIRAGANA_FEATURE_PATTERN` の lookbehind が機能せず、全角文字が guardrail を完全バイパスする [NFR-S-20 違反]

- **対象ファイル**: `src/feature_locator/domain/services/llm_guardrail.py:72-77`
- **観点**: A セキュリティ / NFR-S-20
- **問題 (1) lookbehind 不機能**:

  ```python
  _HIRAGANA_FEATURE_PATTERN: re.Pattern[str] = re.compile(
      r"(?<![と|の|は|を|が|に|で|から|まで])"
      r"[ぁ-ん]{2,20}(?:"
      + "|".join(_FEATURE_NAME_SUFFIXES)
      + ")"
  )
  ```

  `(?<![と|の|は|を|が|に|で|から|まで])` は **正規表現の交替 (`|`) ではなく文字クラス `[...]` として解釈される**。
  `|`, `か`, `ら`, `ま`, `で` が個別の1文字として集合に追加されるのみで、
  「`から` という2文字列の直前を除外する」という意図は実現されない。

  さらに `と` は `[ぁ-ん]` の範囲内 (U+3068) に含まれるため、
  `とちゅうもん処理` のような助詞込み文字列全体がマッチし「機能名候補」として取り込まれる。
  `visible_names` に `ちゅうもん処理` が登録されていても `とちゅうもん処理` との一致は取れないため、
  違反として誤検知 (false positive) が増加するが、より重大なのは以下の問題 (2)。

- **問題 (2) 全角文字による完全バイパス**:

  `_FEATURE_NAME_PATTERN` の prefix 文字クラス `[A-Za-z0-9_一-龥ァ-ヶー]` は
  全角英数字 (U+FF21〜U+FF5A、U+FF10〜U+FF19) を含まない。
  LLM が `ＡＰＩ機能` (全角 `Ａ`, `Ｐ`, `Ｉ`) を回答に含めても
  **どちらの pattern にもマッチしない** ため guardrail を**完全にスキップする**。

  ```python
  # 実証: 全角 API での完全バイパス
  text = "ＡＰＩ機能を活用してください"
  # _FEATURE_NAME_PATTERN.findall(text) => []
  # _HIRAGANA_FEATURE_PATTERN.findall(text) => []
  # → 違反 0 件のまま ok=True で回答が返る
  ```

  NFKC 正規化後は `API機能` となり正常検出されるが、
  `verify_post` 内で `response.answer` に対して正規化を行っていない。

- **影響**: 不可視な機能名を LLM が全角文字で出力することで NFR-S-20 防衛が完全無効化される。
  これは Round 1 で追加した C-4 修正が新たな回帰を生んだケース。
- **推奨修正**:
  1. `verify_post` の先頭で `text = unicodedata.normalize("NFKC", text)` を適用する。
  2. `_HIRAGANA_FEATURE_PATTERN` の lookbehind を文字クラスではなく
     `(?<!と)(?<!の)(?<!は)(?<!を)(?<!が)(?<!に)(?<!で)` の連鎖 lookbehind に修正する
     (`から` / `まで` は2文字のため可変長 lookbehind は標準 `re` 非対応。`regex` ライブラリ導入か、
     マッチ後に match 先頭が助詞ならスキップするポスト処理で代替する)。

---

### R2-C-2: `_guardrail_meta` の `violated_sample` が監査ログ平文に不可視機能名を記録する [NFR-S-20 違反]

- **対象ファイル**: `src/feature_locator/application/llm/ask_service.py:388-399`
- **観点**: A セキュリティ / NFR-S-20
- **問題**:

  ```python
  def _guardrail_meta(result: LlmGuardrailResult) -> dict[str, Any]:
      return {
          "violated_count": len(result.violated_keys),
          "violated_sample": list(result.violated_keys[:5]),  # ← 要注意
          "reason": (result.reason[:200] if result.reason else ""),
      }
  ```

  `violated_keys` の値は `"feature_name=売上管理機能"` や `"feature_id=99"` などの文字列。
  このうち **Post 違反の `feature_name=<不可視機能名>` が `audit_log.metadata` (JSON) に平文で書き込まれる**。

  DB スキーマ (`20260514_0001_initial_schema.py`) のコメントは
  「metadata JSON、機密フィールドは ID のみ」と明記しているが、
  `violated_sample` には機能名そのものが含まれる。
  `admin_audit_view` ロールを持つユーザが監査ログを閲覧可能なため、
  本来 ACL で不可視とされた機能名が権限のある管理者以外に開示されるリスクがある
  (監査ログ閲覧者 ≠ 全機能アクセス権限保有者)。

- **影響**: NFR-S-20「機能名は機密扱い」に反し、audit_log で平文漏洩する。
- **推奨修正**:
  ```python
  # feature_name=XXX のみ hash 化、feature_id=/file_id= はそのまま残す
  def _guardrail_meta(result: LlmGuardrailResult) -> dict[str, Any]:
      import hashlib
      def _safe_key(k: str) -> str:
          if k.startswith("feature_name="):
              name = k[len("feature_name="):]
              return "feature_name=<sha256:" + hashlib.sha256(name.encode()).hexdigest()[:8] + ">"
          return k
      return {
          "violated_count": len(result.violated_keys),
          "violated_sample": [_safe_key(k) for k in result.violated_keys[:5]],
          "reason": (result.reason[:200] if result.reason else ""),
      }
  ```

---

### R2-C-3: Web UI の CSRF token がセッションとバインドされずに `<meta>` へ空文字で注入される (Round 1 残課題 1 未解決) [NFR-S-04 違反]

- **対象ファイル**:
  - `src/feature_locator/web/templates/base.html.j2:15`
  - `src/feature_locator/api/handlers/web.py:375-393` (ask_page / ask_submit)
- **観点**: A セキュリティ / NFR-S-04
- **問題**:
  Round 1 で `base.html.j2` に `<meta name="csrf-token" content="{{ csrf_token|default('') }}">` を追加し、
  HTMX configRequest リスナを設置した。
  しかし **`web.py` の `ask_page` / `ask_submit` ルートハンドラのいずれも `csrf_token` を
  render context に渡していない**。

  ```python
  # web.py:ask_page - context に csrf_token キー不在
  context = {
      "request": request,
      "page_title": "Ask (LLM)",
      "current_user": _user_view(session),
      "llm_mode": _resolve_llm_mode(ask_services),
      "response": None,
      "active_nav": "ask",
      # csrf_token キーが存在しない → Jinja2 default('') → 空文字
  }
  ```

  `csrf_token|default('')` により meta タグは常に空文字になる。
  HTMX configRequest リスナが `token = ''` を検出して **早期リターン** (`if (!token || !window.htmx) { return; }`) するため、
  HTMX からの POST /ask に CSRF ヘッダが送信されない。
  `AuthMiddleware` が CSRF ヘッダ不在 → 403 で拒否するため、ブラウザ経由の Ask 機能は動作しない。

  正しい実装では `session.plaintext_csrf` をレンダリング時に渡す必要があるが、
  `VerifiedSession` の `plaintext_csrf` フィールドは存在せず、
  セッション検証 (`verify_session`) の戻り値 (`VerifiedSession`) には
  平文 CSRF トークンが含まれていない (DB には hash のみ保存)。
  これはアーキテクチャ上の制約であり、ログインレスポンスに含まれる平文 CSRF を
  Cookie 以外の手段 (例: セッション別のエンドポイント、初回ページロード時の埋め込み) で
  再取得する仕組みが必要。

- **影響**: Web UI (HTMX) からの /ask が常に動作しない + CSRF 防御の設計意図が未達成。
- **推奨修正**:
  1. ログイン後のセッションに紐づいた CSRF token を取得する専用エンドポイント
     (例 `GET /auth/csrf-token` → `{"csrf_token": "..."}`) を追加するか、
  2. セッション Cookie から token_hash を逆引きする方式を設計する。
  3. 全 Web UI ルートの context に `csrf_token` を注入する共通 helper を追加する。

---

## Major 指摘

### R2-M-1: `_FEATURE_NAME_PATTERN` の可視名大文字小文字比較が不整合 [Minor セキュリティ]

- **対象ファイル**: `src/feature_locator/domain/services/llm_guardrail.py:120-129, 227-238`
- **観点**: A セキュリティ (Minor) / C コード品質
- **問題**:
  `_visible_canonical_names` は **大文字小文字を保持したまま** set に追加するが、
  `_visible_file_names` は `.lower()` で正規化する。
  一方 `verify_post` の feature_name 候補との比較は `candidate_full in visible_names` で
  **大文字小文字を区別する**。

  例: visible_names = `{"OrderAPI"}`, candidate = `"orderAPI機能"` → 不一致 → 違反判定 (false positive)。
  逆の問題として、visible_names = `{"orderapi"}` で candidate = `"OrderAPI"` → 不一致 → false positive。

  セキュリティ観点では false positive (より厳格) なのでバイパスにはならないが、
  日常的な false positive が多発すると LLM 機能が使えなくなる運用上の問題がある。
- **推奨修正**: `_visible_canonical_names` を `.casefold()` で正規化、
  feature_name 候補も `.casefold()` で正規化して比較する。
  (英数字機能名の大文字小文字を守る必要がある場合は設計判断が必要)

---

### R2-M-2: `_resolve_endpoint_from_env` が `@` 文字を含む URL を正しく検証しない [セキュリティ]

- **対象ファイル**: `src/feature_locator/infrastructure/llm/azure_openai_adapter.py:71-79`
- **観点**: A セキュリティ / S-1 SSRF 耐性
- **問題**:
  URL 検証が手動文字列操作 (`removeprefix`, `split`) によるため、
  `https://evil.com@legit.openai.azure.com` のような URL で
  `host` 変数が `evil.com@legit.openai.azure.com` となり、
  suffix 検証 (`endswith(".openai.azure.com")`) を **通過してしまう**。

  実際の HTTP 接続は httpx が `legit.openai.azure.com` に接続するため
  (RFC 3986 の userinfo 部分は認証として使われる) 即座の SSRF は成立しないが、
  **バリデーターの不正通過** は他の手法と組み合わせられるリスクがある。
  また `api-key` ヘッダが `legit.openai.azure.com` に送信される点は正しいが、
  バリデーター自体の精度が低い。

- **推奨修正**:
  ```python
  from urllib.parse import urlparse
  parsed = urlparse(endpoint)
  host = (parsed.hostname or "").lower()
  if not host.endswith(AZURE_OPENAI_HOST_SUFFIX):
      raise RuntimeError(...)
  ```

---

### R2-M-3: タイムアウト時の HTTP ステータスが 500 で応答時間サイドチャネルが正規化未評価 (Round 1 残課題 6 未解決)

- **対象ファイル**: `src/feature_locator/application/llm/ask_service.py:242-251` /
  `src/feature_locator/api/sidechannel.py`
- **観点**: A セキュリティ / NFR-S-17
- **問題**:
  タイムアウト時 `AskService` は `AskReport(status="error")` を返し、
  ハンドラが `LlmInternalError` (500) を raise する。
  `DummyDelayMiddleware` は全エンドポイントに `DUMMY_DELAY_MS=50ms` の下限遅延を適用しているが、
  LLM タイムアウト (30秒) と Pre 違反 (数ms) の応答時間差は最大30秒に及ぶため、
  サイドチャネルによる「タイムアウト or Pre 違反」の区別が可能である。

  E2E テストは `min_delay_ms=0` にして無効化しており (test_ac_21_25_llm.py:173)、
  本番値での応答時間正規化テストが存在しない。

- **推奨修正**:
  - タイムアウト/エラー時でも一定の待機後に応答する設計 (timeout_sec 後の応答を揃える)。
  - または Pre 違反と timeout が識別できないよう `timeout_sec` を小さく設定する。
  - E2E テストで `DummyDelayMiddleware` を有効のまま応答時間が一定範囲内か検証する。

---

### R2-M-4: `AskService._resolve_visible_feature_ids` が `AttributeError` で Fail-Open になる設計

- **対象ファイル**: `src/feature_locator/application/llm/ask_service.py:329-353`
- **観点**: A セキュリティ / C コード品質
- **問題**:
  ```python
  resolver = getattr(self._acl, "get_visible_feature_ids", None)
  if resolver is None:
      return None  # ← Fail-Open: visible_feature_ids = frozenset() になる
  ```
  `get_visible_feature_ids` が未実装の ACL バックエンドでは `None` を返す。
  呼出側 (`ask` メソッド) では `None` を `frozenset()` (空集合) に変換する:
  ```python
  visible_feature_ids: frozenset[int] = (
      frozenset(visible_features_set)
      if visible_features_set is not None
      else frozenset()
  )
  ```
  `visible_feature_ids = frozenset()` のとき、`verify_pre` は
  `structured_results` 中の全 `feature_id` が visible_feature_ids 外と判定し → Pre 違反になる。

  これは **Fail-Closed** (ACL 不明 = 何も見せない) として一応安全に見えるが、
  `AclQueryService` に `get_visible_feature_ids` が実装されているにもかかわらず
  `AttributeError` や `ImportError` で `getattr` が None を返した場合に、
  Pre 違反が **LLM 非呼出** にはなるが `AskReport(status='validation_failed')` が返り、
  ユーザには「安全制約違反」と告知される (正しいエラーメッセージではない)。

  本番 ACL (`AclQueryService`) には `get_visible_feature_ids` が実装済みなので
  実害は少ないが、将来の リファクタリングで silent degradation が起きうる。

- **推奨修正**: `getattr` による動的ディスパッチではなく、型チェック (`isinstance`) または
  インタフェース (`Protocol`) で明示的に `get_visible_feature_ids` を要求する。

---

## Minor 指摘

### R2-N-1: AC-26〜30 監査ログ E2E テストで `error_view` action 分類確認が不明 (テスト追従漏れ)

- **対象ファイル**: `tests/e2e/test_ac_21_25_llm.py:375-398`
- **観点**: D テストカバレッジ
- **問題**:
  Round 1 で `audit_middleware._resolve_action` に `/api/v1/ask` の `ask` 分類を追加したが、
  audit_log の `action='ask'` が DB に正しく書かれることを確認する `test_ac_25_llm_ask_records_audit_event`
  では action の値のみ検証しており、timeout/pre_failed/post_failed 各 action_status の
  metadata 記録については E2E で未検証。
  NFR-S-13 の「違反時の監査粒度」確認が不十分。
- **推奨修正**: pre_failed / post_failed シナリオで audit_log.metadata に
  `action_status`, `violated_count` が記録されることを E2E で断言する。

---

### R2-N-2: `_FEATURE_NAME_PATTERN` の Markdown/HTML ラップされた機能名 (`\`機能名\``) がバイパスする

- **対象ファイル**: `src/feature_locator/domain/services/llm_guardrail.py:57-61`
- **観点**: A セキュリティ (Minor) / S-2
- **問題**:
  LLM 回答中にバッククオートで囲まれた機能名 (例: `` `売上管理機能` ``) は
  `_FEATURE_NAME_PATTERN` にマッチする (バッククオートは prefix 文字クラス外なので
  バッククオートの直後から CJK 文字が始まれば正常に検出される)。

  ただし **全角スペースや制御文字 (U+200B ZERO WIDTH SPACE)** を機能名に挿入すると
  (`売上​管理機能` — ZWS 入り) prefix 文字クラス `[一-龥]` が連続するため
  ZWS は非マッチとなり `売上` と `管理機能` に分割される。
  `管理機能` は短すぎる場合 prefix 不足で検出されないリスクがある。
- **推奨修正**: verify_post の前処理で zero-width 文字を除去する:
  ```python
  import re as _re
  text = _re.sub(r"[​-‏‪-‮⁠-⁤﻿]", "", text)
  ```

---

### R2-N-3: `ask_service.py` の `_record_audit` が `query` (質問文平文) を監査ログに渡す

- **対象ファイル**: `src/feature_locator/application/llm/ask_service.py:355-385`
- **観点**: A セキュリティ (Minor) / NFR-S-14
- **問題**:
  `AuditService.record_event(query=question, ...)` の `query` パラメータは
  DB スキーマでは `query_hash TEXT` に格納される (平文ではなくハッシュ)。
  実装が `record_event` 内でハッシュ化しているなら問題ないが、
  `ask_service.py` のコメントに「`query` は平文で渡す」と書かれており、
  `AuditService.record_event` の実装が hash 化しているかどうかが本ファイルからは不明。
  可視性を確認・文書化すべき。
- **推奨修正**: `record_event` の `query` 引数ドキュメントに「呼出側は平文、
  実装内で sha256 hash 化してから `query_hash` カラムに書く」と明記する。

---

### R2-N-4: ruff N818 / RUF022 の既存違反が引き続き未解消 (Round 1 残課題 4)

- **対象ファイル**:
  - `src/feature_locator/api/handlers/ask.py`: `ServiceUnavailable` (N818: Exception suffix)
  - `src/feature_locator/infrastructure/llm/azure_openai_adapter.py`: `__all__` 未ソート (RUF022)
- **観点**: C コード品質
- **問題**: 1 行修正で解消できる既存違反。baseline suppression でなく修正が望ましい。
- **推奨修正**:
  - `ServiceUnavailable` → `ServiceUnavailableError`
  - `__all__` をアルファベット昇順に並べ替える

---

## Round 1 残課題の状態

| # | 内容 | 状態 | 対応 |
|---|------|------|------|
| 1 | HTMX CSRF token 実セッションバインド | **未解決** | R2-C-3 として Critical に昇格。web.py render context に csrf_token 注入が必要 |
| 2 | feature_acls 積集合派生バッチ (FR-17) との整合 | **部分解決** | `get_visible_feature_ids` のフォールバック実装あり。本番 feature_acls 未 populate は T15 バッチ側の課題として継続 |
| 3 | `03_api_design.md` の `/ask` → `/api/v1/ask` 追従 | **未解決** | doc 更新未実施。Round 2 修正対象 |
| 4 | ruff N818 / RUF022 解消 | **未解決** | R2-N-4 参照。1行修正で済む |
| 5 | import-linter cp932 問題 | **環境制約** | Windows 環境の CHCP 65001 設定で対処可能。ソースコード変更不要 |
| 6 | AC-25 タイムアウト時の応答時間正規化 | **未解決** | R2-M-3 参照。DummyDelayMiddleware は存在するが LLM 長時間タイムアウトの正規化が未実装 |

---

## Round 1 修正の再評価 (新規回帰リスク)

| 修正 | 再評価結果 |
|------|------------|
| C-1 `_resolve_visible_feature_ids` 追加 | OK。独立 ACL クエリで Pre 検証が機能。ただし R2-M-4 (AttributeError Fail-Open) を新規指摘 |
| C-2 `/api/v1/ask` 分離 + HTMX CSRF | **部分的に新規問題**: `base.html.j2` meta タグ配線は追加されたが csrf_token コンテキスト注入が未実装 (R2-C-3) |
| C-3 AC-23 Pre 違反 E2E テスト | OK。機密機能 feature_id=99 の Pre 違反を正しく再現 |
| C-4 `_HIRAGANA_FEATURE_PATTERN` 追加 / prefix 一致強化 | **新規脆弱性**: 全角文字バイパス (R2-C-1) と lookbehind 誤実装を指摘 |
| M-1 `DisabledLlmAdapter` 新設 | OK。NullLlmAdapter との役割が明確に分離。重複なし |
| M-7 `_safe_error_message` | OK。API キー値はログ・監査メタから伏字化されていることを確認 |

---

## Pass with concern (許容するが将来課題)

1. **`_resolve_visible_feature_ids` の `getattr` パターン (R2-M-4)**: 現状本番では
   `AclQueryService` が `get_visible_feature_ids` を実装しているため即座の問題はないが、
   将来リファクタリング時の silent degradation リスクとして文書化する。

2. **feature_acls テーブルの空時フォールバック (Round 1 残課題 2)**: テスト環境では
   `feature_mentions` JOIN 派生が機能している。本番 T15 バッチで populate されるまでの
   暫定運用は許容するが、フォールバック動作を明示した運用ドキュメントが必要。

3. **`audit_log.action` CHECK 制約との整合**: `audit_middleware._resolve_action` が
   返す値 (`ask`, `wiki_view` 等) は DB 側 CHECK 制約と照合済み。
   `error_view` は追加されていないことを確認 (不整合なし)。

4. **`DummyDelayMiddleware` の E2E 無効化**: テストで `min_delay_ms=0` に設定しているのは
   テスト速度のトレードオフとして許容。本番では環境変数 `DUMMY_DELAY_MS` で調整可能。

---

## 最終承認推奨

### Round 2 修正の優先順位

| 優先度 | 指摘 | 工数目安 |
|--------|------|----------|
| 1 | **R2-C-1** | NFKC 正規化 1 行 + lookbehind 修正 + テスト追加 | 中 (2h) |
| 2 | **R2-C-2** | `_guardrail_meta` の機能名 hash 化 | 小 (1h) |
| 3 | **R2-C-3** | CSRF token のセッションバインド実装 | 大 (4h) |
| 4 | **R2-M-2** | URL 検証を `urllib.parse.urlparse` ベースに変更 | 小 (0.5h) |
| 5 | **R2-N-2** | zero-width 文字除去前処理 | 小 (0.5h) |
| 6 | **R2-N-4** | N818 / RUF022 修正 | 極小 (10min) |
| 7 | 残課題 3 | `03_api_design.md` `/api/v1/ask` 追従 | 極小 (15min) |

### 総合判定

- **T14**: **Pass with concern** — R2-C-1 (全角バイパス) と R2-C-2 (audit漏洩) の修正なしに本番昇格は推奨しない
- **T18**: **Pass with concern** — CSRF Web UI 未動作 (R2-C-3) を修正後に再テストが必要

**R2-C-1 / R2-C-2 の修正完了後に Round 3 軽量レビュー (セキュリティ観点のみ) を推奨する。**
