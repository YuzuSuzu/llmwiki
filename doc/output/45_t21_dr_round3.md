# T21 DR Round 3 (最終)

- **対象タスク**: T21 NFR-O-05 再校正 / 本番昇格最終判定
- **DR 担当**: Round 3 (3 ラウンド中最終)
- **前提**: Round 2 修正完了 (623 passed、自己採点 91 / 100)
- **DR 日付**: 2026-05-15

---

## エグゼクティブ・サマリ

| 項目 | 内容 |
|------|------|
| **本番昇格判定** | **条件付き承認 (Conditional Pass)** |
| **最終評点** | **T21 87 / 100** |
| **残 Critical** | **1 件** |
| **T22 引き継ぎ条件** | **6 項目** |

Round 2 修正は 18 件全指摘を適用し、評点 62→91 という大幅改善を達成した。
本 Round 3 では自己採点 91 から精査の結果、以下の理由で **87 点** に再採点する:

1. Wilcoxon タイ補正の分散補正式の欠如 (C-1: -2 点)
2. BCa bootstrap の USE_SCIPY ドキュメントと実装の乖離 (M-1: -1 点)
3. 本番昇格条件の担当/期限/完了基準/エスカレーションが不完全 (M-2/-3: -1 点)

---

## Round 3 検出

| 重要度 | 件数 |
|--------|------|
| Critical | 1 |
| Major | 3 |
| Minor | 3 |

---

## A. Round 2 修正の検証

### [CRITICAL] A-1: Wilcoxon signed-rank タイ補正の分散補正式が欠如

**対象**: src/feature_locator/calibration/stats.py:539-548

現実装の分散計算:

    var_w = n * (n + 1) * (2 * n + 1) / 24.0

SciPy の scipy.stats.wilcoxon が採用するタイ補正付き分散計算:

    var_w_corrected = n(n+1)(2n+1)/24 - sum(t^3 - t)/48

タイグループサイズ t の補正項が欠如している。タイが多い小標本 (n=15) では
z-score 過小評価 → p_value 過大評価 (保守的バイアス) となる。

**ランク計算自体の動作確認**: abs_sorted[k][2] (元 diffs[] インデックス) を
ranks[] に格納し zip(ranks, diffs) で集計する設計は正しく機能する。
問題は正規近似の分散式のみ。

**影響**:
- Wilcoxon は CI 幅過大時の代替判定根拠として設計 (Round 2 C-5)。
- タイ補正なしでは有意差を見落とすリスクがある。
- ただし保守的方向 (本番昇格を誤許可しない方向) であるため、
  CI 幅 > 0.2 による pass_overall=False 強制の主防護線を覆す危険はない。

**必須修正 (T22 着手後 3 営業日以内)**:

    # paired_wilcoxon() のタイ補正分散計算
    tie_sum = 0.0; i_idx = 0
    while i_idx < n:
        j_idx = i_idx
        while j_idx + 1 < n and abs_sorted[j_idx + 1][0] == abs_sorted[i_idx][0]:
            j_idx += 1
        t = j_idx - i_idx + 1
        if t > 1: tie_sum += float(t ** 3 - t)
        i_idx = j_idx + 1
    var_w = max(n * (n + 1) * (2 * n + 1) / 24.0 - tie_sum / 48.0, 1e-12)

test_stats.py に SciPy との数値一致テスト (atol=0.01) を追加すること。

---

### [MAJOR] A-2 (M-1): BCa Bootstrap の USE_SCIPY がドキュメント言及のみで実装なし

**対象**: src/feature_locator/calibration/stats.py モジュール docstring

docstring に「SciPy が利用可能で USE_SCIPY=True の場合、Wilcoxon の p 値を
scipy.stats.wilcoxon で校正する」とあるが、実装に USE_SCIPY 分岐が存在しない。
Round 2 引き継ぎ #3 の「BCa vs SciPy 比較」が未実施。

**影響**: BCa の小標本精度向上の主張を裏付けるテストが不在。

