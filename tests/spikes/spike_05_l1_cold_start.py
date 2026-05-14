"""Spike 05: L1 Bitmap コールドスタート + thundering herd 抑制。

目的: snapshot 非採用 (ADR-015) 下で 100 同時 SID 冷時アクセス時の挙動 (NFR-P-01 冷時 ≤ 2,000ms)
合格基準:
  - 冷時 p95 ≤ 2,000ms
  - inflight_dedupes ≥ 80 (thundering herd 抑制が機能)
  - 全 SID の Bitmap 構築完了 ≤ 30 秒
Plan B: Semaphore 並列度調整 / 事前計算ジョブ強化
"""

from __future__ import annotations

import pytest


@pytest.mark.spike
@pytest.mark.slow
def test_cold_start_100_sids(benchmark, dummy_paths_100k):
    """100 SID 同時冷時アクセスの p95 計測。"""
    def task():
        # TODO(spike): 実機で
        # - L1 キャッシュをクリア
        # - 100 SID の検索クエリを同時投入
        # - inflight 統合 (Semaphore + key dedupe) の発火回数を計測
        raise NotImplementedError("実機 spike で実装")

    result = benchmark(task)
    # p95 ≤ 2,000ms
    assert result.stats.stats["p95"] < 2.0
