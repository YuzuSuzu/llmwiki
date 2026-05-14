# tests/fixtures/

Feature Locator のテスト用 fixture 群。

## classifier_goldset.yaml

検索品質ベンチ (NFR-Q-08) と分類器精度評価 (NFR-Q-09) 用の gold-set。

| 項目 | 値 |
|---|---|
| 件数 | **20 件 (PoC 初版)** → 本番昇格時に 50 件へ拡充 |
| カテゴリ分布 | direct_search 10 / alias 3 / impact 3 / archived 2 / representative_file 2 |
| 機能名 | **全て架空ダミー** (NFR-S-20 機能名機密と整合) |
| split | train 80% / eval 20% |
| 合格基準 | nDCG@20 ≥ 0.75 / MRR ≥ 0.6 / F1 ≥ 0.7 |

## 利用方法

### gold-set 評価スクリプト (実装後)

```bash
pytest tests/spikes/ -m spike --benchmark-json=spike_results/results.json
python scripts/eval_classifier.py --goldset tests/fixtures/classifier_goldset.yaml --split eval
```

### CI 統合

GitHub Actions で以下を CI 必須通過とする:
- `nDCG@20 ≥ 0.75`
- `MRR ≥ 0.6`
- 前回 main 比 -5% でリグレッション fail

## 追加・修正フロー

1. PoC チームが新規 query を `queries:` 配列に追加
2. `split` を train / eval に振り分け (80/20 維持)
3. ダミー語彙のみを使用（実機能名禁止）
4. PR でレビュー → CI nDCG が閾値内で維持

## 本番昇格時 (T21 / NFR-O-05)

- 20 → 50 件に拡充
- 業務担当者と協議の上、**ダミー語彙のみで**実シナリオを表現
- gold-set の語彙は CI ログに含まれるため、機密語彙は使わない