**推奨修正 (T22+3 ヶ月以内)**:
- docstring から USE_SCIPY 言及を削除するか、実際に分岐を実装する。
- test_stats.py に SciPy optional 対比テストを追加 (scipy not installed でスキップ)。

---

### A-3 (Minor): import-linter が scripts/ を監視対象外

.importlinter の calibration_no_tests 契約は feature_locator.calibration のみ監視。
scripts/calibrate_quality.py は root_package = feature_locator の対象外。
Round 2 で解消済みであり、subprocess テストが再発防止の主防護線。即時影響なし。

---

### A-4 (Minor): migration 0002 ロールバック手順が運用 runbook に未追記

downgrade() docstring に「forward-only 想定、calibrate_quality 行が残っていると
CHECK 違反」と明記済み。ただし doc/ 配下の runbook にこの制約が追記されておらず、
T22 での障害対応で誤 downgrade リスクがある。

---

### A-5: L1_MAX_SIDS=500 での 1000 SID 95% 達成の理論的妥当性

テスト環境 (L2 完全 warm 条件) では理論 overall ≈ 1.0 が達成可能。

本番との乖離:
- L2 TTL (15 分) 切れ SID が存在 → L2 hit rate < 100%
- 本番 UNC I/O latency 増大

テストの assertion は overall_rate >= 0.5 のみ。NFR-P-04 の > 0.95 は assertion 未実装。
本番 UNC での実証は T22 初週が最初の機会。
36_nfr_calibration_report.md §8 で条件付き承認として正確に反映済み。

---

## B. 本番昇格判定の厳格性

### [MAJOR] B-1 (M-2): 条件付き承認条件の具体性不足

**対象**: doc/output/36_nfr_calibration_report.md §8 / §9

担当・期限は記載があるが以下が欠如:
1. **最終サインオフ者**: 計測結果を「条件を満たした」と判断する承認者未定義
2. **エスカレーション先**: NFR-P-04 < 0.95 だった場合の意思決定フロー不在
3. **T22 初週の定義**: 何営業日以内か、実行環境 (CI/staging) が未決
4. **条件未達時のフォールバック**: ロールバック/チューニング/SLA 変更の分岐不在

### B-2: gold-set 6 ヶ月計画と本番 SLA 監査周期の整合

Step 3 完了 (T22+6 ヶ月) まで NFR-O-05 が indeterminate のまま継続。
月次 SLA 報告での indeterminate の扱い (exemption 申請の有無) が明文化されていない。

### B-3: NFR-P-04 未達のまま本番昇格を許容するロジックの正当性

以下の根拠から**正当と判断**:
1. 未達原因は設定値変更 (L1_MAX_SIDS=100→500) で理論上解消
2. 現運用ユーザー数が 50 SID 以下の場合は実被害なし
3. Fail Closed (NFR-S-12) 維持で安全性の低下はない
4. NFR-P-01 (600ms) に 130 倍マージンがあり ACL miss 増を吸収可能

---

## C. 統計的最終健全性

### C-1: Wilcoxon p < 0.05 閾値の妥当性と多重検定補正 (Minor)

4 指標同時検定での family-wise error rate: 1 - (1-0.05)^4 ≈ 0.185。
Bonferroni 補正後: alpha = 0.05/4 = 0.0125。
Wilcoxon は補助判定であり、現在は CI 幅が常に閾値超のため Wilcoxon で pass 判定はされない。
本番昇格判定への直接影響なし。gold-set 50 件拡充後に導入すること。

### C-2: CI 幅 > 0.2 indeterminate と Wilcoxon の判定整合性

判定フロー:
1. any_indeterminate=True → pass_overall=False (強制、主防護線)
2. Wilcoxon は ci_payload に補助情報として記録
3. Wilcoxon 有意でも CI 幅過大なら pass_overall=False (矛盾なし)

設計意図に沿っており整合している。

---

## D. 計測再現性

### D-1: CV > 0.3 警告ロジックの有効性

CV_INSTABILITY_THRESHOLD = 0.3 が適用済み。LatencyStats.unstable フラグが正しく立つことを
test_measure_latencies_reports_stddev_cv_unstable で検証済み。有効。

