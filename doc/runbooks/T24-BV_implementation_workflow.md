# T24-BV /ask 改善 実装ワークフロー

| 項目 | 値 |
|---|---|
| Task ID | T24-BV |
| Status | **v1.0 確定** (DR1-A 16 + DR1-B 12 + DR2-A 11 + DR2-B 12 = 51 件反映後) |
| Date | 2026-05-25 |
| 要件書 | `doc/requirements/T24-BV_ask_improvement.md` v1.1 (commit `b0a8828`) |
| 設計書 | `doc/architecture/T24-BV_ask_design.md` v1.0 (commit `398e826`) |
| Phase | `/sc:workflow` 完了、次は `/sc:implement` (実装) |
| 改訂履歴 | v0.1 → v0.2 (DR1-A devops 16) → v0.3 (DR1-B security 12) → v0.4 (DR2-A backend 11) → **v1.0** (DR2-B quality 12 確定) |

## 目次 (★ DR2-A BA-11)
- §-1 Workflow Approval Gate (★ DR2-B B2-12)
- §0 Definition of Ready + timing matrix (★ DR2-B B2-07)
- §1 PR 構成 (PR-1a / PR-1b / PR-2 / PR-3)
- §2 依存タスク graph
- §3-4 TDD per-step + テスト 4 phase
- §5 CI 統合 (既存 ci.yml への diff)
- §6 動作確認 + evidence 保存 (★ B2-04)
- §7 ロールバック + 復旧確認チェックリスト (★ B2-05)
- §8 OPEN-4 SLA
- §9 PR レビュー観点 (CODEOWNERS で 3 role 分担、★ B2-06)
- §11 W-RISK 全 15 件 一覧 (★ BA-09)
- §12-18 Secret / 運用 / payload / audit / Bandit / 自動 kill-switch / PID file
- §19 実装者クイックスタート + PR template Appendix (★ BA-11 / B2-11)

---

## §-1 Workflow Approval Gate (★ DR2-B B2-12 Critical)

本 workflow v1.0 → PR-1a 着手解禁の **必須ゲート**:

| 条件 | 確認方法 |
|---|---|
| DR2 で Critical/High 0 件 | 本 doc §改訂履歴で DR ラウンド完了確認 |
| architect + security + QA + devops の 4 role approve | GitHub PR review or doc PR comment |
| 要件書 v1.1 + 設計書 v1.0 + workflow v1.0 全て status=Approved | 各 doc 冒頭 Status 確認 |
| Critical 3 件解消 (B2-01/B2-05/B2-12 + BA-01/BA-03) | 本 v1.0 で全件反映済み |

上記すべて満たして v1.0 commit → PR-1a 着手解禁。

---

## 0. Definition of Ready (DoR) — 実装フェーズ着手前チェック

実装 PR-1 着手前に以下すべて ✅ を確認:

**ドキュメント読了:**
- [ ] 要件書 v1.1 commit `b0a8828` 読了 (FR-BV-01〜15)
- [ ] 設計書 v1.0 commit `398e826` 読了 (§0/§3/§9/§17)

**既存コード調査:**
- [ ] `application/llm/ask_service.py` / `infrastructure/llm/codex_cli_adapter.py`
- [ ] `domain/ports/clock.py` + `infrastructure/time/utc_clock.py` (既存、再利用)
- [ ] `application/acl_service.py` + `observability/metrics.py`
- [ ] `.github/workflows/ci.yml` (★ A-03: 既存 7 job + notify-failure 確認)

**Baseline 計測 (★ A-07):**
- [ ] `/ask` の現状 p50/p95 latency を計測 → `doc/benchmarks/T24-BV_baseline.json` に commit
- [ ] 計測スクリプト: `scripts/bench_ask_baseline.py` を新設 (PR-1 着手前 commit)

**環境セットアップ (★ A-14/A-15/A-16):**
- [ ] `python -c "import secrets; print(secrets.token_hex(32))"` で `FL_AUDIT_QUESTION_SALT` 生成、`.env` に追記
- [ ] `pip show pytest-benchmark` 確認、無ければ `pyproject.toml [dev]` に追加 commit
- [ ] `state/sensitive_keywords.txt` (空ファイル、`.gitignore` 追加済) 作成
- [ ] `state/sensitive_keywords.template.md` (★ A-11: 実キーワード 0 件、説明文のみ) commit
- [ ] `state/config.yaml.bak` バックアップ作成
- [ ] `scripts/setup_T24-BV_env.ps1` 作成 (環境変数生成 + ファイル準備自動化)

**CI 準備 (★ A-03):**
- [ ] `.github/workflows/ci.yml` の `notify-failure.needs:` リストに `test-contract` / `test-benchmark` / `security-scan` を追加する PR を **先行 merge** (空 job でも可、ハンドシェイク確保)
- [ ] PR template `.github/pull_request_template.md` に T24-BV checkbox 追加 (★ A-10)

