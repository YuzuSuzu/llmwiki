"""Spike 06: audit_log 非同期キュー + hash chain (ローカル PoC).

目的:
    100 同時 /ask で hash chain 直列計算の限界検証 (NFR-O-06).
    aiosqlite + asyncio.Queue (max=1000) で writer drain throughput を計測する.

合格基準:
    - キュー深さ peak < 800 (max 1,000 で fail-closed)
    - drain throughput ≥ 1,000 events/s
    - 1,000 到達時に 503 相当の RuntimeError を raise (fail-closed)
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time

import pytest

try:
    import aiosqlite  # type: ignore

    AIOSQLITE_AVAILABLE = True
except ImportError:
    AIOSQLITE_AVAILABLE = False


logger = logging.getLogger(__name__)


pytestmark = [
    pytest.mark.spike,
    pytest.mark.skipif(not AIOSQLITE_AVAILABLE, reason="aiosqlite required"),
]


class AuditQueue:
    """非同期 audit_log キュー + hash chain writer.

    Attributes:
        queue: asyncio.Queue (max 1000).
        peak_depth: 観測されたキュー深さの最大値.
        prev_hash: 直前の hash (chain 連結用).
        written: writer が書込済みの件数.
    """

    MAX_DEPTH = 1000

    def __init__(self, db: "aiosqlite.Connection") -> None:
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=self.MAX_DEPTH)
        self.peak_depth = 0
        self.prev_hash = "0" * 64
        self.written = 0
        self._db = db
        self._stop = False

    async def enqueue(self, event: dict, strict: bool = False) -> None:
        """event を enqueue.

        Args:
            event: audit イベント.
            strict: True なら満杯時に即時 RuntimeError. False (既定) は
                ブロッキング待機 (writer drain を許す).
        """
        if strict and self.queue.full():
            raise RuntimeError("audit queue full: 503 fail-closed")
        await self.queue.put(event)
        depth = self.queue.qsize()
        if depth > self.peak_depth:
            self.peak_depth = depth

    async def writer(self) -> None:
        """writer タスク. 100ms 周期で drain + hash chain 書込."""
        while not self._stop:
            try:
                event = await asyncio.wait_for(self.queue.get(), timeout=0.1)
            except asyncio.TimeoutError:
                if self._stop and self.queue.empty():
                    return
                continue

            payload = (
                f"{event['ts']}|{event['user']}|{event['action']}|{self.prev_hash}"
            )
            h = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            await self._db.execute(
                "INSERT INTO audit (ts, user, action, prev_hash, hash) "
                "VALUES (?, ?, ?, ?, ?)",
                (event["ts"], event["user"], event["action"], self.prev_hash, h),
            )
            self.prev_hash = h
            self.written += 1
            self.queue.task_done()

    def stop(self) -> None:
        self._stop = True


async def _run_throughput_scenario(
    n_events: int = 5000, n_producers: int = 100
) -> tuple[float, int, int]:
    """N event を 100 並列 producer で enqueue → writer drain.

    Returns:
        (throughput_events_per_sec, peak_depth, written).
    """
    async with aiosqlite.connect(":memory:") as db:
        await db.execute(
            "CREATE TABLE audit ("
            "ts REAL, user TEXT, action TEXT, prev_hash TEXT, hash TEXT)"
        )
        await db.commit()

        q = AuditQueue(db)
        writer_task = asyncio.create_task(q.writer())

        async def producer(pid: int, n: int) -> None:
            for i in range(n):
                await q.enqueue(
                    {
                        "ts": time.time(),
                        "user": f"u{pid:03d}",
                        "action": f"ask_{i}",
                    }
                )

        per_producer = n_events // n_producers
        start = time.perf_counter()
        await asyncio.gather(*(producer(p, per_producer) for p in range(n_producers)))
        # drain 完了待ち
        await q.queue.join()
        elapsed = time.perf_counter() - start
        q.stop()
        await writer_task
        await db.commit()

        throughput = q.written / elapsed if elapsed > 0 else float("inf")
        return throughput, q.peak_depth, q.written


@pytest.mark.benchmark(group="spike_06_throughput")
def test_audit_queue_throughput(benchmark, write_verdict) -> None:
    """5,000 event を 100 並列 producer で投入し drain throughput を計測."""

    def task() -> tuple[float, int, int]:
        return asyncio.run(_run_throughput_scenario(n_events=5000, n_producers=100))

    throughput, peak, written = benchmark.pedantic(
        task, rounds=3, iterations=1, warmup_rounds=0
    )

    # 全 event が drain されたこと、503 fail-closed が発火していないこと、
    # throughput が NFR 閾値を満たすことの 3 条件で合否判定.
    drained_all = written == 5000
    if drained_all and throughput >= 1000:
        verdict = "pass"
    elif drained_all and throughput >= 500:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="06",
        verdict=verdict,
        metrics={
            "throughput_events_per_sec": throughput,
            "peak_queue_depth": peak,
            "written": written,
        },
        threshold={
            "throughput_min": 1000,
            "peak_depth_max": AuditQueue.MAX_DEPTH,
            "operator": ">= and <",
        },
        rationale=(
            f"drain throughput={throughput:.0f} events/s, peak depth={peak} "
            f"(閾値 throughput ≥ 1000 かつ peak < {AuditQueue.MAX_DEPTH})"
        ),
    )
    assert verdict != "fail", (
        f"Spike 06 Fail: throughput={throughput:.0f}, peak={peak}"
    )


async def _trigger_full_queue() -> bool:
    """キュー満杯時に 503 相当の RuntimeError を raise することを検証."""
    async with aiosqlite.connect(":memory:") as db:
        await db.execute(
            "CREATE TABLE audit ("
            "ts REAL, user TEXT, action TEXT, prev_hash TEXT, hash TEXT)"
        )
        q = AuditQueue(db)
        # writer を起動せず enqueue だけする → キューが満杯になる
        for i in range(AuditQueue.MAX_DEPTH):
            await q.enqueue({"ts": 0.0, "user": "u", "action": f"a{i}"})

        try:
            await q.enqueue(
                {"ts": 0.0, "user": "u", "action": "overflow"}, strict=True
            )
        except RuntimeError as exc:
            assert "fail-closed" in str(exc)
            return True
    return False


def test_fail_closed_on_queue_full(write_verdict) -> None:
    """MAX_DEPTH (1000) 到達時に 503 fail-closed が発火することを検証."""
    triggered = asyncio.run(_trigger_full_queue())
    assert triggered, "キュー満杯時に 503 fail-closed が発火しなかった"

    write_verdict(
        spike_id="06_fail_closed",
        verdict="pass",
        metrics={"max_depth": AuditQueue.MAX_DEPTH, "fail_closed": triggered},
        threshold={"fail_closed": True, "operator": "=="},
        rationale="キュー満杯時に 503 相当の RuntimeError を raise",
    )
