"""Spike 04: ネットワーク断シミュレーション。

目的: UNC ルート 1 つ停止時の他ルート継続性とサーキットブレーカ動作検証 (NFR-R-07/08)
合格基準:
  - サーキット open ≤ 30 秒 (連続失敗 N=3 で発火)
  - 復旧 ≤ 60 秒
  - fs02 (別ルート) への影響 ≤ 5%
Plan B (Fail 時): 閾値調整 or プロアクティブヘルスチェック導入
"""

from __future__ import annotations

import pytest


@pytest.mark.spike
@pytest.mark.slow
def test_circuit_breaker_open_threshold(benchmark, dummy_unc_root):
    """サーキットブレーカが N=3 連続失敗で open するか。"""
    def task():
        # TODO(spike): 実機で UNC ルートを意図的に切断、3 回連続失敗を発生
        # - scanner.crawler の retry/circuit ロジックを駆動
        # - 期待: open までの経過時間 ≤ 30 秒
        raise NotImplementedError("実機 spike で実装")

    result = benchmark(task)
    assert result.stats.stats.mean < 30.0


@pytest.mark.spike
@pytest.mark.slow
def test_other_routes_unaffected(benchmark, dummy_unc_root):
    """1 ルート断時に他ルートのスキャンが継続するか。"""
    def task():
        # TODO(spike): fs01 を停止、fs02 のスキャン throughput を計測
        raise NotImplementedError("実機 spike で実装")

    result = benchmark(task)
    # 他ルートの性能影響 ≤ 5% を確認 (baseline と比較)