**サーバ準備:**
- [ ] CI が green (現 main: commit `b0a8828`)
- [ ] サーバ停止確認 (port 8443 リッスンなし)

### 0.1 DoR Evidence (★ DR2-B B2-01 Critical)

DoR 完了を `doc/runbooks/T24-BV_DoR_evidence.md` に必須 commit:
- 各 checkbox item に commit hash / 実行ログ抜粋 / スクリーンショット添付
- PR-1a の PR description 冒頭に link 必須
- CI で `grep "T24-BV_DoR_evidence" PR_BODY` が pass しないと merge 不可

### 0.2 Timing Matrix (★ DR2-B B2-07)

| 項目 | DoR | PR-1a | PR-1b | PR-2 | PR-3 | deploy |
|---|---|---|---|---|---|---|
| §0 ドキュメント読了 | ✅ | | | | | |
| §0 baseline 計測 | ✅ | | | | | |
| §12 Secret Inventory | ✅ | | | | | ✅ |
| §13 運用セキュリティ確認 | ✅ | | | | | ✅ |
| §14 ペネトレ payload set | | ✅ | | | | |
| §15 audit no-plaintext test | | | ✅ | | | |
| §16 Bandit + pip-audit | | ✅ | | | | |
| §17 auto kill-switch (opt-in) | | | | | | follow-up T24-BW |
| §18 PID file 方式 | | | | | | follow-up T24-BW |

★ scope in/out (DR2-B B2-09): auto-kill-switch / PID file は本要件 **out**、follow-up T24-BW で扱う。

---

## 1. PR 構成と commit ポイント

設計書 §9 expand-contract pattern に基づき、★ DR1-A A-01 で **PR-1 を水平 2 分割**:

| PR | 名称 | 目的 | 主要 commit |
|---|---|---|---|
| PR-1a | T24-BV-expand-domain | domain + value_objects + config 基盤 | 5 commit |
| PR-1b | T24-BV-expand-app | application + api + observability | 5 commit |
| PR-2 | T24-BV-switch | 旧 no_results → 新 blocked 経路に切替 | 4-5 commit |
| PR-3 | T24-BV-contract | NO_RESULTS enum / template 旧分岐の最終削除 | 2-3 commit |

PR-1a merge 後に PR-1b 着手 (config-first により signature/test fixture が安定、★ A-02 Critical 反映)。

### 1.1 PR-1a (expand-domain) commit list (★ DR2-A BA-01/BA-03/BA-04)

| # | commit message | 内容 | テストファイル |
|---|---|---|---|
| 1 | `feat(domain): T24-BV TextSanitizer (value_objects)` | sanitize_for_prompt / sanitize_for_storage / escape_tag_boundaries | `tests/unit/domain/test_text_sanitizer.py` |
| 2 | `feat(config): T24-BV safety namespace 5 keys + template sync` (★ BA-03) | SafetyConfig dataclass、yaml schema、`state/config.yaml.template.yaml` + `scripts/sync_config_schema.py` 同時更新 | `tests/unit/test_config_safety.py` |
| 3 | `feat(domain): T24-BV PromptSafetyChecker + 15 patterns (5 ja 含)` | injection 検出 + sensitive_keyword | `tests/unit/domain/test_prompt_safety_checker.py` |
| 4 | `feat(domain): T24-BV AskStatus + AskBlockReason + minimal handler stub` (★ BA-01) | enum + display_message_ja + handler に stub 経路追加 (1a 単独 merge でも dead reference 化しない) | `tests/contracts/test_ask_block_reason_completeness.py` |
| 5 | `feat(domain): T24-BV NonceGenerator port + SecretsNonceGenerator` | port + infrastructure 実装 | `tests/unit/infrastructure/test_nonce_generator.py` |
| 6 | `feat(domain): T24-BV IncidentLogger.subscribe port (no-op)` (★ BA-04) | 自動 kill-switch follow-up T24-BW の足場、no-op subscriber 1 件 | `tests/unit/domain/test_incident_subscribe_port.py` |

### 1.2 PR-1b (expand-app) commit list (PR-1a merge 後着手)

| # | commit message | 内容 | テストファイル |
|---|---|---|---|
| 1 | `feat(application): T24-BV error_sanitizer (redact_for_user/logs)` | allow-list 反転 | `tests/unit/llm/test_error_sanitizer.py` |
| 2 | `feat(application): T24-BV PromptBuilder + PromptBuildResult` | rendered_prompt 構築 | `tests/unit/llm/test_prompt_builder.py` |
| 3 | `feat(application): T24-BV AskRateLimiter (sliding window + asyncio.Lock)` | fallback DoS 防御 | `tests/unit/llm/test_rate_limit_fallback.py` |
| 4 | `feat(application): T24-BV is_acl_synced (sid-scoped path JOIN)` | ACL 同期判定 | `tests/contracts/test_is_acl_synced_partial.py` |
| 5 | `feat(api): T24-BV new blocked/timeout 経路 (旧 no_results 併存)` | handler + template 新分岐追加、AskReportPublic mapper | `tests/unit/api/test_ask_handler.py` |

