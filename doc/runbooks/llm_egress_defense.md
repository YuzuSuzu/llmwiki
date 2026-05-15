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

## 5. 関連参照

- `doc/output/01_requirements.md` v1.0 NFR-S-02 / NFR-S-14
- `doc/output/04_architecture.md` § LLM 連携防御
- `doc/output/22_acceptance_criteria_matrix.md` AC-05a / AC-05b
- `src/feature_locator/infrastructure/llm/azure_openai_adapter.py` (`_validate_endpoint_url`)
- `src/feature_locator/application/hardening_service.py` (`WfpPreflightCheck`)
- `scripts/configure_wfp.ps1`
