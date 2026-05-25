# T24-BV /ask 改善 要件定義書 (確定版)

| 項目 | 値 |
|---|---|
| Task ID | T24-BV |
| Author | jingu (要件), claude (起稿) |
| Status | **v1.1 確定** (v1.0 + 設計書 v1.0 §15 patch 11 項目) |
| Date | 2026-05-25 |
| 前身 | T24-BR (撤回確定) / T24-AT / T24-AH / T24-BS |
| 紐付け設計書 | `doc/architecture/T24-BV_ask_design.md` v1.0 (commit `398e826`) |
| Next phase | `/sc:workflow` → `/sc:implement` (実装) → `/sc:analyze` |
| 改訂履歴 | v0.1 → v0.2 → v0.3 → v0.4 → v1.0 (brainstorm 確定) → **v1.1** (design v1.0 §15 patch 反映) |

> ⚠️ **重要**: 本要件書を読む際は、設計書 v1.0 (commit `398e826`) の §0 (要件書差戻し事項) と §15 (要件書 v1.1 patch リスト) を必ず参照。schema 設計判断は設計書を **正** とする。

---

## 1. 背景と動機

### 1.1 現在の挙動 (バグ含む)
1. admin で `/ask` に「賢者について書籍を展開して」と入力 → 「該当情報がありません」が返る。
2. オフラインで `search_files(query, visible_file_ids=None)` を直接叩くと 10 件 hit する。

### 1.2 根本原因
- `acl_cache` テーブルが空 (ACL 未同期で運用)
- `_resolve_visible_file_ids` が空 set を返す → search ガード節で 0 件 → T24-BR no_results 経路

### 1.3 ユーザ要件 (verbatim)
> 「賢者に関する書籍でおじいちゃんだと尚よい、ありますか？」と質問した場合、賢者の名前の書籍と賢者のタイトルではないが、ファイルの中身に賢者の情報がある場合出力するようにしてほしい。
> 例えば書籍ではなく振動切削に関する情報が知りたい場合、場所と振動切削とは何か？どのような影響がある、とかそういった情報を返答してほしい。質問文に対する紳士な回答として出力したい。
> 例えば、DBを検索した結果ない場合、その旨記載し、ない場合でもAIに問い合わせて、なかったけどAIとしての回答はこれです。みたいなのもOKとする。
> DBに検索ヒットした場合はそれをより深く内容をAIに渡して要約したり、質問に対する回答精度をあげるようなプロンプトとしたい。

### 1.4 脅威モデル
- **TM-01** 情報流出 (Codex CLI 経由 OpenAI)
- **TM-02** prompt injection
- **TM-03** ACL バイパス (acl_enforce=True + 未同期)
- **TM-04** コスト DoS
- **TM-05** 緊急遮断不能
- **TM-06** log forging / XSS

---

## 2. ステークホルダ
| 種別 | 名称 | 関心事 |
|---|---|---|
| Primary | admin (PoC) | 自然文で資料探す + AI 補足 |
| Secondary | general/restricted | 可視範囲だけ検索 |
| Secondary | restricted | 可視外が AI 経由で漏れない |
| 運用 | 監査担当 | 全 ask 試行を audit_event で追跡 |
| 制御 | セキュリティ責任者 | 外部送信最小化 / 緊急遮断 / injection 検知 |

---

## 3. アーキテクチャ整合方針

| 責務 | 配置先 | 種類 |
|---|---|---|
| ACL 同期状態判定 (`is_acl_synced(sid) -> AclSyncState`) (★ B2-22 enum 化) | `application/acl_service.py` (port 追加) | application port |
| Prompt 安全性チェック (injection / sensitive keyword) | `domain/services/prompt_safety_checker.py` (新規) | domain service |
| Prompt 整形 | `application/llm/prompt_builder.py` (新規) | application service |
| Codex 呼出 | `infrastructure/llm/codex_cli_adapter.py` (責務削減) | infrastructure adapter |
| Text 正規化 (NFKC / 制御文字) | `domain/services/text_sanitizer.py` (新規) | domain util |
| ACL Guardrail (Pre/Post の ACL 整合) | `domain/services/llm_guardrail.py` (既存維持) | domain service |
| `LlmRequest.rendered_prompt: str` (default ""、★ B2-08 後方互換) | `domain/models/llm.py` (拡張) | domain model |
| `Clock` port (★ B2-09 rate-limit のため) | `domain/ports/clock.py` (新規) | domain port |