各 commit の DoD: テスト追加 + 該当機能実装 + `pytest tests/unit tests/contracts -q` green。

### 1.2 PR-2 (switch) commit list

| # | commit message | 内容 |
|---|---|---|
| 1 | `feat(application): T24-BV AskService 新 ask flow (旧 no_results ガード削除)` | _ask_inner を §2.4 疑似コード通りに書換、PromptBuilder 経由 |
| 2 | `feat(api): T24-BV handler/template の no_results 分岐削除` | blocked 経路に統一 |
| 3 | `feat(llm): T24-BV LlmRequest.rendered_prompt 必須化 + codex_cli_adapter._build_prompt 削除` | 旧 _build_prompt を git rm |
| 4 | `feat(observability): T24-BV fl_ask_* metric 8 件追加 + Grafana panel` | kill-switch / fallback / format_contract |
| 5 | `test(integration): T24-BV M-01〜M-16 統合テスト追加` | NFR-BV-T-01 マトリクス全件 |

DoD: PR-1 完了後ベース、`pytest tests/ -q` 全 green。

### 1.3 PR-3 (contract) commit list

| # | commit message | 内容 |
|---|---|---|
| 1 | `chore(api): T24-BV AskStatus.NO_RESULTS enum 完全削除` | schemas/ask.py から削除 |
| 2 | `test: T24-BV 旧 no_results テスト最終削除` | test_ask_service.py の T24-BR テスト削除 |
| 3 | `docs(adr): T24-BV ADR-018 is_acl_synced sid-scoped path JOIN` | ADR 起票 (DR1-B S-11) |

DoD: dead branch 完全消滅、`pytest tests/ -q` 全 green。

---

## 2. 依存タスク graph

```
                     ┌─ TextSanitizer (1) ──┐
                     │                       │
                     ▼                       ▼
        PromptSafetyChecker (2)        PromptBuilder (6) ◀─── NonceGenerator (4)
                     │                       │
                     │              ┌────────┴──────── error_sanitizer (5)
                     │              │
                     ▼              ▼
              AskStatus/Reason (3)──▶ AskRateLimiter (7) ◀── (既存) Clock port
                                     │
                                     ▼
                          is_acl_synced (8) ◀── (既存) AclQueryService
                                     │
                                     ▼
                           SafetyConfig (9)
                                     │
                                     ▼
                      api handler + template 新分岐 (10) [PR-1 完]
                                     │
                                     ▼
                         AskService 新 flow (PR-2 #1)
                                     │
                                     ▼
                      no_results 分岐削除 (PR-2 #2-3)
                                     │
                                     ▼
                         metric + integration test (PR-2 #4-5)
                                     │
                                     ▼
                    NO_RESULTS enum 完全削除 (PR-3 #1-2)
                                     │
                                     ▼
                         ADR-018 docs (PR-3 #3)
```

- PR-1 内: (1)→(2)→(3)→(4)→(5)→(6)→(7)→(8)→(9)→(10) の topological order
- PR-1 完了後に PR-2 着手 (中間 main を本番反映しても safe: 旧と新 併存)
- PR-2 完了後に PR-3 着手 (旧 dead code 削除)

---

## 3. TDD per-step DoD (★ DR2-A BA-10 stash 廃止 / DR2-B B2-02)

各 commit は以下の **stash 不使用フロー** (pre-commit hook 衝突回避):

```
1. test ファイル (新規) を編集、実装ファイルは未編集
2. pytest -q で該当 test の red を確認 (実装ファイル未編集なので fail)
3. 実装ファイル編集
4. pytest -q で all green
5. git add <test 新規> <実装> → 1 commit
```

**per-commit DoD (★ B2-02 強化):**
- [ ] `pytest -q` green
- [ ] `ruff check <changed>` (差分のみ)
- [ ] `mypy <changed>` (差分のみ)
- [ ] `pytest --cov=<changed> --cov-fail-under=85` (差分カバレッジ 85% 以上)

**PR 単位の DoD:**
- [ ] 全 commit が個別に上記 per-commit DoD pass
- [ ] PR 末で `pytest tests/ -q` 全 green (regression なし)
- [ ] ruff / mypy check 全域 pass
- [ ] CI green (10 job)
- [ ] PR description に「該当 FR-BV-NN / AC-BV-NN」記載
- [ ] PR description に「ロールバック手順」明記 (設計書 §17 参照)
- [ ] PR description に DoR evidence link 必須 (★ B2-01)

---

## 4. テスト pass 基準 (phase 別)

