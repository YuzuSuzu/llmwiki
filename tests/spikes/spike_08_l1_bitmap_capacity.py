"""Spike 08: L1 Roaring Bitmap 容量実測。

目的: 100 ユーザ × 10 万ファイル × 可視率 50% で真の所要メモリ計測
合格基準 (3 階層):
  - uniform 分布: serialized_size ≤ 200 KB/SID
  - sparse 分布: serialized_size ≤ 800 KB/SID
  - サーバ全体 RSS ≤ 500 MB (L1 全体上限 1GB の半分)
Plan B: 単一ワーカー固定 / shared memory / プロセス分離
"""

from __future__ import annotations

import pytest


@pytest.mark.spike
def test_bitmap_serialized_size_uniform():
    """一様分布での Roaring Bitmap シリアライズサイズ。"""
    # TODO(spike): 実機で
    # - Roaring Bitmap を 100,000 個のランダム可視 ID で構築 (uniform)
    # - bitmap.serialize() のサイズ計測
    raise NotImplementedError("実機 spike で実装、roaringbitmap or pyroaring 利用")


@pytest.mark.spike
def test_bitmap_serialized_size_sparse():
    """疎分布 (実環境近似) でのサイズ。"""
    # TODO(spike): 可視 ID をクラスタ化して分布させる
    raise NotImplementedError("実機 spike で実装")


@pytest.mark.spike
@pytest.mark.slow
def test_total_rss_100_users(benchmark):
    """100 ユーザ × 10 万ファイル × 可視率 50% のサーバ全体 RSS。"""
    def task():
        # TODO(spike): プロセス内に 100 ユーザ分の Bitmap を保持し RSS を計測
        # psutil.Process().memory_info().rss を使う
        raise NotImplementedError("実機 spike で実装")

    benchmark(task)
