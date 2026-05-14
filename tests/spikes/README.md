# PoC スパイク (tests/spikes/)

`05_poc_spike_plan.md` v0.3 に基づく **8 ベンチ項目** のスケルトン実装。

⚠️ **本番実機での実行が必須**: 各スパイクは `NotImplementedError` を含み、Windows Server + UNC + pywin32 環境で実装担当者が `TODO(spike):` を埋める。

## 8 項目一覧

| Spike | 名称 | 主指標 | Pass 基準 |
|:-:|---|---|---|
| 01 | NTFS ACL スループット | 100 並列 1 万 ACL 評価時間 | ≤ 0.8 秒 + Bitmap 構築 ≤ 50ms |
| 02 | FTS5 + Bitmap pre-filter | p95 (1 万 × 可視率 50% warm) | ≤ 200ms + facet ≤ 80ms |
| 03 | UNC スキャン | 1 万ファイル全件 | ≤ 15 分 + 書込違反 0 |
| 04 | ネット断 | サーキット open/復旧 | open ≤ 30s / 復旧 ≤ 60s |
| 05 | L1 cold start | 100 SID 同時 p95 | ≤ 2,000ms + dedupes ≥ 80 |
| 06 | audit queue | depth + throughput | depth < 800 + ≥ 1,000/s |
| 07 | Wiki Renderer | 1,000 機能再生成 | ≤ 60s + half-rendered 0 |
| 08 | L1 Bitmap 容量 | serialized_size + RSS | uniform ≤ 200KB / sparse ≤ 800KB / RSS ≤ 500MB |

## 実行コマンド

```bash
# 個別実行
pytest tests/spikes/ -m spike --benchmark-json=spike_results/results.json

# 8 項目一括 (CI 想定、Windows runner)
pytest tests/spikes/ -m spike --benchmark-json=spike_results/all.json -v
```

## 出力フォーマット

`05_poc_spike_plan.md` §6 のテンプレートに従い:
- `spike_results/<spike_id>/<date>.json`: 計測値
- `spike_results/<spike_id>/<date>.md`: レポート (Pass / Conditional Pass / Fail + Plan B 判定)

## 合否判定フロー

```
全 8 Pass    → PoC 実装着手 (Phase 2 へ)
1 Fail       → Plan B 適用検討 (該当 ADR を見直し)
2+ Fail      → 緊急レビュー会議 (設計再考)
```

## 関連設計

- 計画: `doc/output/05_poc_spike_plan.md` v0.3
- アーキ: `doc/output/04_architecture.md` v0.3 §21.3
- 要件: `doc/output/01_requirements.md` v0.9 NFR-P 系