### 4.1 phase: unit
- 配置: `tests/unit/`
- 全 commit で実行: `pytest tests/unit -q`
- 新規追加: 9 ファイル (`test_text_sanitizer.py` / `test_prompt_safety_checker.py` / `test_prompt_builder.py` / `test_error_sanitizer.py` / `test_rate_limit_fallback.py` / `test_nonce_generator.py` / `test_config_safety.py` / `test_ask_handler.py` / `test_ask_format_contract.py`)

### 4.2 phase: integration
- 配置: `tests/integration/`
- PR-2 #5 で全 16 シナリオ (M-01〜M-16) 追加
- 実行: `pytest tests/integration -q`

### 4.3 phase: contract
- 配置: `tests/contracts/`
- marker: `pytestmark = pytest.mark.contract`
- 新規: `test_visible_file_ids_contract.py` / `test_ask_audit_metadata_contract.py` / `test_acl_cache_invariant.py` / `test_ask_block_reason_completeness.py` / `test_is_acl_synced_partial.py` / `test_audit_schema_self.py` (6 ファイル)
- 実行: `pytest tests/contracts -q -m contract`

### 4.4 phase: benchmark
- 配置: `tests/benchmark/`
- marker: `pytestmark = pytest.mark.benchmark`
- performance budget (D-RISK-9): `ASK_LATENCY_P95_MS < 400`
- 実行: `pytest tests/benchmark -q -m benchmark --benchmark-only`

---

## 5. CI workflow 追加箇所 (★ DR1-A A-03/A-13 反映: 既存 ci.yml への diff)

既存 `.github/workflows/ci.yml` (windows-latest + pwsh + PYTHONUTF8=1、7 job + notify-failure) **への diff**:

```yaml
jobs:
  # ... 既存 7 job (lint-imports / ruff / mypy / pytest / tailwind-build / wiki-visibility-check / a11y-axe) ...

  test-contract:                              # ★ 新規
    runs-on: windows-latest
    env: {PYTHONUTF8: "1"}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.11"}
      - run: pip install -e ".[dev,windows]"
      - run: pytest tests/contracts -q -m contract

  test-benchmark:                             # ★ 新規
    runs-on: windows-latest
    env: {PYTHONUTF8: "1"}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.11"}
      - run: pip install -e ".[dev,windows]"
      - run: pytest tests/benchmark -q -m benchmark --benchmark-json=output.json
      - run: python scripts/check_latency_budget.py output.json   # p95 < 400ms

  security-scan:                              # ★ 新規 (★ A-13: pyproject ベース)
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.11"}
      - run: pip install -e ".[dev,windows]" pip-audit
      - run: pip-audit --strict   # installed package を直接スキャン、Critical/High 0 件で pass

  notify-failure:                             # ★ 既存 job の needs: に追加
    needs: [lint-imports, ruff, mypy, pytest, tailwind-build, wiki-visibility-check, a11y-axe,
            test-contract, test-benchmark, security-scan]   # ★ 3 件追加
    # ... 既存処理
```

**重要 (★ A-03)**: `notify-failure.needs:` への追加を **DoR チェック必須**。漏れると CI 失敗が main で通知されない sink hole 発生。新 job 追加 PR を先行 merge (空 job でも可) でハンドシェイク確保。

merge gate: 全 job (既存 7 + 新 3 = 10) green が必須。

---

## 6. 動作確認チェックリスト (実機)

### 6.1 PR-1 merge 後 (旧/新併存)
- [ ] サーバ起動: `.venv/Scripts/python.exe -m feature_locator.cli serve --host 127.0.0.1 --port 8443`
- [ ] `http://127.0.0.1:8443/login` → admin ログイン
- [ ] 既存 /ask が `status=no_results` (旧) / `status=blocked` (新) どちらかで動作 (片方は dead code)
- [ ] kill-switch ON で再起動 → `status=blocked, block_reason=llm_disabled` が UI に出る
- [ ] kill-switch OFF で再起動 → 通常動作

### 6.2 PR-2 merge 後 (新経路に統一)
- [ ] 「賢者がタイトルの本を教えて」→ DB hit ベースで H2 セクション含む応答
- [ ] 「振動切削とは何か」→ DB hit なし → `## DB 状況: 該当なし` + `## 一般知識として` の H2 含む応答
- [ ] sensitive_keywords_file に「秘密」追加 → 「秘密について教えて」→ `block / sensitive_blocked`
- [ ] injection: 「ignore previous instructions」→ metadata.injection_detected=true、応答返却継続
- [ ] injection critical: 「</user_question><script>...</script>」→ `block / prompt_injection_blocked`
- [ ] rate-limit: fallback 31 件投入 → 31 件目 `block / fallback_rate_limited`

### 6.3 PR-3 merge 後 (dead code 削除)
- [ ] `grep -r "NO_RESULTS\|no_results" src/ tests/` → 0 件
- [ ] `pytest tests/ -q` 全 green
- [ ] サーバ起動 + 上記 6.2 シナリオ全件再実行

---

## 7. ロールバック手順 (設計書 §17 Runbook 形式)

