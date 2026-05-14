"""L1 cold start ベンチ (T15 Phase 9b、NFR-P-01 確認)。

100 SID × 重複 2 = 200 同時リクエストの p95 を計測する。
spike_05 のシナリオを実装版 ``L1BitmapCache`` で再評価する。
"""

from __future__ import annotations

import asyncio
import random
import time
from datetime import datetime, timedelta

from pyroaring import BitMap

from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache


class _Clock:
    def __init__(self) -> None:
        self._t = datetime(2026, 1, 1)

    def now(self) -> datetime:
        return self._t

    def monotonic(self) -> float:
        return time.monotonic()


async def main() -> None:
    """ベンチを実行して p95 と dedupe 回数を出力する。"""
    cache = L1BitmapCache(clock=_Clock(), ttl_seconds=300, max_sids=200)

    async def build(sid: str) -> BitMap:
        await asyncio.sleep(0.005)
        rng = random.Random(hash(sid) & 0xFFFFFFFF)
        ids = rng.sample(range(10_000), 5_000)
        return BitMap(ids)

    sids = [f"S-1-5-21-bench-{i:03d}" for i in range(100)]
    requests = sids * 2
    random.Random(42).shuffle(requests)

    latencies: list[float] = []

    async def one(sid: str) -> None:
        start = time.perf_counter()
        await cache.get_or_build(sid, build)
        latencies.append((time.perf_counter() - start) * 1000)

    t0 = time.perf_counter()
    await asyncio.gather(*(one(s) for s in requests))
    elapsed = time.perf_counter() - t0

    latencies.sort()
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[int(len(latencies) * 0.95)]
    print(
        f"L1 cold start bench: requests={len(requests)} "
        f"elapsed={elapsed * 1000:.1f}ms p50={p50:.1f}ms p95={p95:.1f}ms "
        f"dedupes={cache.dedupe_count}"
    )


if __name__ == "__main__":
    asyncio.run(main())
