# T22 NFR 引き継ぎ Runbook (T21 Round 3 DR M-3 対応)

- **対象**: T22 本番デプロイ + 監視担当
- **発行元**: T21 NFR-O-05 再校正 Round 3 修正担当
- **発行日**: 2026-05-15
- **前提**: T21 評点 87/100 (Round 3 最終)、本番昇格判定 **条件付き承認**
- **関連**: `doc/output/45_t21_dr_round3.md` / `doc/output/47_t21_round3_fixes.md` / `doc/output/36_nfr_calibration_report.md`

---

## 1. サマリ

T21 Round 3 DR は **Critical 1 件 / Major 3 件 / Minor 3 件** を検出した。本 Runbook は
**Round 3 修正で適用された必須条件 #1〜#4 の完了状態** と、T22 で残作業となる
**推奨条件 #5〜#6 (3 ヶ月後再評価)** の運用手順を明文化する。

本番昇格は **必須条件 #1〜#4 全て完了** を以てサインオフ可能。

---

## 2. 必須条件 #1〜#4 (T22 着手後 5 営業日以内)

| # | 条件 | 担当 | 期限 | 完了基準 | 完了状態 (Round 3 修正後) |
|---|------|------|------|----------|---------------------------|
| 1 | Wilcoxon タイ補正分散式 | バックエンド | T22 着手後 3 営業日 | `src/feature_locator/calibration/stats.py` の `paired_wilcoxon` で `var_w = n(n+1)(2n+1)/24 - sum(t^3 - t)/48` を適用。`tests/unit/calibration/test_stats.py` で `scipy.stats.wilcoxon` との数値一致 (atol=0.01) を pass | **完了** (Round 3 C-1 修正、コード反映済) |
| 2 | NFR-P-04 1000 SID 本番計測 | DevOps + アーキ | T22 着手後 5 営業日 | 本番 UNC + `FL_L1_MAX_SIDS=500` で `test_acl_cache_hit_rate_1000_sids` の overall_rate >= 0.95 (現在 >= 0.85 暫定)。assertion 強化済 (Round 3 M-2) | **コード反映済**、本番計測のみ T22 側 |
| 3 | heavy プロファイル計測 | DevOps | T22 着手後 5 営業日 | `FL_LOAD_PROFILE=heavy + synchronous=FULL + UNC` で全 benchmark pass + warm_p95_ms < 600 | **手順整備済** (本 Runbook §5)、計測のみ T22 側 |
| 4 | サインオフ手順 runbook 追記 | T22 リード | T22 着手後 2 営業日 | NFR 未達時エスカレーション先 + migration 0002 ロールバック不可注記を本 Runbook に記載 | **完了** (本 Runbook §6 / §7) |

### 2.1 サインオフ承認者