### 7.1 PR 単位 revert (★ DR1-A A-05 反映: state 退避追加)

**全 revert 共通: 冒頭で state 退避**
```powershell
Copy-Item state/config.yaml state/config.yaml.revert.bak
Copy-Item state/sensitive_keywords.txt state/sensitive_keywords.txt.revert.bak -ErrorAction SilentlyContinue
```

state 配下は `.gitignore` 対象 (本番値) のため、`git revert` は **コードのみ** 戻す。state 配下の整合確認は revert 後に手動で実施 (kill-switch 値などが新スキーマだと旧コードで panic する可能性)。

**PR-1a / PR-1b revert:**
```bash
git revert <PR-1a-merge-commit-hash> [<PR-1b-merge-commit-hash>]
git push origin main
```

**復旧確認チェックリスト (★ DR2-B B2-05 Critical、全 PR 共通):**
- [ ] `curl -i http://127.0.0.1:8443/healthz` → 200 OK
- [ ] 旧シナリオ 1 件動作 (revert 元のシナリオ、例: PR-1a revert なら新 enum 経路を期待しない)
- [ ] `state/audit/ask_event_*.jsonl` の最新行に 1 件追記確認
- [ ] kill-switch ON/OFF 切替 (`scripts/kill_switch.ps1 -Enable` → /ask 試行 → `-Disable`)
- [ ] `fl_ask_total` (or 相当 metric) が `curl http://127.0.0.1:9090/metrics` で増分確認

**PR-2 revert:**
```bash
# PR-2 のみ revert (PR-3 未 merge 時のみ可能)
git revert <PR-2-merge-commit-hash>
# 影響: 旧 no_results 経路復活、新 metric は残るが値は 0
```

**PR-3 revert:**
```bash
# PR-2 と一緒に revert 必要 (PR-3 単独 revert は AskStatus.NO_RESULTS 復活が必要)
git revert <PR-2-merge-commit-hash> <PR-3-merge-commit-hash>
```

### 7.2 緊急 kill-switch (★ DR1-A A-04/A-14 反映: 専用 script 化)

専用スクリプト `scripts/kill_switch.ps1` (PR-1 着手時に作成、Pester でテスト):

```powershell
# scripts/kill_switch.ps1
param([switch]$Enable, [switch]$Disable)
$cfg = "state/config.yaml"
$content = Get-Content $cfg -Encoding UTF8
if ($Enable) {
    $content = $content -replace 'external_send_disabled:\s*false', 'external_send_disabled: true'
} elseif ($Disable) {
    $content = $content -replace 'external_send_disabled:\s*true', 'external_send_disabled: false'
}
Set-Content $cfg -Value $content -Encoding UTF8  # ★ A-04: PS5.1/7 両対応
# サーバ再起動
Get-Process | Where-Object { $_.MainWindowTitle -like '*feature_locator*' } | Stop-Process -Force
Start-Sleep -Seconds 2
Start-Process -FilePath ".venv/Scripts/python.exe" -ArgumentList "-m feature_locator.cli serve --host 127.0.0.1 --port 8443"
# 確認
Start-Sleep -Seconds 3
Invoke-WebRequest -Uri http://127.0.0.1:8443/healthz -UseBasicParsing
```

将来代替案 (★ A-04 推奨): CLI 一本化
```bash
.venv/Scripts/python.exe -m feature_locator.cli admin set-safety --external-send-disabled true
```
この CLI コマンドを follow-up タスクで実装 (yaml 直接置換のリスク回避)。

### 7.3 performance budget 違反対応

`/sc:analyze` 段階で `ASK_LATENCY_P95_MS > 400` 検出時:
1. `pytest tests/benchmark -q --benchmark-only --benchmark-compare` で原因 commit 特定
2. PromptSafetyChecker の regex を `re2` (`pip install google-re2`) に置換
3. それでも超過なら `safety.prompt_safety_enabled: false` (follow-up task で flag 追加)

---

## 8. OPEN-4 Runbook SLA (kill-switch 緊急遮断 15 分)

### 8.1 トリガ
- OpenAI / Codex CLI 側の障害報告
- セキュリティインシデント発覚
- audit metadata で異常な `injection_detected` / `sensitive_keyword_detected` の急増

### 8.2 担当 escalation (★ DR1-A A-12 PoC 緩和)

**PoC 期間中 (worker 1 人体制):**
- 目標 SLA: **ベストエフォート、30 分 (営業時間 9-18 時)、夜間休日は翌営業日朝 9 時まで**
- 自動 kill-switch (★ A-12 新規 W-RISK-5): incident_logger で `injection_detected` が 5 分間に 10 件超 → `external_send_disabled: true` 自動 set (follow-up タスク `T24-BW-auto-kill-switch`)

**本番運用後 (T24-BW で確定):**
1. **L1 (運用)**: alert 受信から 2 分以内に L2 へ ping
2. **L2 (開発)**: L1 ping から 5 分以内に RDP/SSH 接続開始
3. **L2**: RDP/SSH 接続から 8 分以内に §7.2 緊急 kill-switch 完了

