# CI 失敗時の通知ルート (R2-N-4)

- 作成日: 2026-05-15
- 対象: `.github/workflows/ci.yml` 配下の全 job (build / test / a11y / lint / mypy / import-linter)
- 関連: `doc/output/32_code_quality_review_t19_t20_round2.md` N-4

---

## 1. 目的

CI が失敗したまま放置されるとセキュリティ修正 (Round 2 で追加した audit purge 原子性
テストなど) のリグレッションを検知できない。通知ルートを明文化し、**24 時間以内に
失敗を担当者が認知する** ことを保証する。

---

## 2. 通知ルート (推奨優先順)

### 2.1 GitHub Issue 自動起票 (第一推奨)

CI 失敗時に GitHub Actions の `actions/github-script` ステップで自動的に Issue を作成する。

```yaml
# .github/workflows/ci.yml に追加するステップ (job 末尾)
- name: Notify on failure (auto issue)
  if: failure() && github.ref == 'refs/heads/main'
  uses: actions/github-script@v7
  with:
    script: |
      const { repo, owner } = context.repo;
      const run_id = context.runId;
      const url = `https://github.com/${owner}/${repo}/actions/runs/${run_id}`;
      const title = `CI Failure on main: ${context.workflow} #${context.runNumber}`;
      const body = `CI failed on commit ${context.sha}.\n\nRun URL: ${url}\n\nPlease triage within 24 hours per runbook §3.`;
      const issues = await github.rest.issues.listForRepo({
        owner, repo,
        labels: 'ci-failure',
        state: 'open',
      });
      const existing = issues.data.find(i => i.title === title);
      if (!existing) {
        await github.rest.issues.create({
          owner, repo,
          title, body,
          labels: ['ci-failure', 'priority/high'],
        });
      }
```

優位点:
- `secrets.GITHUB_TOKEN` のみで動作 (追加シークレット不要)
- Issue ベースなのでトリアージ漏れが追跡しやすい

### 2.2 Slack Webhook (第二推奨、secret 必要)

Slack の `#fl-ci-alerts` チャンネルに Webhook 通知。`secrets.SLACK_WEBHOOK_URL` が設定
されている場合のみ実行 (未設定は skip)。

```yaml
- name: Notify Slack on failure
  if: failure() && github.ref == 'refs/heads/main'
  env:
    SLACK_WEBHOOK_URL: ${{ secrets.SLACK_WEBHOOK_URL }}
  run: |
    if [ -z "$SLACK_WEBHOOK_URL" ]; then
      echo "SLACK_WEBHOOK_URL not configured; skipping Slack notification"
      exit 0
    fi
    payload=$(cat <<EOF
    {
      "text": ":rotating_light: CI failure on main: ${{ github.workflow }} #${{ github.run_number }}\nCommit: ${{ github.sha }}\nRun: https://github.com/${{ github.repository }}/actions/runs/${{ github.run_id }}"
    }
    EOF
    )
    curl -X POST -H 'Content-Type: application/json' --data "$payload" "$SLACK_WEBHOOK_URL"
```

優位点:
- Real-time 通知
- secrets 未設定環境 (fork / 個人テスト) では skip され差し戻し不要

### 2.3 メール (フォールバック)

GitHub Actions の標準失敗通知 (リポジトリ Watcher への通知) を利用。設定箇所:
- リポジトリ Settings → Notifications → Actions → Email on failure を ON

---

## 3. トリアージ手順 (24 時間以内)

1. **0〜30 分**: Issue / Slack の通知を確認、担当 (CI 失敗当時の PR 著者) にアサイン
2. **30 分〜2 時間**: 失敗 job のログを確認し、原因分類:
   - **Flaky** (再実行で通る): `flaky` ラベル付与 + 再実行
   - **Real regression** (再実行でも失敗): hotfix PR を起票、main は revert を検討
   - **Infra** (GitHub Actions 側障害): GitHub Status ページ確認、待機
3. **2〜24 時間**: 修正 PR をマージ、または revert
4. **Issue クローズ**: 修正 commit の SHA を Issue に追記してクローズ

---

## 4. CI 失敗カテゴリ別エスカレーション

| カテゴリ | 例 | エスカレーション先 |
|---|---|---|
| **Security** | mypy で credential leak 警告 / audit chain verify 失敗 | security-ops + backend-dev |
| **A11y** | axe-core で WCAG violation 検知 | frontend-dev + ux-lead |
| **Lint** | ruff / import-linter | PR 作成者 (自動修正可能なら GitHub Suggest) |
| **Test** | pytest 失敗 | PR 作成者 |
| **Build** | npm ci / pip install 失敗 | devops-lead |

---

## 5. 振り返り

月次の CI 失敗集計を `doc/runbooks/ci_failure_monthly_review.md` (T22 で起票) に記録し、
Flaky 件数 / Real regression 件数 / 平均トリアージ時間 を追跡する。
Flaky 率が 5% を超えた場合は Round N+1 の修正対象とする (R2-M-3 と同様の根本対応)。

---

## 6. 現状の実装ステータス

| ルート | 実装状況 | T22 デプロイ前必須? |
|---|---|---|
| §2.1 Issue 自動起票 | **T22 前に PR 化** | 必須 |
| §2.2 Slack Webhook | secret 用意次第 | 推奨 |
| §2.3 Email | GitHub Settings 設定済 (推測) | 必須 (確認のみ) |

---

*運用ランブック: backend-architect (Round 2 改善対応)*
