"""Spike 06: audit_log 非同期キュー + バッチ書込スループット。

目的: 100 同時 /ask で hash chain 直列計算の限界検証 (NFR-O-06)
合格基準:
  - キュー深さ < 800 (max 1,000 で fail-closed)
  - drain throughput ≥ 1,000 events/s
  - 503 fail-closed が深さ 1,000 到達時に動作
Plan B: バッチ window 拡大 / writer ロック緩和 / partition 化
"""

from __future__ import annotations

import pytest


@pytest.mark.spike
@pytest.mark.slow
def test_audit_queue_throughput(benchmark):
    """100 並列 /ask 相当の負荷で audit_log キュー drain 性能。"""
    def task():
        # TODO(spike): 実機で
        # - audit_log writer タスク起動
        # - 100 並列で audit イベントを enqueue
        # - drain 完了時間 + キュー深さ最大値を計測
        raise NotImplementedError("実機 spike で実装")

    result = benchmark(task)
    # drain throughput ≥ 1,000 events/s
