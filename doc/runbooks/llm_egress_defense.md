# LLM Egress 二重防御 (NFR-S-02) — 運用 Runbook

最終更新: 2026-05-15 (T17 H-4)
適用範囲: Feature Locator 本番 / ステージング / 開発環境
関連要件: NFR-S-02 (LLM 送出制御), NFR-S-14 (TLS 強制), NFR-S-20 (機密ハッシュ化)
関連 AC: AC-05a (external mode 強制), AC-05b (Pre/Post guardrail)
監査担当向け: T20 監査レビュー前に本ドキュメントを確認のこと

---

## 1. 二重防御 (L1 / L2) の構造

Feature Locator は LLM 連携時に「許可リスト外の送出先」をブロックするため、独立した 2 層の防御を実装する。**L1 と L2 はそれぞれ単独でも遮断可能**な独立統制であり、片方が外れても他方で防御が成立する。

```
[ AskService (application 層) ]
        |
        v
[ LlmAdapter (domain.ports / infrastructure.llm.AzureOpenAIAdapter) ]
        |  --- L2 (Adapter URL 検証, R2-M-1) ---
        |     - endpoint scheme=https を強制
        |     - host が allowlist (FL_AZURE_OPENAI_ALLOWED_HOSTS) に一致しないと
        |       RuntimeError で送出前に拒否
        v
[ OS ソケット / TCP ]
        |  --- L1 (Windows Filtering Platform, WFP allowlist) ---
        |     - feature_locator プロセスの outbound TCP 443 を
        |       (Azure OpenAI tenant の IP / FQDN 集合) のみに限定
        |     - scripts/configure_wfp.ps1 が runtime ポリシーを設定
        |     - WfpPreflightCheck が起動時に L1 設定の存在を確認
        v
[ Azure OpenAI tenant ]
```

| 層 | 実装場所 | 防御対象 | 検知方法 |
|---|---|---|---|
| L1 (WFP) | `scripts/configure_wfp.ps1` + Windows OS フィルタ | Process-level outbound 制御。Adapter をバイパスする直 HTTP / SDK 呼出 / debug ツール経由を遮断 | `Get-NetFirewallRule -DisplayName 'feature_locator_*'` / `WfpPreflightCheck` |
| L2 (Adapter URL 検証) | `src/feature_locator/infrastructure/llm/azure_openai_adapter.py` の `_validate_endpoint_url` | アプリ層誤設定 / 構成ミス。誤った endpoint (open.ai 等) を `endpoint=` で渡しても起動時に拒否 | 起動時 RuntimeError → audit_log 監視 |

## 2. 障害シナリオ別の防御挙動

| シナリオ | L1 単独 | L2 単独 | 二重防御 |
|---|---|---|---|
| WFP ルール削除 (運用ミス) | 抜ける | 防御 | 防御 (L2 のみで成立) |
| Adapter コードに任意 URL を流し込むパッチ (内部脅威) | 防御 | 抜ける | 防御 (L1 のみで成立) |
| OS 全体プロキシ経由でリダイレクト | 防御 (allowlist 外) | 防御 (URL 一致しない) | 防御 |
| 開発端末で `.env` に open.ai endpoint を誤設定 | 防御 | 防御 (起動拒否) | 防御 (二重で即時露見) |

## 3. 起動時 Preflight (WfpPreflightCheck)

- `feature_locator` 起動シーケンスは `application/hardening_service.py` の `WfpPreflightCheck` を実行する。
- WFP ルールセット存在の事前検証で、L1 が「設定されていない状態」での起動を防ぐ。
  - PASS: WFP ルールが存在し allowlist に Azure OpenAI tenant IP/FQDN が含まれる
  - FAIL: ルール未設定 / allowlist が空 → 起動継続不可
  - WARN: allowlist に未承認エントリ混入 → audit_log にイベント記録 + 起動継続 (運用判断)
- 本番 (`FL_ENV=production`) では FAIL/WARN を厳格化する (T20 で確認)。

## 4. 監査担当向け確認手順 (T20)

1. **L1 設定の確認**
   ```powershell
   Get-NetFirewallRule -DisplayName 'feature_locator_*' | Format-Table DisplayName,Action,Direction,Enabled
   Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule (Get-NetFirewallRule -DisplayName 'feature_locator_*')
   ```
   - すべて `Action=Allow` で outbound、`feature_locator.exe` (または python.exe + 起動引数) のみ。

2. **L2 設定の確認**
   - `config.yaml` の `llm.azure_endpoint` および `FL_AZURE_OPENAI_ENDPOINT` 環境変数が `https://*.openai.azure.com/` の社内承認 tenant FQDN に一致すること。
   - `FL_AZURE_OPENAI_ALLOWED_HOSTS` 環境変数 (任意) に追加 host が登録されている場合は社内変更管理票と紐づくこと。
   - 起動ログに `azure_openai_adapter: endpoint validated` が記録されていること (R2-M-1)。

3. **二重防御の整合性**
   - L1 allowlist host と L2 endpoint host が一致する。
   - `audit_log` の `action='ask'` で `metadata.model` が承認 deployment と一致する。
   - `WfpPreflightCheck` の最新実行ログ (logs/run_logs/) で PASS 判定が出ている。

