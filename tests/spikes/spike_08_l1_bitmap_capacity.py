"""Spike 08: L1 Roaring Bitmap 容量実測 (ローカル PoC).

目的:
    100 SID × 10,000 file × 可視率 50% の Bitmap を pyroaring で構築し、
    1 SID あたりの serialize() サイズ + プロセス全体 RSS を計測する.

合格基準 (ローカル PoC):
    - uniform 分布: serialized_size ≤ 200 KB/SID
    - sparse 分布: serialized_size ≤ 800 KB/SID
    - 全 100 SID 保持時の RSS ≤ 500 MB
"""

from __future__ import annotations

import logging
import random

import pytest

try:
    from pyroaring import BitMap  # type: ignore

    PYROARING_AVAILABLE = True
except ImportError:
    PYROARING_AVAILABLE = False

try:
    import psutil  # type: ignore

    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False


logger = logging.getLogger(__name__)


pytestmark = [
    pytest.mark.spike,
    pytest.mark.skipif(
        not PYROARING_AVAILABLE, reason="pyroaring required"
    ),
]


def _build_uniform_bitmap(corpus_size: int, rate: float, seed: int) -> BitMap:
    """一様分布で可視 ID を選択し Bitmap 構築."""
    rng = random.Random(seed)
    n = int(corpus_size * rate)
    ids = rng.sample(range(corpus_size), n)
    return BitMap(ids)


def _build_sparse_bitmap(corpus_size: int, rate: float, seed: int) -> BitMap:
    """sparse 分布: 5% のクラスタに可視 ID を集中させる.

    クラスタ間の距離が大きいほど Roaring の Run-length 圧縮効率が落ちる.
    """
    rng = random.Random(seed)
    target_visible = int(corpus_size * rate)
    cluster_count = 20
    cluster_size = corpus_size // (cluster_count * 4)
    visible: list[int] = []
    for _ in range(cluster_count):
        center = rng.randint(0, corpus_size - cluster_size - 1)
        # クラスタ内でランダムに穴を開ける (sparse 性)
        for offset in range(cluster_size):
            if rng.random() < 0.4:
                visible.append(center + offset)
        if len(visible) >= target_visible:
            break
    # 不足分を全域 random で埋めて目標可視率に近づける
    while len(visible) < target_visible:
        visible.append(rng.randint(0, corpus_size - 1))
    return BitMap(set(visible))


def test_bitmap_serialized_size_uniform(write_verdict) -> None:
    """uniform 分布での 1 SID あたり serialize サイズ ≤ 200KB."""
    corpus_size = 10_000
    sizes = []
    for sid_idx in range(100):
        bm = _build_uniform_bitmap(corpus_size, rate=0.5, seed=sid_idx)
        sizes.append(len(bm.serialize()))
    avg_kb = sum(sizes) / len(sizes) / 1024
    max_kb = max(sizes) / 1024

    if max_kb <= 200:
        verdict = "pass"
    elif max_kb <= 250:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="08_uniform",
        verdict=verdict,
        metrics={
            "n_sids": 100,
            "corpus_size": corpus_size,
            "avg_size_kb": avg_kb,
            "max_size_kb": max_kb,
        },
        threshold={"target_kb_per_sid": 200, "operator": "<="},
        rationale=(
            f"uniform 分布: avg={avg_kb:.1f}KB, max={max_kb:.1f}KB / 閾値 200KB"
        ),
    )
    assert verdict != "fail", f"Spike 08 uniform Fail: max={max_kb:.1f}KB > 250KB"


def test_bitmap_serialized_size_sparse(write_verdict) -> None:
    """sparse 分布での 1 SID あたり serialize サイズ ≤ 800KB."""
    corpus_size = 10_000
    sizes = []
    for sid_idx in range(100):
        bm = _build_sparse_bitmap(corpus_size, rate=0.5, seed=sid_idx + 1000)
        sizes.append(len(bm.serialize()))
    avg_kb = sum(sizes) / len(sizes) / 1024
    max_kb = max(sizes) / 1024

    if max_kb <= 800:
        verdict = "pass"
    elif max_kb <= 1000:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="08_sparse",
        verdict=verdict,
        metrics={
            "n_sids": 100,
            "corpus_size": corpus_size,
            "avg_size_kb": avg_kb,
            "max_size_kb": max_kb,
        },
        threshold={"target_kb_per_sid": 800, "operator": "<="},
        rationale=(
            f"sparse 分布: avg={avg_kb:.1f}KB, max={max_kb:.1f}KB / 閾値 800KB"
        ),
    )
    assert verdict != "fail", f"Spike 08 sparse Fail: max={max_kb:.1f}KB > 1000KB"


def test_total_rss_100_sids(write_verdict) -> None:
    """100 SID 分の Bitmap を保持時の RSS ≤ 500MB."""
    if not PSUTIL_AVAILABLE:
        pytest.skip("psutil required for RSS measurement")

    proc = psutil.Process()
    rss_before_mb = proc.memory_info().rss / (1024 * 1024)

    corpus_size = 10_000
    bitmaps: list[BitMap] = []
    for sid_idx in range(100):
        # uniform / sparse 混在で実環境に近づける
        if sid_idx % 2 == 0:
            bm = _build_uniform_bitmap(corpus_size, rate=0.5, seed=sid_idx)
        else:
            bm = _build_sparse_bitmap(corpus_size, rate=0.5, seed=sid_idx + 1000)
        bitmaps.append(bm)

    rss_after_mb = proc.memory_info().rss / (1024 * 1024)
    delta_mb = rss_after_mb - rss_before_mb

    if rss_after_mb <= 500:
        verdict = "pass"
    elif rss_after_mb <= 700:
        verdict = "conditional"
    else:
        verdict = "fail"

    # bitmaps 参照を保持して GC を抑止
    assert len(bitmaps) == 100

    write_verdict(
        spike_id="08_rss",
        verdict=verdict,
        metrics={
            "rss_before_mb": rss_before_mb,
            "rss_after_mb": rss_after_mb,
            "delta_mb": delta_mb,
            "n_sids": 100,
        },
        threshold={"target_rss_mb": 500, "operator": "<="},
        rationale=(
            f"100 SID 保持時 RSS={rss_after_mb:.1f}MB (delta {delta_mb:.1f}MB) "
            f"/ 閾値 500MB"
        ),
    )
    assert verdict != "fail", f"Spike 08 RSS Fail: {rss_after_mb:.1f}MB > 700MB"
