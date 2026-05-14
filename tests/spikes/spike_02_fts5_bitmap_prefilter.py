"""Spike 02: FTS5 + Roaring Bitmap pre-filter p95 (in-memory SQLite ローカル PoC).

目的:
    検索本体の FTS5 段予算 (≤ 200ms) を pre-filter / post-filter の 2 方式で
    比較し、Bitmap pre-filter が有効かを ローカル PC 上で検証する.

NFR 対応:
    - NFR-P-01 (温時 p95 ≤ 600ms 合算)
    - NFR-P-11 (FTS5 段予算 ≤ 200ms)
    - NFR-C-07 (`SearchEngine` 抽象)

合格基準 (ローカル PoC):
    - 10,000 行 / 可視 50% で pre-filter p95 ≤ 200ms (温時)
    - pre-filter が post-filter より高速 (median 比較)

統計プロトコル: N ≥ 200 (p95 評価のため), warmup 3 回
"""

from __future__ import annotations

import logging
import random
import sqlite3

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


# 検索用ダミー token プール (固定種で再現性確保)
TOKENS = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "feature",
    "search",
    "wiki",
    "ntfs",
    "bitmap",
    "spike",
]


def _build_corpus(corpus_size: int = 10_000, seed: int = 42) -> sqlite3.Connection:
    """in-memory SQLite + FTS5 仮想テーブルにダミーコーパスを投入.

    Args:
        corpus_size: 投入行数.
        seed: 乱数シード.

    Returns:
        FTS5 仮想テーブルを持つ in-memory コネクション.
    """
    rng = random.Random(seed)
    conn = sqlite3.connect(":memory:")
    # FTS5 拡張の存在確認
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE raw_fts USING fts5(file_id UNINDEXED, body)"
        )
    except sqlite3.OperationalError as exc:
        conn.close()
        pytest.skip(f"FTS5 拡張が利用できない: {exc}")

    rows = []
    for fid in range(corpus_size):
        # 1 行に 5 token をランダム配置
        body = " ".join(rng.choices(TOKENS, k=5))
        rows.append((fid, body))
    conn.executemany("INSERT INTO raw_fts(file_id, body) VALUES (?, ?)", rows)
    conn.commit()
    return conn


def _build_visible_bitmap(corpus_size: int, rate: float, seed: int = 7) -> BitMap:
    """可視率 rate の Bitmap を構築."""
    rng = random.Random(seed)
    visible_ids = rng.sample(range(corpus_size), k=int(corpus_size * rate))
    return BitMap(visible_ids)


@pytest.fixture(scope="module")
def fts5_corpus_10k() -> sqlite3.Connection:
    """モジュールスコープで 10k コーパスを 1 回だけ構築 (再現性確保)."""
    conn = _build_corpus(10_000)
    yield conn
    conn.close()


@pytest.fixture(scope="module")
def visible_50pct() -> BitMap:
    """可視 50% の Bitmap (再現性のため固定 seed)."""
    return _build_visible_bitmap(10_000, 0.5)


@pytest.mark.benchmark(group="spike_02_prefilter")
def test_fts5_prefilter_p95(
    benchmark,
    fts5_corpus_10k: sqlite3.Connection,
    visible_50pct: BitMap,
    write_verdict,
) -> None:
    """pre-filter (MATCH + Bitmap intersect) の p95 計測."""
    rng = random.Random(11)
    queries = [rng.choice(TOKENS) for _ in range(50)]

    def task() -> int:
        q = rng.choice(queries)
        cur = fts5_corpus_10k.execute(
            "SELECT file_id FROM raw_fts WHERE raw_fts MATCH ? LIMIT 1000", (q,)
        )
        hits = BitMap(r[0] for r in cur)
        return len(hits & visible_50pct)

    benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)
    data = sorted(benchmark.stats.stats.data)
    p95_ms = data[int(len(data) * 0.95)] * 1000 if data else float("inf")

    if p95_ms <= 200:
        verdict = "pass"
    elif p95_ms <= 250:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="02_prefilter",
        verdict=verdict,
        metrics={
            "p95_ms": p95_ms,
            "n_samples": len(data),
            "corpus_size": 10_000,
            "visibility_rate": 0.5,
            "strategy": "prefilter",
        },
        threshold={"target_ms": 200, "operator": "<="},
        rationale=f"pre-filter p95={p95_ms:.1f}ms / 閾値 200ms (NFR-P-11)",
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-2" if verdict == "conditional" else None,
    )
    assert verdict != "fail", f"Spike 02 prefilter Fail: p95={p95_ms:.1f}ms > 250ms"


@pytest.mark.benchmark(group="spike_02_postfilter")
def test_fts5_postfilter_p95(
    benchmark,
    fts5_corpus_10k: sqlite3.Connection,
    visible_50pct: BitMap,
    write_verdict,
) -> None:
    """post-filter (全件 MATCH → Python 側で IN 判定) の p95 計測."""
    rng = random.Random(12)
    queries = [rng.choice(TOKENS) for _ in range(50)]
    visible_set = set(visible_50pct)

    def task() -> int:
        q = rng.choice(queries)
        cur = fts5_corpus_10k.execute(
            "SELECT file_id FROM raw_fts WHERE raw_fts MATCH ?", (q,)
        )
        return sum(1 for (fid,) in cur if fid in visible_set)

    benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)
    data = sorted(benchmark.stats.stats.data)
    p95_ms = data[int(len(data) * 0.95)] * 1000 if data else float("inf")

    write_verdict(
        spike_id="02_postfilter",
        verdict="info",
        metrics={
            "p95_ms": p95_ms,
            "n_samples": len(data),
            "strategy": "postfilter",
        },
        threshold={"target_ms": 200, "operator": "<="},
        rationale=f"post-filter p95={p95_ms:.1f}ms (比較ベースライン)",
    )
    # post-filter は参考値のため緩い上限のみ
    assert p95_ms < 1000, f"post-filter が異常に遅い: {p95_ms:.1f}ms"