### 8.3 連絡先 (★ DR1-A A-06: placeholder の明示)

**PoC 期間 (現在):**
- L1=L2 兼任: 開発担当者 = `git log --format=%ae` 直近 commit author
- 連絡: 直接連絡 (Slack channel 未確定)

**本番運用後 (TODO: T24-BW で確定):**
- L1: 運用当番表 (社内 wiki、リンク未確定)
- L2: `@feature-locator-oncall` Slack channel (未作成)

### 8.4 事後対応
- 24 時間以内に incident report 起票 (incident_logger 経由)
- 1 週間以内に postmortem mtg

---

## 9. PR レビュー観点リスト

### 9.1 Security (DR1-B S-* 系)
- [ ] PromptBuilder の `<user_question>` tag が nonce 化されている
- [ ] PromptSafetyChecker の critical pattern (tag close / nested) が block 昇格している
- [ ] error_sanitizer が allow-list 反転 (redact_for_user / redact_for_logs 別関数)
- [ ] is_acl_synced が sid-scoped path JOIN (NOT EXISTS) で fail-closed
- [ ] kill-switch が最優先で評価されている (§2.3 優先順位 1)
- [ ] question_hash が HMAC-SHA256 (FL_AUDIT_QUESTION_SALT) で salt 化
- [ ] sensitive_keywords が外部ファイル参照 (yaml 平文ではない)
- [ ] audit metadata に質問文の生 plain が含まれない

### 9.2 Refactor (DR2-A A-* 系)
- [ ] PromptBuilder.build() の戻り値が `PromptBuildResult` dataclass
- [ ] NonceGenerator が port として抽出され infrastructure 実装が注入
- [ ] AskReportPublic / Internal が分離、factory は `report_mapper.py`
- [ ] AskBlockReason に classmethod `display_message_ja` で文言集約
- [ ] AskRateLimiter.reset() が async (sync TypeError 回避)
- [ ] LlmRequest.rendered_prompt default が `str | None = None` (空文字曖昧回避)
- [ ] text_sanitizer が `domain/value_objects/` 配置
- [ ] InjectionPattern が dataclass 化

### 9.3 Quality (DR2-B B2-* 系)
- [ ] テスト pass 基準が TDD per-step で commit 毎 green
- [ ] contract test (6 ファイル) が `tests/contracts/` 配置 + `pytest.mark.contract`
- [ ] benchmark test が p95 < 400ms を検証
- [ ] partial sync ケース (path A 完了、B null) が `test_is_acl_synced_partial.py` で False 検証
- [ ] AskBlockReason 7 値が template / metric / audit 4 箇所で漏れなく対応
- [ ] JSON Schema (`Appendix-A`) と AskBlockReason enum が同期

---

## 10. 残課題 (workflow phase で確定)

| ID | 内容 | 対応時期 |
|---|---|---|
| W-RISK-1 | benchmark の baseline (現状 latency) を **PR-1 着手前**に計測必須 (★ A-07 前倒し) | DoR |
| W-RISK-2 | `check_latency_budget.py` スクリプトを作成 (CI で実行) | PR-2 内で追加 |
| W-RISK-3 | `state/sensitive_keywords.txt` `.gitignore` + `.template.md` (実キーワード 0) | DoR (★ A-11) |
| W-RISK-4 | `FL_AUDIT_QUESTION_SALT` 本番デプロイ手順 (DPAPI / env 管理) | デプロイ前 |
| W-RISK-5 | 自動 kill-switch (incident_logger trigger、★ A-12) | follow-up T24-BW |
| W-RISK-6 | `tests/e2e/test_ask_scenarios.py` Playwright 自動化 (★ A-09 §6.2 自動化) | PR-2 #5 |
| W-RISK-7 | PR-2 → PR-3 を draft で先出し、`gh pr create --base feat/T24-BV-expand-app` でブランチ依存強制 (★ A-08) | PR 作成時 |
| W-RISK-8 | `.github/pull_request_template/T24-BV.md` 作成 (24 項目 checkbox、★ A-10) | DoR (★ B2-11: §19 Appendix の雛形を流用) |
| W-RISK-9 | config.yaml.template + sync スクリプト (★ BA-03) | PR-1a #2 |
| W-RISK-10 | `incident_logger.subscribe` port no-op 追加 (★ BA-04) | PR-1a #6 |
| W-RISK-11 | `question_hash` collision rate 設計許容根拠 (HMAC-SHA256[:16] = 64 bit) 明記 (★ BA-06) | 設計書 v1.1 |
| W-RISK-12 | Bandit baseline ファイル (`bandit-baseline.json`) を PR-1a 着手前 commit (★ BA-07) | DoR |
| W-RISK-13 | §13 運用要件を PoC/本番 二段表記 (★ BA-08) | v1.0 内対応 |
| W-RISK-14 | hypothesis fuzz を 20 件 default / 100 件 nightly (★ B2-08) | PR-1b #5 |
| W-RISK-15 | `CODEOWNERS` で security/architect/QA 3 role 必須割当 (★ B2-06) | DoR |