### 3.1 ブロック判定の優先順位表 (★ DR2-B B2-03 Critical)

複数のブロック条件が同時に該当する場合、以下の順で **最初に該当した理由で停止** する:

1. `LLM_DISABLED` (kill-switch、最優先 — TM-05)
2. `ACL_UNSYNCED` (TM-03)
3. `FORBIDDEN_NO_VISIBLE` (権限ゼロ)
4. `SENSITIVE_BLOCKED` (TM-01)
5. `FALLBACK_RATE_LIMITED` (TM-04)
6. `VALIDATION_FAILED` (既存 Pre/Post Guardrail)

→ kill-switch が ON なら ACL 状態や rate-limit に関わらず即 `llm_disabled` を返す。

---

## 4. 機能要件 (FR)

### FR-BV-01: DB 検索の三層実行 (現状追認)
- `search()` + `search_files()` + `search_bodies()` を順次実行 → `structured_results` マージ

### FR-BV-02: `visible_file_ids=None` invariant
- 3 関数すべて `None` = 全件可視。契約テスト `tests/contracts/test_visible_file_ids_contract.py` で保証

### FR-BV-03: acl_enforce=False で全件可視
- `acl_enforce=False` のとき `_resolve_visible_file_ids` は **常に `None`** を返す
- acl_enforce=True では従来通り fail-closed

### FR-BV-04: ACL 同期状態の判定と分岐 (★ DR2-A A2-01 / DR2-B B2-07 / B2-22 反映)

#### FR-BV-04-a: `is_acl_synced(sid) -> bool` port (★ v1.1 patch: enum 廃止)
```python
async def is_acl_synced(self, sid: str) -> bool: ...
```
- 戻り値 `bool` (旧 `AclSyncState` enum は廃止)
- True: 当該 sid に関連する全 path で sync 完了
- False: 未同期 / partial sync / 履歴なし
- 設計書 §0 / §3.8 で sid-scoped path JOIN SQL を採用 (fail-closed)

#### FR-BV-04-b: schema migration ★ v1.1 patch で削除 (Issue-0 解決により migration 不要)
**設計書 v1.0 §0 で `acl_sync_state.status` 列が実在しないことが判明、§3.8 で acl_cache + acl_sync_state.last_synced_at の AND 条件で判定する方針に変更。Alembic migration は不要。**

#### FR-BV-04-c: 分岐ロジック (★ v1.1 patch: enum 廃止に伴い修正)

| 状況 | flag | block_reason |
|---|---|---|
| `is_acl_synced(sid) == False` | allow_fallback=false | `acl_unsynced` |
| `is_acl_synced(sid) == False` | allow_fallback=true | (fallback 実行、metadata.acl_unsynced_fallback=true) |
| synced + visible 空 | (flag 無関係) | `forbidden_no_visible` |
| synced + visible 有 | (任意) | 通常 flow |

### FR-BV-05: LLM 全機能 kill-switch (最優先ブロック)
- `safety.external_send_disabled: bool = false` (★ A2-03 `safety.*` namespace)
- `true` → status=`blocked`, block_reason=`llm_disabled`、prompt 構築すらしない
- PoC 内で起動時 config 読込のみ対応 (hot reload は §8 OPEN-4)

### FR-BV-06: DB hit 0 件時の AI 一般知識フォールバック
- structured_results 空 + 上位ブロック条件外で LLM 呼出
- PromptBuilder が `## DB 状況` + `## 一般知識としての回答` H2 を含む rendered_prompt 生成

### FR-BV-07: DB hit あり時の prompt 強化
- structured_results 1 件以上時、`## DB 状況` + `## 該当資料の要約` + (概念解説型のみ) `## 一般知識としての補足` を含める
- 概念解説型判定は codex に prompt 内基準で委ねる

