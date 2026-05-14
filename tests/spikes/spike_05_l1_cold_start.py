"""Spike 05: L1 Bitmap コールドスタート + thundering herd 抑制 (ローカル PoC).

目的:
    snapshot 非採用 (ADR-015) 下で 100 同時 SID 冷時アクセス時の挙動を検証.
    asyncio.Semaphore + dict ベースの inflight dedupe で thundering herd を抑制する.

合格基準:
    - 100 SID 冷時 p95 ≤ 2,000ms
    - inflight dedupes ≥ 80 件 (重複 SID リクエストの統合)
"""

from __future__ import annotations

import asyncio
import logging
import random
import time

import pytest

try:
    from pyroaring import BitMap  # type: ignore

    PYROARING_AVAILABLE = True
except ImportError:
    PYROARING_AVAILABLE = False


logger = logging.getLogger(__name__)


pytestmark = [
    pytest.mark.spike,
    pytest.mark.skipif(
        not PYROARING_AVAILABLE, reason="pyroaring required"
    ),
]


class L1BitmapCache:
    """asyncio 環境で動く L1 Bitmap キャッシュ + inflight dedupe.

    Attributes:
        store: SID → BitMap マップ.
        inflight: SID → Future マップ. 同一 SID の重複構築要求を統合.
        semaphore: 並列 Bitmap 構築数の上限.
        dedupe_count: dedupe 発火回数.
    """

    def __init__(self, parallelism: int = 8) -> None:
        self.store: dict[str, BitMap] = {}
        self.inflight: dict[str, asyncio.Future] = {}
        self.semaphore = asyncio.Semaphore(parallelism)
        self.dedupe_count = 0

    async def get_or_build(self, sid: str, corpus_size: int) -> BitMap:
        """sid に対する Bitmap を取得. 無ければ構築し、構築中は dedupe."""
        if sid in self.store:
            return self.store[sid]
        if sid in self.inflight:
            # 既に構築中: 同じ Future を待つ (thundering herd 抑制)
            self.dedupe_count += 1
            return await self.inflight[sid]

        loop = asyncio.get_event_loop()
        fut = loop.create_future()
        self.inflight[sid] = fut
        try:
            async with self.semaphore:
                bm = await self._build(sid, corpus_size)
            self.store[sid] = bm
            fut.set_result(bm)
            return bm
        except Exception as exc:  # noqa: BLE001
            fut.set_exception(exc)
            raise
        finally:
            self.inflight.pop(sid, None)

    async def _build(self, sid: str, corpus_size: int) -> BitMap:
        """SID 用 Bitmap 構築 (実機では SQLite SELECT を模擬).

        ローカル PoC では sleep + ランダム可視 ID 選択で
        I/O 待ちを模す.
        """
        # 5ms ほどの I/O を模擬
        await asyncio.sleep(0.005)
        rng = random.Random(hash(sid) & 0xFFFFFFFF)
        visible_count = int(corpus_size * 0.5)
        ids = rng.sample(range(corpus_size), visible_count)
        return BitMap(ids)


async def _run_cold_start_scenario(
    n_unique_sids: int = 100,
    duplication: int = 2,
    corpus_size: int = 10_000,
) -> tuple[float, int, list[float]]:
    """冷時シナリオを実行し (p95_sec, dedupe_count, latencies) を返す.

    Args:
        n_unique_sids: ユニーク SID 数.
        duplication: 各 SID あたりの重複リクエスト数.
        corpus_size: 1 SID あたりの bitmap サイズ.
    """
    cache = L1BitmapCache(parallelism=8)
    sids = [f"S-1-5-21-test-{i:03d}" for i in range(n_unique_sids)]
    requests = sids * duplication
    random.Random(42).shuffle(requests)
    latencies: list[float] = []

    async def one_request(sid: str) -> None:
        start = time.perf_counter()
        await cache.get_or_build(sid, corpus_size)
        latencies.append((time.perf_counter() - start) * 1000)

    await asyncio.gather(*(one_request(s) for s in requests))
    latencies.sort()
    p95_ms = latencies[int(len(latencies) * 0.95)] if latencies else float("inf")
    return p95_ms, cache.dedupe_count, latencies


@pytest.mark.benchmark(group="spike_05_cold_start")
def test_l1_cold_start_100_sids(benchmark, write_verdict) -> None:
    """100 SID × 重複 2 = 200 リクエスト並列冷時の p95 計測."""

    def task() -> tuple[float, int, int]:
        p95_ms, dedupes, lats = asyncio.run(
            _run_cold_start_scenario(
                n_unique_sids=100, duplication=2, corpus_size=10_000
            )
        )
        return p95_ms, dedupes, len(lats)

    p95_ms, dedupes, n_requests = benchmark.pedantic(
        task, rounds=3, iterations=1, warmup_rounds=0
    )

    if p95_ms <= 2000 and dedupes >= 80:
        verdict = "pass"
    elif p95_ms <= 3000 and dedupes >= 50:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="05",
        verdict=verdict,
        metrics={
            "p95_ms": p95_ms,
            "inflight_dedupes": dedupes,
            "n_requests": n_requests,
            "n_unique_sids": 100,
        },
        threshold={"target_p95_ms": 2000, "dedupe_min": 80},
        rationale=(
            f"100 SID 冷時 p95={p95_ms:.1f}ms, dedupe={dedupes} "
            f"(閾値 p95 ≤ 2000ms かつ dedupe ≥ 80)"
        ),
        plan_b_applicable=(verdict == "conditional"),
    )
    assert verdict != "fail", (
        f"Spike 05 Fail: p95={p95_ms:.1f}ms, dedupe={dedupes}"
    )