### D-2: warm/cold 分離と SQLite cold cache の信頼性

gc.collect() → gc.disable() 制御区間 + warm_p95_ms / cold_first_ms 分離出力は実装済み。
OS page cache を含む真の cold クリアは Windows 11 では不可能 (プロセス内 SQLite キャッシュのみ)。
NFR-P-01 (600ms) に 130 倍マージンがあるため現状は実害なし。heavy プロファイルで再評価すること。

---

## E. ドキュメント整合性 (最終)

### E-1: 3 文書間の矛盾チェック

| 項目 | 36_nfr_calibration_report | 43_round2_fixes | 41_dr_round2 | 整合性 |
|------|--------------------------|-----------------|--------------|--------|
| NFR-P-04 1000 SID | 条件付き OK (T22 要計測) | 達成見込み設計確保 | C-4 Critical (解消前) | 整合 (時系列) |
| BCa 実装 | gold-set 50 件後に再評価 | SciPy 比較を Round 3 で | C-2 Critical (解消前) | 整合 (比較未実施は Minor) |
| import 汚染 | Round 2 C-1 で解消済 | subprocess verify 済 | C-1 Critical (解消前) | 整合 |
| Wilcoxon | 実装済として記載 | タイ補正影響を Round 3 確認要 | C-5 として指摘 | 整合 (補正欠如は本 R3 で発見) |

矛盾なし。36_nfr_calibration_report.md に §11 が 2 箇所重複 (Minor ドキュメント品質問題)。

### E-2: T20 監査との整合

T20 監査 D-3「性能テスト Hold」は T21 medium ロードテストで部分解消。
heavy プロファイル要件は T22 初週条件として引き継ぎ中。整合している。

### E-3: ADR 追加の要否

calibration モジュール設計 (Bootstrap CI / Wilcoxon 正規近似 / gold-set 構造) を永続化する
ADR が存在しない。doc/output/04_architecture.md に ADR-018「NFR-O-05 再校正設計方針」
として追記を推奨 (Minor)。

---

## F. T22 引き継ぎ完全性

### [MAJOR] F-1/F-2/F-3 (M-3): heavy + UNC 実行手順の不完全性

**F-1 実行手順 (不足項目)**:
- 実行コマンド: FL_LOAD_PROFILE=heavy FL_L1_MAX_SIDS=500 FL_INDEX_DB=<UNC_PATH> pytest tests/benchmark -v --timeout=120
- synchronous=FULL の設定箇所 (db/connection.py 環境変数制御の有無が未確認)
- 実行環境の選定: GitHub Actions self-hosted runner / ローカル dev / 本番 staging のどれか

**F-2 エスカレーション手順 (不足項目)**:
- NFR-P-04 < 0.95: 即時本番昇格停止 + アーキ/プロダクトオーナーに連絡
- NFR-O-05 indeterminate 継続: 四半期 SLA 報告で exemption 申請
- NFR-P-01 > 600ms: 本番昇格一時停止 + チューニング検討

**F-3 T22 完了基準 (未定義)**:
1. test_acl_cache_hit_rate_1000_sids の assertion を >= 0.5 → > 0.95 に変更し本番 UNC 環境で通過確認
2. FL_LOAD_PROFILE=heavy + synchronous=FULL + 本番 UNC で全 benchmark pass + warm_p95_ms < 600
3. Wilcoxon タイ補正修正後、pytest tests/unit/calibration 全 pass

---

## G. Round 2 引き継ぎ 6 項目状態 (最終)