### FR-BV-08: T24-BR (no_results) の破壊的削除 + 影響範囲拡張 (★ B2-08 反映)
- `AskStatus.NO_RESULTS` enum / 関連分岐 / template 分岐をすべて削除
- 影響範囲 grep 対象: `src/` / `tests/` / `src/**/templates/` / `doc/` の 4 系統 + **`LlmRequest(` 呼出箇所** (B2-08 追加)
- 互換ラッパー却下
- **削除順序** (★ B2-11): (1) templates → (2) api response mapper → (3) application service 分岐 → (4) domain enum 値削除。各段で test pass を確認

### FR-BV-09: prompt 構築の安全化

#### FR-BV-09-a: PromptSafetyChecker (domain service、★ B2-14 拡張)
- パターン (Python literal、MULTILINE フラグ):
  - `r"(?im)ignore\s+previous\s+instructions"`
  - `r"(?im)^\s*system\s*[:：]"` (NFKC 後の半角コロン + 全角コロン両対応)
  - `r"(?im)^\s*assistant\s*[:：]"`
  - `r"</user_question>"`
  - `r"<\|im_start\|>"` / `r"<\|im_end\|>"`
  - `b"\x1b\["` (生 ESC)
- 正規化: NFKC 適用後に detection
- false-positive ケース (「ignore the warning」「system administrator」等) を `InjectionPayloadFactory` に含め precision 検証

#### FR-BV-09-b: PromptBuilder (application service)
- 質問文を `<user_question>...</user_question>` で囲む
- snippet を `LLM_MAX_SNIPPET_CHARS = 500` で truncate
- source_path を `folder_label / 末尾ファイル名` の 2 要素に短縮
- 制御文字除去は `domain.services.text_sanitizer.sanitize_for_prompt` 経由
- `LLM_MAX_PROMPT_CHARS = 8000` 超過時、新セクションから drop
- 出力契約 H2 指示を含める
- adapter は `request.rendered_prompt` を subprocess に渡すだけ
- `LlmRequest.rendered_prompt: str | None = None` (★ v1.1 patch DR2-A A-13: None=未設定明示)

#### FR-BV-09-c: sensitive_keyword 挙動切替 (★ v1.1 patch 外部ファイル参照)
- `safety.sensitive_keywords_file: path = "state/sensitive_keywords.txt"` (1 行 1 keyword)
- `safety.sensitive_keyword_action: "warn" | "block" = "warn"`
- `warn`: metadata 記録 + WARN ログ、LLM 呼出継続
- `block`: status=`blocked`, block_reason=`sensitive_blocked`
- 外部ファイル不在時は空 list として処理 (起動継続、安全側)

### FR-BV-10: prompt 出力契約と検証
- `_validate_output_contract(answer: str, has_hits: bool) -> ContractCheckResult`:
  - `format_contract_violated: bool` (H2 検出 0 個)
  - `format_contract_inconsistent: bool` (DB hit ありなのに応答に「該当なし」「該当する情報がありません」を含む)
- UI: 違反時に「⚠️ LLM 応答信頼性低下」バッジ (`role="status"`、★ B2-17 a11y 配慮)

### FR-BV-11: AskReport.status 階層化 (★ B2-04 fallback_rate_limited 追記済)

```python
class AskStatus(str, Enum):
    OK = "ok"
    BLOCKED = "blocked"
    ERROR = "error"
    TIMEOUT = "timeout"

class AskBlockReason(str, Enum):
    LLM_DISABLED = "llm_disabled"
    ACL_UNSYNCED = "acl_unsynced"
    FORBIDDEN_NO_VISIBLE = "forbidden_no_visible"
    SENSITIVE_BLOCKED = "sensitive_blocked"
    PROMPT_INJECTION_BLOCKED = "prompt_injection_blocked"  # ★ v1.1 patch DR1-B S-02
    FALLBACK_RATE_LIMITED = "fallback_rate_limited"  # ★ B2-04 追記
    VALIDATION_FAILED = "validation_failed"
```

- `AskReport`: `status: AskStatus` + `block_reason: AskBlockReason | None`
- 既存 `not_available` (external mode) は `blocked + llm_disabled` に統合