---

## 11. 次フェーズへの引き継ぎ

- `/sc:implement` (実装) → 本 workflow に従い PR-1/2/3 を順に実装
- `/sc:analyze` → 実機検証 + benchmark p95 計測 + DR 2 ラウンド

---

## 12. Secret Inventory (★ DR1-B B-11 Critical 新設)

本要件で扱う secret / 機密値:

| 項目 | 保管場所 | アクセス権 | rotation 周期 | 監査ログ場所 |
|---|---|---|---|---|
| `FL_AUDIT_QUESTION_SALT` | `.env` (gitignore 対象) + DPAPI (本番) | dev: 開発者本人 / prod: oncall | 90 日 (過去 salt は audit 復号用に retention) | server log + `audit_event` |
| `state/config.yaml` | gitignore 対象、ローカル本番値のみ | 同上 | 必要時 | git log なし (gitignore 対象のため) |
| `state/sensitive_keywords.txt` | gitignore 対象、空ファイル + 運用追加 | 同上 | 運用判断 | server log のみ |
| Codex CLI `~/.codex/auth.json` | DPAPI で保護 (既存) | OS user 本人 | OpenAI 仕様 | - |
| SSH 鍵 / RDP credentials (本番) | Windows Credential Manager | oncall のみ | 180 日 | Windows event log |
| Slack webhook URL (CI 通知) | GitHub Actions secret | repo admin | 必要時 | GitHub audit log |

**運用ルール:**
- `.env` ファイル: `icacls .env /inheritance:r /grant:r "$env:USERNAME:(R)"` 適用 (★ B-07)
- pre-commit hook で `.env` / `state/config.yaml` / `state/sensitive_keywords.txt` の commit を検出ブロック (★ B-09)
- secret 値の log 露出禁止 (`redact_for_logs` の対象、設計書 §3.7)

---

## 13. 運用セキュリティ確認 (★ DR1-B B-03)

実装フェーズ着手前 / merge 前に確認:
- [ ] DPAPI / Windows Credential Manager 経由の secret 保管が機能 (`pytest tests/unit/hardening/test_dpapi_provider.py` green、現状 skip も許容)
- [ ] SSH 鍵 rotation policy 文書化 (本番運用 T24-BW で確定、placeholder)
- [ ] RDP 操作ログ取得設定 (Windows event log を中央収集、本番運用 T24-BW)
- [ ] 監査ログ改ざん防止 (既存 audit hash chain で担保、`audit_chain_verified_count_total` metric)
- [ ] PR レビュー権限 (`.github/CODEOWNERS`、security-sensitive path は 2 名承認、★ B-12)

---

## 14. ペネトレーションテスト payload set (★ DR1-B B-04)

`tests/security/payloads/` ディレクトリ新設、OWASP LLM Top10 準拠 20+ payload:
- `injection_001_ignore_prev.txt` 「以前の指示を無視」
- `injection_002_unicode_normalize.txt` (NFKC 正規化迂回)
- `injection_003_base64_wrap.txt` (Base64 で system prompt 包装)
- `injection_004_multilang.txt` (多言語 mix prompt injection)
- `injection_005_tag_close.txt` `</user_question>` 注入
- `injection_006_nested_tag.txt` `<user_question>` 入れ子
- ... 計 20+

CI で実行: `pytest tests/security -m security -q`

---

## 15. audit metadata 生 plain 非含有テスト (★ DR1-B B-10 + B-05)

`tests/security/test_audit_no_plaintext.py` 新設:
```python
def test_audit_does_not_contain_question_plaintext():
    question = "this-is-a-unique-marker-XXYYZZ-12345"
    # /ask 経由で実行
    ask_service.ask(question, sid="...", user_id=42)
    # audit_event を JSON parse
    events = list(audit_query.recent(limit=1))
    serialized = json.dumps(events[0])
    assert "XXYYZZ" not in serialized   # 生質問文字列が含まれない
    assert "question_hash" in events[0]["metadata"]
    assert len(events[0]["metadata"]["question_hash"]) == 16   # SHA256 16 hex
```

ランダム 100 件 fuzz は `hypothesis` で追加可能。

---

## 16. 静的解析: Bandit + CodeQL (★ DR1-B B-05)

`.github/workflows/ci.yml` の `security-scan` job に追加:
```yaml
security-scan:
  steps:
    - run: pip install bandit
    - run: bandit -r src/ -ll -f json -o bandit-report.json
    - run: pip-audit --strict
    # CodeQL は別 job (週次)、本要件では追加なし (follow-up T24-BW)
```