- **最終承認者**: アーキテクト + プロダクトオーナー (両者連名)
- **副承認者** (代理可): バックエンドリード + DevOps リード
- **承認手段**: `audit_log` の `action="production_promote"` を `feature-locator audit append` で記録。承認者の SID と evidence (本 Runbook §3 の condition #1〜#4 完了 JSON へのリンク) を必須フィールドとする。

---

## 3. 推奨条件 #5〜#6 (T22+3 ヶ月以内)

| # | 条件 | 担当 | 期限 | 完了基準 | 再評価スケジュール |
|---|------|------|------|----------|------|
| 5 | BCa SciPy 対比テスト追加 | バックエンド | T22+3 ヶ月以内 | `test_stats.py` に `bootstrap_ci_bca` vs `scipy.stats.bootstrap(BCa)` の数値乖離 <= `BCA_SCIPY_TOL=1e-3` を pass。docstring と USE_SCIPY 実装の整合確認 | T22+1M / T22+2M で進捗確認、T22+3M で最終評価 |
| 6 | gold-set 30 件到達後 CI 幅再評価 | プロダクト + バックエンド | T22+3 ヶ月以内 | `feature-locator calibrate-quality --strict` で CI 幅 < 0.2 を達成、または 30 件で改善傾向確認 | gold-set Step 1 完了 (T22+1M) で初回再評価、Step 2 (T22+3M) で本評価 |

### 3.1 推奨条件 #5: Round 3 修正状況

- `src/feature_locator/calibration/stats.py` の `bootstrap_ci_bca` に `USE_SCIPY` 経路を追加済 (Round 3 M-1)。
- `tests/unit/calibration/test_stats.py` に `test_bootstrap_ci_bca_matches_scipy_within_tolerance` を追加済。
- T22+3 ヶ月時点で SciPy 環境を CI に組み込み、回帰検知を恒久化する。

### 3.2 推奨条件 #6: gold-set 拡充スケジュール

- `doc/output/36_nfr_calibration_report.md` §11 の 3 段階拡充計画 (Step 1: +10 / Step 2: +10 / Step 3: +10) に従う。
- 各 Step 完了時に `feature-locator calibrate-quality` を実行し、`width < 0.2` を確認。

---

## 4. T22 実行コマンド (NFR-P-04 1000 SID + heavy)

### 4.1 NFR-P-04 1000 SID (条件 #2)

```powershell
# 本番 UNC パスを FL_INDEX_DB に設定 (例: \\fileshare\share\index\index.db)
$env:FL_LOAD_PROFILE = "heavy"
$env:FL_L1_MAX_SIDS = "500"
$env:FL_INDEX_DB = "\\<unc_host>\<share>\<path>\index.db"
pytest tests/benchmark/test_acl_cache_hit_rate.py::test_acl_cache_hit_rate_1000_sids `
    -v --timeout=120
```

完了基準: overall_rate >= 0.95 (現在 assertion は >= 0.85 暫定)。本番達成後に
assertion を `>= 0.95` に確定 (Round 3 M-2 担当: T22 バックエンド)。

### 4.2 heavy プロファイル全 benchmark (条件 #3)

```powershell
$env:FL_LOAD_PROFILE = "heavy"
$env:FL_L1_MAX_SIDS = "500"
$env:FL_INDEX_DB = "\\<unc_host>\<share>\<path>\index.db"
# synchronous=FULL は db/connection.py の PRAGMA_SYNCHRONOUS=FULL 環境変数で制御
$env:FL_SQLITE_SYNCHRONOUS = "FULL"
pytest tests/benchmark -v --timeout=300 -m slow
```

完了基準:
- `test_search_latency.py` の warm_p95_ms < 600 (NFR-P-01 マージン 130x 維持)
- `test_audit_throughput.py` で throughput > 100 events/sec
- `test_acl_cache_hit_rate.py` 4 件すべて pass

### 4.3 実行環境

- **第一候補**: 本番 staging 環境 (UNC + SQLite WAL + FL_SQLITE_SYNCHRONOUS=FULL)
- **第二候補**: GitHub Actions self-hosted runner (UNC 共有マウント済)
- **NG**: 開発者ローカル NVMe (UNC I/O 特性を反映できないため)

---

## 5. エスカレーション手順

| 観測 | 一次対応 | エスカレーション先 | 期限 |
|------|----------|---------------------|------|
| NFR-P-04 overall_rate < 0.95 | `L1_MAX_SIDS` 上限の RSS 影響を再評価 (spike_08 再走) | アーキ + プロダクト | 24h 以内 |
| NFR-P-04 overall_rate < 0.85 | **即時本番昇格停止**、Round 3 修正前の状態への retreat 検討 | アーキ + プロダクト + DevOps | 即時 (4h 以内) |
| NFR-O-05 indeterminate 継続 (T22+1M) | gold-set Step 1 完了状況確認、Bootstrap 漸近性チェック | プロダクト | 月次 SLA 報告で `exemption` 申請 |
| NFR-P-01 warm_p95 > 600ms | チューニング検討 (FTS5 / cache pre-warm) | バックエンド + DevOps | 48h 以内 |
| audit throughput < 100/sec | hash_chain 書き込み経路の I/O プロファイル | バックエンド | 72h 以内 |

エスカレーション連絡先は `doc/runbooks/ci_failure_notification.md` の責任者リストに準じる。

---

## 6. Migration 0002 ロールバック注記 (Round 3 A-4 / 条件 #4 包含)

### 6.1 ロールバック **不可** な操作

`migrations/versions/0002_audit_action_calibrate_quality.py` の downgrade は **forward-only 想定** で実装されている。以下の条件下では **絶対に downgrade() を実行してはならない**:

- `audit_log` テーブルに `action='calibrate_quality'` 行が 1 件以上存在する
- 当該行を残したまま CHECK 制約を縮める downgrade は SQLite CHECK 違反 (制約評価エラー) を引き起こし、audit_log 整合性が破壊される
- **audit_log は append-only であり、行を削除すると hash_chain が断絶する**

### 6.2 緊急時手順

CHECK 制約を含む schema を戻す必要がある場合:

1. 監査責任者に承認を取る (SOX 統制下では監査トレイル断絶は事故扱い)
2. 既存 `action='calibrate_quality'` 行を **別テーブル (audit_log_archive_v0002)** に退避
3. hash_chain を **archive へ継承** (前 hash 値を archive 最終行に固定)
4. その後に downgrade を実行
5. 新規 audit_log は新しい hash_chain で再開 (genesis hash を audit_log メタデータに記録)

**通常運用では downgrade を絶対に実行しないこと**。schema 変更が必要なら新規 migration (0003+) として forward 適用する。

---

## 7. 完了確認チェックリスト (T22 サインオフ前)

- [ ] **Pre-flight: `doc/runbooks/preflight_checks.md` Step 1〜7 すべて PASS** (T24-E 追加、Issue #1 再発防止)
- [ ] 条件 #1 (Wilcoxon): `pytest tests/unit/calibration/test_stats.py -v` 全 pass
- [ ] 条件 #2 (NFR-P-04 1000 SID): 本番 UNC で `overall_rate >= 0.95` を実測
- [ ] 条件 #2 後処理: `test_acl_cache_hit_rate_1000_sids` の assertion を 0.85 → 0.95 に確定
- [ ] 条件 #3 (heavy + UNC): `pytest tests/benchmark -m slow` で warm_p95 < 600
- [ ] 条件 #4 (本 Runbook): エスカレーション + migration 0002 注記を確認
- [ ] audit_log に `action="production_promote"` を承認者連名で記録
- [ ] 推奨条件 #5 / #6 のフォロー責任者と期限を T22+3 ヶ月カレンダーに登録

すべてチェック後に本番昇格 OK。

> **重要 (T24-E 追記)**: 本チェックリスト先頭の Pre-flight (`doc/runbooks/preflight_checks.md`) は **すべての項目に先んじて** 実施すること。T24-C 検証で `alembic upgrade head` 未実施による `feature-locator user-list` 起動失敗 (Issue #1) が発覚したため、migration 適用と `alembic current` の二重検証を必須とした。

---

## 8. 参照

- `doc/runbooks/preflight_checks.md` (T24-E 追加、本番デプロイ Pre-flight、Issue #1 対応の中核)
- `doc/output/53_t24c_serve_verification.md` (Issue #1 検出元レポート)
- `doc/output/45_t21_dr_round3.md` (Round 3 DR レポート)
- `doc/output/47_t21_round3_fixes.md` (本 Runbook を生成した修正レポート)
- `doc/output/36_nfr_calibration_report.md` (NFR 校正本文、§8 / §11 で本 Runbook を参照)
- `src/feature_locator/calibration/stats.py` (Round 3 C-1 / M-1 修正)
- `tests/benchmark/test_acl_cache_hit_rate.py` (Round 3 M-2 修正)
- `tests/unit/calibration/test_stats.py` (Round 3 C-1 / M-1 テスト追加)
- `migrations/versions/0002_audit_action_calibrate_quality.py` (downgrade 不可注記)