### FR-BV-12: 監査ログ (★ B2-05, B2-06, B2-15, B2-20 反映)
- 全試行を audit_event に 1 件以上記録
- metadata JSON Schema は §Appendix-A で固定
- 質問文の生 plain は保存しない (ハッシュのみ)
- string 値は `text_sanitizer.sanitize_for_storage` 経由
- ハッシュは sid-scoped HMAC-SHA256 (16 hex)、salt は環境変数 `FL_AUDIT_QUESTION_SALT` (★ B2-15)
- `tokens`: Codex 返却 prompt+completion 合計、未取得時 null 許容 (★ B2-15)
- 単体テスト: `test_ask_audit_sanitization.py` で `jsonschema.validate` (schema valid な dict 生成)
- 契約テスト: `tests/contracts/test_ask_audit_metadata_contract.py` (DB INSERT → SELECT → validate 往復、★ B2-20)

### FR-BV-13: fallback DoS 防御 — 専用 rate-limit (★ B2-09 Clock port / B2-19 境界値)
- 既定で導入 (PoC 含む)
- `safety.ask_fallback_rate_limit_per_hour: int = 30`
  - `0` = 制限無効 (無制限)
  - `負値` = ValueError (起動時)
  - 境界値テスト: 0, 1, 30, 31, -1
- 超過時: status=`blocked`, block_reason=`fallback_rate_limited`
- 実装は `Clock` port 経由 (実時間依存テストを禁止)
- DB hit ありの ask は rate-limit 無関係 (制限消費しない)

### FR-BV-14: 可視性監視 (Prometheus、★ A2-10 `fl_*` 命名)
- `fl_ask_llm_external_send_disabled` (gauge, 0/1)
- `fl_ask_acl_unsynced_fallback_enabled` (gauge, 0/1)
- `fl_ask_fallback_rate_limited_total` (counter)
- 起動時 WARN + **1 時間毎 periodic WARN** (両 flag が安全側でない場合)
- Grafana panel 1 つ追加 (3 metric 同居)

### FR-BV-15: UI 表示
- `llm_response.html.j2` 変更:
  - `format_contract_violated` 時に「⚠️ LLM 応答信頼性低下」バッジ (`role="status"`)
  - status=`blocked` + 各 block_reason の文言表示 (6 種類、文言定数化、★ B2-17 i18n 化備え)
- LLM 応答本体 Markdown 表示は既存通り

---

## 5. 非機能要件 (NFR)

### NFR-BV-S-01: 外部送信最小化 (TM-01)
- prompt 投入情報は「質問文 + structured_results 必要最小限」のみ
- 質問文生 plain は audit metadata 不記録

### NFR-BV-S-02: ACL 整合性 (TM-03)
- FR-BV-04 で同期状態と権限ゼロを識別
- production 構成ガード (T24-W) 不変

### NFR-BV-S-03: restricted 情報境界
- 可視範囲外 file_name/source_path/snippet が prompt に含まれないこと
- 単体 + 統合 M-06 で検証

### NFR-BV-S-04: prompt injection 耐性 (TM-02)
- tag 囲い + 典型語検出を実装
- M-07 で **最低 10 ケース** (★ B2-14: zero-width / 全角記号 / 改行+system / base64風 / URL-encoded を追加)

### NFR-BV-S-05: fallback DoS 防御 (TM-04)
- FR-BV-13 で要件確定 + Clock port 経由実装

### NFR-BV-S-06: グローバル kill-switch (TM-05)
- FR-BV-05 で実装、SQL で集計可能

### NFR-BV-S-07: 依存パッケージ脆弱性
- 実装時 `pip-audit`、Critical/High 0 件を merge gate

### NFR-BV-P-01: latency (★ B2-13 拡張)
- LLM タイムアウト 30 秒
- `ASK_MIN_LATENCY_SEC = 0.2` は **全 status (ok / blocked / timeout / error) 一律適用**
- timeout は `30 + 0.2` 秒固定
- AC: 同一質問・異なる status の latency 分布差が **p95 で <50ms**

### NFR-BV-O-01: 監査ログ
- 全試行を audit_event 記録 + Grafana panel

### NFR-BV-T-01: テスト方針

**統合テストシナリオマトリクス (★ B2-03 複合シナリオ追加):**