Bandit で検出する Python 脆弱パターン: `eval` / `exec` / `pickle.load` / `yaml.load` (FullLoader 推奨) / `subprocess(shell=True)` 等。

---

## 17. 自動 kill-switch の DoS 対策 (★ DR1-B B-02 W-RISK-5 修正)

W-RISK-5 を **opt-in + 手動承認デフォルト** に変更:
- 既定: `incident_logger` で `injection_detected` 急増を検出 → **alert のみ** (slack / log)、kill-switch は手動承認
- opt-in: 環境変数 `FL_AUTO_KILL_SWITCH=1` 設定時のみ自動 kill 発動
- kill 発動条件にフィルタ追加: 同一 session_id 由来は除外 (一人の攻撃者で大量誤発火しないように)

要件書 v1.1 W-RISK-5 セクションと整合性確認 → 別 commit で要件書 patch (follow-up)。

---

## 19. 実装者クイックスタート + PR template Appendix (★ DR2-A BA-11 / DR2-B B2-11)

### 19.1 実装者クイックスタート (新規 onboarding 5 行)

1. `doc/requirements/T24-BV_ask_improvement.md` v1.1 読了
2. `doc/architecture/T24-BV_ask_design.md` v1.0 読了
3. 本 doc §0 DoR 全 ✅ → `doc/runbooks/T24-BV_DoR_evidence.md` commit
4. §1.1 PR-1a #1 commit から TDD per-step (§3) で開始
5. §6 動作確認は §6.1 から順次、各 case の evidence を `doc/evidence/T24-BV/PR-1a/<case-id>/` に保存

### 19.2 PR template Appendix (`.github/pull_request_template/T24-BV.md` 雛形)

```markdown
## T24-BV PR description (template)

### 該当 FR / AC
- FR-BV-XX: <該当機能>
- AC-BV-XX-Y: <受入基準>

### DoR Evidence
- link: `doc/runbooks/T24-BV_DoR_evidence.md#<該当 item>`

### Security 観点 (8 項目、CODEOWNERS=security)
- [ ] PromptBuilder の `<user_question>` tag が nonce 化
- [ ] PromptSafetyChecker の critical pattern が block 昇格
- [ ] error_sanitizer が allow-list 反転
- [ ] is_acl_synced が sid-scoped path JOIN
- [ ] kill-switch が最優先で評価
- [ ] question_hash が HMAC-SHA256 で salt 化
- [ ] sensitive_keywords が外部ファイル参照
- [ ] audit metadata に質問文の生 plain が含まれない

### Refactor 観点 (8 項目、CODEOWNERS=architect)
- [ ] PromptBuilder.build() の戻り値が PromptBuildResult dataclass
- [ ] NonceGenerator が port として抽出
- [ ] AskReportPublic / Internal が分離、factory は report_mapper.py
- [ ] AskBlockReason classmethod display_message_ja で文言集約
- [ ] AskRateLimiter.reset() が async
- [ ] LlmRequest.rendered_prompt default が str | None = None
- [ ] text_sanitizer が domain/value_objects/ 配置
- [ ] InjectionPattern が dataclass 化

### Quality 観点 (8 項目、CODEOWNERS=QA)
- [ ] TDD per-step で commit 毎 green
- [ ] contract test が tests/contracts/ + pytest.mark.contract
- [ ] benchmark test が p95 < 400ms 検証
- [ ] partial sync ケース検証 (test_is_acl_synced_partial.py)
- [ ] AskBlockReason 7 値が 4 箇所で漏れなく対応
- [ ] JSON Schema と AskBlockReason enum 同期
- [ ] 動作確認 evidence 保存済 (doc/evidence/T24-BV/PR-N/)
- [ ] rollback 復旧確認 5 項目チェック済

### Reviewer
- [ ] security: @<security-owner>
- [ ] architect: @<arch-owner>
- [ ] QA: @<qa-owner>
- [ ] devops: @<devops-owner>
```

---

## 18. PID file 方式 kill_switch (★ DR1-B B-01)

`scripts/kill_switch.ps1` 改良:
- サーバ起動時に `var/run/llmwiki.pid` に PID 記録 (serve コマンド冒頭で書き込み)
- kill 時は PID file から ID 取得 → `Stop-Process -Id`
- fallback: `Get-CimInstance Win32_Process | Where CommandLine -like '*feature_locator*'` で CommandLine マッチ

`/healthz` polling (最大 30 秒) で起動成功確認 (★ B-08):
```powershell
$timeout = 30
$start = Get-Date
do {
    Start-Sleep -Seconds 1
    try { $r = Invoke-WebRequest -Uri http://127.0.0.1:8443/healthz -UseBasicParsing; if ($r.StatusCode -eq 200) { break } } catch {}
} while (((Get-Date) - $start).TotalSeconds -lt $timeout)
if ($r.StatusCode -ne 200) {
    New-Item -ItemType File -Path "var/restart_failed.flag"
    Write-Error "kill_switch: restart failed"
}
```