4. **故意の不一致テスト (年次)**
   - L1 を一時無効化 → L2 で起動拒否されることを確認 (RuntimeError + audit_log の `app_startup_failed`)。
   - L2 を一時バイパス (テスト用 Adapter) → L1 で TCP 拒否されることを確認 (`Get-NetFirewallSecurityFilter` の deny カウントが増える)。

## 5. LLM mode 別の使い方 (T24-BY 追記)

`config.yaml` の `llm.mode` で挙動を切替える。本番では egress 防御 (L1/L2) が
有効な mode を選ぶこと。各 mode の概要:

| mode | egress 先 | 用途 | 必要設定 | デフォルト |
|------|----------|------|----------|----------|
| `external` | なし | サーバ側 LLM 呼出禁止 (AC-05a)。Codex CLI をユーザが別途使う | なし | - |
| `embedded` | Azure OpenAI tenant | 本番 (NFR-S-02 / L1+L2 防御済) | `FL_AZURE_OPENAI_ENDPOINT` / `FL_AZURE_OPENAI_API_KEY` | - |
| `codex_cli` | OpenAI 経由 | 開発 / PoC (PC ローカル codex CLI 経由) | `codex` バイナリ PATH + `codex login` | ✅ |
| `openai_api` | `api.openai.com` | 開発 / PoC で codex CLI が指示遵守しない場合の代替 (T24-BY) | `FL_OPENAI_API_KEY` | - |
| `none` | なし | LLM 機能停止 (テスト / メンテナンス) | なし | - |

### 5.1 OpenAI API mode への切替 (T24-BY)

codex CLI が prompt 内 `# 検索結果` セクションを誤認識して要約 (`=== SUMMARY ===`)
を生成しないケースの代替経路。OpenAI 公式 API (`api.openai.com`) を直接叩く
ことで JSON モードによる構造化応答を強制し、Hybrid Composition の要約セクションを
信頼性高く生成する。

**有効化手順:**

1. `.env` (gitignore 済) に API key を追加:
   ```
   FL_OPENAI_API_KEY=sk-xxxx...
   ```
   - 環境変数名は `config.yaml` の `llm.openai_api_key_env` で変更可能
   - **`.env` は絶対に commit しないこと** (CLAUDE.md / .gitignore で多重防御済)

2. `state/config.yaml` で mode を切替え:
   ```yaml
   llm:
     mode: "openai_api"          # codex_cli → openai_api に変更
     openai_model: "gpt-4o-mini" # オプション (デフォルト gpt-4o-mini)
   ```

3. サーバ再起動:
   ```powershell
   # 既存プロセス停止 (PID は netstat で取得)
   netstat -ano | Select-String ":8443"
   Stop-Process -Id <PID> -Force

   # 起動
   .venv\Scripts\python.exe -m feature_locator.cli serve --host 127.0.0.1 --port 8443
   ```

4. 動作確認:
   - ブラウザで `http://127.0.0.1:8443/ask` を開き、質問を送信
   - 応答に `## DB内情報` + `## Codex cli情報` の両セクションが表示され、
     各 hit に「要約:」行が追加されれば成功
   - 失敗時はログに `openai api http error` / `OpenAI API HTTP 401` などが出る

**デフォルトに戻す方法:**

- `state/config.yaml` の `llm.mode` を `codex_cli` (または `external`) に戻して再起動。
- `.env` の `FL_OPENAI_API_KEY` を削除しても codex_cli mode なら影響なし。

**セキュリティ:**

- egress 先は `api.openai.com` (port 443) のみ。adapter 内 `_validate_url` で
  scheme=https / host=api.openai.com / userinfo 禁止を厳格検証 (T24-BY)。
- 本 mode は **OpenAI に外部送信** するため、社内機密データを target_roots に
  含めた状態での使用は禁止 (NFR-S-02 違反)。PoC / 検証用途のみ。
- 本番展開時は `embedded` (Azure OpenAI) に切替えること。
- API key は環境変数経由のみ受付 (config に直書き不可)。
- kill-switch (`config.safety.external_send_disabled`) は T24-BW で実装予定。

### 5.2 mode 切替時の audit log

- `audit_log.action='ask'` の `metadata.model` に実モデル名 (`gpt-4o-mini` 等) が記録される。
- mode 切替後は数件のテスト呼出で `metadata.model` が期待値か確認すること。

## 6. 関連参照

- `doc/output/01_requirements.md` v1.0 NFR-S-02 / NFR-S-14
- `doc/output/04_architecture.md` § LLM 連携防御
- `doc/output/22_acceptance_criteria_matrix.md` AC-05a / AC-05b
- `src/feature_locator/infrastructure/llm/azure_openai_adapter.py` (`_validate_endpoint_url`)
- `src/feature_locator/infrastructure/llm/openai_api_adapter.py` (`_validate_url`, T24-BY)
- `src/feature_locator/infrastructure/llm/codex_cli_adapter.py` (T24-AD)
- `src/feature_locator/application/hardening_service.py` (`WfpPreflightCheck`)
- `scripts/configure_wfp.ps1`