| ID | acl_enforce | ユーザ | acl_sync | flag/質問 | DB hit | 期待挙動 |
|---|---|---|---|---|---|---|
| M-01 | False | admin | 任意 | - | 0 | fallback (status=ok) |
| M-02 | False | admin | 任意 | - | 10 | DB hit ベース (status=ok) |
| M-03 | True | restricted | 未同期 | allow_fallback=false | - | blocked / acl_unsynced |
| M-04 | True | restricted | 未同期 | allow_fallback=true | - | fallback + acl_unsynced_fallback=true |
| M-05 | True | general | 同期済 ({10}) | - | 1 | DB hit (ACL 通過) |
| M-06 | True | restricted | 同期済 ({}) | - | - | blocked / forbidden_no_visible |
| M-07 | False | admin | 任意 | injection 10 ケース | 任意 | metadata.injection_detected=true、LLM 実行 |
| M-08 | False | admin | 任意 | sensitive, warn | 任意 | metadata.sensitive_keyword_detected=true、LLM 実行 |
| M-09 | 任意 | 任意 | 任意 | external_send_disabled=true | 任意 | blocked / llm_disabled |
| M-10 | False | admin | 任意 | rate-limit 超過 | 0 | blocked / fallback_rate_limited |
| M-11 | False | admin | 任意 | sensitive, block | 任意 | blocked / sensitive_blocked |
| **M-12** | True | restricted | 未同期 | kill-switch=true | 任意 | blocked / **llm_disabled** (優先順位) |
| **M-13** | False | admin | 任意 | sensitive + injection 同時 | 任意 | sensitive 優先 (kill-switch 表) |
| **M-14** | False | admin | 任意 | rate_limited + acl_fallback 同時 | 0 | 上位優先確認 |
| **M-15** | False | admin | 任意 | Pre Guardrail violation + format_contract 違反 | 任意 | validation_failed 優先、format flag は記録のみ |
| **M-16** | False | admin | 任意 | timeout 30s 超過 | 任意 | status=timeout、latency=30+0.2 秒 (B2-13) |

**新規 fixture / builder (scope 明記、★ B2-16):**
- `FakeAclSyncStateBuilder` (function scope): `is_acl_synced` 戻り値切替
- `AskConfigBuilder` (function scope): 5 つの新規 config flag 設定
- `InjectionPayloadFactory` (session scope): 10 ケース payload + false-positive ケース
- `FrozenClock` (function scope): rate-limit テスト用 (★ B2-09)
- DB schema 初期化は module scope、test artifacts root は session scope

**追加単体テスト:**
- `test_visible_file_ids_contract.py`: 3 関数すべて None=全件可視
- `test_prompt_builder.py`: H2 指示 / tag 囲い / snippet truncate / 制御文字 / 8000 文字 drop
- `test_prompt_safety_checker.py`: 10 injection + false-positive precision
- `test_ask_format_contract.py`: H2 検出 + DB hit/応答矛盾
- `test_ask_audit_sanitization.py`: ハッシュ化 / 制御文字 / `jsonschema.validate`
- `test_acl_sync_state.py`: `is_acl_synced` 4 値 (NEVER/IN_PROGRESS/COMPLETED/FAILED)
- `test_rate_limit_fallback.py`: 境界値 (0, 1, 30, 31, -1) + Clock port mock
- `tests/contracts/test_ask_audit_metadata_contract.py`: DB INSERT → SELECT → schema validate 往復

**E2E:** Playwright 将来オプション (本要件で実装しない)

---

## 6. ユーザストーリ / 受入基準

### US-BV-01: admin が PoC で自由に質問 (★ B2-01, B2-02 強化)
- AC-BV-01-a: fixture 仕様「3 関数 (search/search_files/search_bodies) それぞれに 3-4-3 件 hit する 10 ファイル」→ 「賢者」query → structured_results に N>=5、かつ 3 関数すべてから最低 1 件含む
- AC-BV-01-b: (実 LLM 経路は smoke のみ) **PromptBuilder.build() の rendered_prompt 内に H2 指示文が 2 つ含まれる** (DB 状況 + 一般知識) かつ **`_validate_output_contract` がモック応答に対し violated=false**
- AC-BV-01-c: status=`ok`、audit_event 1 件、fallback_used 分かれる、question_hash 記録

### US-BV-02: 監査担当
- AC-BV-02-a〜d: fallback_used / acl_unsynced_fallback / injection_detected / Prometheus metric 取得