| # | 項目 | Round 2 後状態 | Round 3 最終状態 |
|---|------|---------------|-----------------|
| 1 | 本番 UNC 1000 SID 計測 | 未実施 (T22 初週) | T22 条件 #2 として継続 |
| 2 | gold-set 20→50 件拡充 | 計画策定済 (3 段階) | 計画妥当。Step 1 (T22+1M) から開始 |
| 3 | BCa SciPy 比較 | Round 3 で比較希望 | 未実施 → T22 条件 #5 として継続 |
| 4 | Wilcoxon タイ補正 n=15 精度 | Round 3 で確認希望 | Critical 検出 (A-1) → T22 条件 #1 として修正必要 |
| 5 | heavy プロファイル nightly CI | T22 初週予定 | 実行手順不完全 (M-3) → T22 条件 #3 に具体化が必要 |
| 6 | migration 0002 runbook 追記 | docstring 明記済み | runbook 未追記 → T22 条件 #4 に包含 |

---

## 本番昇格条件 (最終リスト)

| # | 条件 | 担当 | 期限 | 完了基準 |
|---|------|------|------|----------|
| 1 | Wilcoxon タイ補正修正 | バックエンド | T22 着手後 3 営業日 | 補正分散式追加 + SciPy 数値一致テスト (atol=0.01) + pytest tests/unit/calibration 全 pass |
| 2 | NFR-P-04 1000 SID 本番計測 | DevOps + アーキ | T22 着手後 5 営業日 | 本番 UNC + FL_L1_MAX_SIDS=500 で overall_rate > 0.95 (assertion 変更後 pass) |
| 3 | heavy プロファイル計測 | DevOps | T22 着手後 5 営業日 | FL_LOAD_PROFILE=heavy + synchronous=FULL + 本番 UNC で全 benchmark pass + warm_p95_ms < 600 |
| 4 | サインオフ手順を runbook 追記 | T22 リード | T22 着手後 2 営業日 | NFR 未達時エスカレーション先 + migration ロールバック不可の注記を runbook に追加 |
| 5 | BCa SciPy 対比テスト追加 | バックエンド | T22+3 ヶ月以内 | test_stats.py に SciPy 対比テスト + docstring 整合 |
| 6 | gold-set 30 件到達後 CI 幅再評価 | プロダクト + バックエンド | T22+3 ヶ月以内 | calibrate-quality --strict pass (CI 幅 < 0.2 または gold-set 30 件で改善傾向確認) |

---

## 評点算出根拠 (Round 2 後 91 → Round 3 最終 87)

| カテゴリ | 配点 | Round 2 後減点 | Round 3 追加減点 | 理由 |
|----------|------|----------------|-----------------|------|
| ベンチマーク計測信頼性 | 30 | -2 | -1 | A-5: 1000 SID assertion が >= 0.5 のみ (NFR-P-04 未実証) |
| プロファイル現実性 | 20 | -2 | 0 | 現状維持 |
| 品質指標計算の正当性 | 25 | -2 | -2 | A-1: Wilcoxon タイ補正分散式の欠如 |
| 実装品質 | 15 | -2 | -1 | A-2: BCa USE_SCIPY ドキュメントと実装の乖離 |
| レポート品質 | 10 | -1 | 0 | 現状維持 (§11 重複は Minor) |

**合計: 91 - (1+0+2+1+0) = 87 点**

---

## Review Summary

| Severity | Count | Status |
|----------|-------|--------|
| CRITICAL | 1     | block  |
| HIGH     | 3     | warn   |
| MEDIUM   | 3     | info   |
| LOW      | 0     | note   |

**Verdict: 条件付き承認**

Critical 1 件 (Wilcoxon タイ補正分散式欠如) は T22 着手後 3 営業日以内に修正必須。
条件 #1〜#4 (T22 初週相当) が完了した時点で本番昇格を実施可能とする。
条件 #5〜#6 (T22+3 ヶ月) は本番稼働後の継続改善として追跡する。

---

## 出力レポートパス

- **本レポート**: C:\work\llmwiki\doc\output%_t21_dr_round3.md
- 参照: doc/output/43_t21_round2_fixes.md (Round 2 修正レポート)
- 参照: doc/output/41_t21_dr_round2.md (Round 2 DR レポート)
- 参照: doc/output/36_nfr_calibration_report.md (NFR 校正レポート Round 2 反映済)
- 参照: doc/output/29_audit_review_t20.md (T20 監査レポート)