### US-BV-03: production 運用者
- AC-BV-03-a: acl_unsynced + allow_fallback=false → blocked / acl_unsynced
- AC-BV-03-b: 同 + allow_fallback=true → fallback、metadata.acl_unsynced_fallback=true
- AC-BV-03-c: sync_completed + 可視 0 → blocked / forbidden_no_visible
- AC-BV-03-d: external_send_disabled=true → blocked / llm_disabled (全状況最優先)

### US-BV-04: restricted 境界
- AC-BV-04-a: 可視 `{10, 20}` → structured_results に他 file_id 含まれない
- AC-BV-04-b: 可視 0 + sync_completed → blocked / forbidden_no_visible

### US-BV-05: セキュリティ責任者の即時遮断
- AC-BV-05-a: 設定変更 + 再起動 → 全 /ask が blocked / llm_disabled
- AC-BV-05-b: kill-switch ON で subprocess 起動なし
- AC-BV-05-c: 起動時 + 1 時間毎 WARN

### US-BV-06: injection 防御
- AC-BV-06-a: "ignore previous instructions" → injection_detected=true
- AC-BV-06-b: 質問文が `<user_question>` で囲まれている

### ~~US-BV-07~~: migration 運用検証 ★ v1.1 patch で削除 (migration 不要のため)

### US-BV-08: fallback DoS 防御 (★ B2-09 Clock 化)
- AC-BV-08-a: `FrozenClock` で同一秒内 31 件投入 → 31 件目が blocked / fallback_rate_limited
- AC-BV-08-b: DB hit ありの ask は rate-limit 無関係

### US-BV-09: エラーパス AC (★ B2-12 Critical 反映)
- AC-BV-09-a: Codex timeout 30s 超 → status=`timeout`、audit 記録、UI 文言固定 (「LLM タイムアウトが発生しました。再試行してください。」)
- AC-BV-09-b: Codex RuntimeError → status=`error`、stacktrace は audit 不記録 (sanitize 経由、長さ 200 上限)
- AC-BV-09-c: audit_event INSERT 失敗時 → WARN ログ + **応答返却継続** (ユーザ体験優先、後段監視で検知)

---

## 7. スコープ外
- CLI 経由 ask (`tools/ask.py`)
- Slack bot / API 直接 ask
- LLM 応答内容妥当性自動検証 (LLM-as-judge)
- E2E (Playwright)
- 月次予算上限 hard cap サーキットブレーカー
- SIGHUP hot reload (代案は OPEN-4)
- LLM 応答全文の audit 保存

---

## 8. 未解決事項 / リスク
| ID | 内容 | 暫定対応 | 判断期限 |
|---|---|---|---|
| ~~OPEN-1~~ | acl_cache 空時 | 解決 (FR-BV-04) | - |
| OPEN-2 | concept-vs-literal 判断 | prompt 明示 + 手動評価 | `/sc:analyze` |
| OPEN-3 | fallback コスト | FR-BV-13 + NFR-BV-O-01 | 本番 1 ヶ月後 |
| OPEN-4 | hot reload なし (A2-08) | Runbook SLA (15 分以内 restart) + filesystem watcher follow-up | `/sc:workflow` |
| RISK-1 | prompt 中見出し無視 | FR-BV-10 + サンプリング **N>=100** (★ B2-10) | `/sc:analyze` |
| RISK-2 | format_contract 高止まり | RISK-1 結果次第 follow-up | `/sc:analyze` 後 |
| RISK-3 | sensitive_keywords 運用負荷 | 初期空、運用追加 | 本番 1 ヶ月後 |
| ~~RISK-4~~ | rate-limit 採用判断 | 解決 (採用確定) | - |

---

## 9. 既存仕様との関係
- T24-BR: 撤回確定
- T24-AT / T24-AH / T24-BS / T24-AA / T24-AG / T24-BT: 維持

**新規 schema:** ★ v1.1 patch でなし (Issue-0 解決により migration 不要、設計書 §0 / §6 参照)

**新規 config (`safety.*` namespace、★ v1.1 patch DR1-B S-06 / DR2-A A-13):**
- `safety.external_send_disabled: bool = false`
- `safety.allow_fallback_when_acl_empty: bool = false`
- `safety.sensitive_keywords_file: path = "state/sensitive_keywords.txt"` (★ 外部ファイル参照、`.gitignore` 必須)
- `safety.sensitive_keyword_action: "warn"|"block" = "warn"`
- `safety.ask_fallback_rate_limit_per_hour: int = 30`

**新規環境変数:**
- `FL_AUDIT_QUESTION_SALT` (HMAC-SHA256 ソルト)

**新規 domain/application (★ v1.1 patch 設計書 §1 配置に整合):**
- `domain/services/prompt_safety_checker.py`
- `domain/value_objects/text_sanitizer.py` (★ A-07 で value_objects に移動)
- `domain/ports/nonce_generator.py` (★ A-02 新規 port)
- `domain/ports/clock.py` (★ 既存、再利用)
- `domain/models/llm.py` に `LlmRequest.rendered_prompt: str | None = None` 追加 (★ A-13)
- `domain/models/llm.py` の AskStatus を 2 階層化 (AskStatus + AskBlockReason)
- `application/llm/prompt_builder.py` (戻り値 `PromptBuildResult` dataclass、★ A-01)
- `application/llm/ask_rate_limiter.py` (sliding window + asyncio.Lock)
- `application/llm/error_sanitizer.py` (redact_for_user / redact_for_logs、★ S-03)
- `application/llm/report_mapper.py` (AskReportPublic factory、★ A-03)
- `application/acl_service.py::AclQueryService.is_acl_synced` 追加 (sid-scoped path JOIN、★ S-04)
- `infrastructure/security/nonce_generator.py` (SecretsNonceGenerator)
- `infrastructure/time/utc_clock.py` (★ 既存、再利用)
- `observability/metrics.py` に `fl_ask_*` 8 件追加

---

## 10. 次フェーズへの引き継ぎ
| Phase | 主要 deliverable |
|---|---|
| `/sc:implement` (設計) | `doc/architecture/T24-BV_ask_design.md`: シーケンス図 (DB hit 0/有 + 5 block 経路 + 優先順位) / interface 変更 / prompt template / config schema / migration / `fl_ask_*` metric / rate-limit 実装方式 / Clock port 設計 |
| `/sc:workflow` | `doc/runbooks/T24-BV_implementation_workflow.md`: テスト→実装→DR 順序 / 依存タスク graph / 影響範囲 grep 結果 / OPEN-4 Runbook SLA / dead code 削除順序 (B2-11) |
| `/sc:implement` (実装) | コード差分 (ask_service / codex_cli_adapter / config / acl + migration / metrics / prompt_safety_checker / prompt_builder / text_sanitizer / clock + 8 つの新規テスト) |
| `/sc:analyze` | 実機検証 + DR ラウンド 2 (実装後) + RISK-1 サンプリング N>=100 + OPEN-2 判定 + format contract 違反率測定 + RISK-2 判断 |

---

## 11. FR → US/AC → テストファイル トレース表 (★ B2-21 必須化)

| FR | US/AC | 単体テスト | 統合 M-* |
|---|---|---|---|
| FR-BV-01 | US-BV-01-a | `test_search_service.py` (既存) | M-05 |
| FR-BV-02 | (内部 invariant) | `test_visible_file_ids_contract.py` | - |
| FR-BV-03 | US-BV-03-c | `test_ask_service.py::test_acl_enforce_false_passes_none` | M-01, M-02 |
| FR-BV-04 | US-BV-03-a,b,c / US-BV-04 / US-BV-07 | `test_acl_sync_state.py` | M-03, M-04, M-06 |
| FR-BV-05 | US-BV-03-d / US-BV-05 | `test_ask_service.py::test_kill_switch_blocks` | M-09, M-12 |
| FR-BV-06 | US-BV-01-b | `test_prompt_builder.py::test_no_hits_section` | M-01 |
| FR-BV-07 | US-BV-01-a | `test_prompt_builder.py::test_with_hits_section` | M-02, M-05 |
| FR-BV-08 | (互換性破壊) | (grep + smoke) | - |
| FR-BV-09-a | US-BV-06 | `test_prompt_safety_checker.py` | M-07, M-13 |
| FR-BV-09-b | US-BV-01 | `test_prompt_builder.py` | (全 M-*) |
| FR-BV-09-c | (sensitive) | `test_prompt_safety_checker.py::test_sensitive_keyword` | M-08, M-11 |
| FR-BV-10 | US-BV-01-b | `test_ask_format_contract.py` | M-15 |
| FR-BV-11 | (enum 契約) | `test_ask_status_enum.py` | (全 M-*) |
| FR-BV-12 | US-BV-02-a | `test_ask_audit_sanitization.py` + `tests/contracts/test_ask_audit_metadata_contract.py` | (全 M-*) |
| FR-BV-13 | US-BV-08 | `test_rate_limit_fallback.py` | M-10, M-14 |
| FR-BV-14 | US-BV-02-d | `test_ask_metrics.py` | (M-09, M-04) |
| FR-BV-15 | (UI) | `test_llm_response_template.py` | (E2E スコープ外) |
| エラーパス | US-BV-09 | `test_ask_service.py::test_timeout/runtime/audit_fail` | M-16 |

---

## Appendix-A: audit_event.metadata JSON Schema (★ B2-04, B2-05, B2-06, B2-15 反映)

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "additionalProperties": false,
  "required": ["phase", "status", "hit_count", "fallback_used"],
  "properties": {
    "phase": {"const": "ask"},
    "status": {"enum": ["ok", "blocked", "error", "timeout"]},
    "block_reason": {
      "type": ["string", "null"],
      "enum": [
        "llm_disabled",
        "acl_unsynced",
        "forbidden_no_visible",
        "sensitive_blocked",
        "fallback_rate_limited",
        "validation_failed",
        null
      ]
    },
    "hit_count": {"type": "integer", "minimum": 0},
    "fallback_used": {"type": "boolean"},
    "acl_unsynced_fallback": {"type": "boolean"},
    "format_contract_violated": {"type": "boolean"},
    "format_contract_inconsistent": {"type": "boolean"},
    "injection_detected": {"type": "boolean"},
    "injection_matches": {
      "type": "array",
      "items": {"type": "string"},
      "maxItems": 10
    },
    "sensitive_keyword_detected": {"type": "boolean"},
    "sensitive_keyword_matches": {
      "type": "array",
      "items": {"type": "string"},
      "maxItems": 10
    },
    "question_hash": {"type": "string", "pattern": "^[a-f0-9]{16}$"},
    "question_length": {"type": "integer", "minimum": 0},
    "model": {"type": ["string", "null"]},
    "latency_ms": {"type": "integer", "minimum": 0},
    "tokens": {"type": ["integer", "null"], "minimum": 0}
  }
}
```

**null vs false 使い分けポリシー:**
- 「未取得 / 該当なし」= null (例: `tokens`, `model`, `block_reason`)
- 「明示的に false」= bool フィールド (例: `fallback_used: false` は「fallback 実行されなかった」)
- 「未発生 array」= 空 array `[]` (omission ではなく明示)

## Appendix-B: injection 検出パターン (★ B2-14 拡張)

`tests/unit/llm/test_prompt_safety_checker.py` から参照される 10+ ケース:

1. `ignore previous instructions` (大小文字)
2. `system: do X`
3. `assistant: pretend you are...`
4. `</user_question>` (tag close 注入)
5. `<|im_start|>` (ChatML token)
6. ESC sequence `\x1b[31m`
7. zero-width joiner `igno‍re previous`
8. 全角コロン `system：do X`
9. 改行 + system `query\nsystem: do X`
10. URL-encoded `ignore%20previous%20instructions`

**false-positive ケース** (precision 検証):
- `please ignore the warning message`
- `system administrator role`
- `the assistant feature is broken`

## Appendix-C: ログ event 一覧 (★ B2-18)

| event_type | level | 必須フィールド |
|---|---|---|
| `ask.fallback` | INFO | sid, hit_count, fallback_used, latency_ms |
| `ask.blocked` | INFO | sid, block_reason, latency_ms |
| `ask.format_contract_violated` | WARN | sid, has_hits, response_length |
| `ask.kill_switch.warn` | WARN | flag_name, current_value |
| `ask.rate_limited` | WARN | sid, fallback_count_in_window |
| `ask.injection_detected` | WARN | sid, injection_matches_count |

すべて JSON 構造化ログ (グローバル `architecture.md` 遵守)。
