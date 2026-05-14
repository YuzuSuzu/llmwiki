"""Spike 02: FTS5 + Roaring Bitmap pre-filter の p95.

目的:
    検索本体 (`SearchEngine.match`) の NFR-P-11 FTS5 段予算 (≤ 200ms) が
    可視率 × コーパス規模 の 6 マトリクスで満たされるかを検証する.
    本スパイクは FTS5 段のみ. リランキング段 / AccessCheck 段 / ファセット段は別途.

NFR 対応:
    - NFR-P-01 (温時 p95 ≤ 600ms 合算)
    - NFR-P-09 (ファセット集計追加遅延 ≤ 100ms) - サブベンチ §3.2.6
    - NFR-P-11 (FTS5 段予算 ≤ 200ms)
    - NFR-C-07 (`SearchEngine` 抽象)

合格基準 (05_poc_spike_plan.md §3.2.3):
    Pass: 主要シナリオ (1万 × 50%) で p95 ≤ 200ms (warm) かつ全シナリオ ±15% 以内
    Conditional Pass: 1万 × 50% は満たすが 10 万シナリオで期待 ±30% 以内
    Fail: 1万 × 50% で p95 > 250ms / 10万 × 50% で p95 > 1,200ms

Plan B (§3.2.4):
    B-1: FTS5 + fts5vocab 補助テーブル, rank カスタム化
    B-2: Roaring に limit 適用 (top-K 早期打ち切り)
    B-3: NFR-P-11 配分再交渉 (FTS5 200ms → 250ms)
    B-4: EXPLAIN QUERY PLAN から index hint 最適化

統計プロトコル (§2.4 #3): N ≥ 200 必須 (p95 評価のため)
warm 定義 (§3.2.0): 同一 (query, sid) ペアで 3 回 warmup → 200 試行
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.spike, pytest.mark.slow]


# ---------------------------------------------------------------------------
# テスト 1: 6 マトリクス (コーパス × 可視率) の p95
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_02_p95")
@pytest.mark.parametrize("corpus_size", [10_000, 100_000])
@pytest.mark.parametrize("visibility_rate", [0.1, 0.5, 0.9])
@pytest.mark.parametrize("cache_state", ["warm"])  # cold は別途 (起動直後限定)
def test_fts5_bitmap_p95(
    benchmark,
    corpus_size: int,
    visibility_rate: float,
    cache_state: str,
    fts5_db_10k,
    fts5_db_100k,
    write_verdict,
) -> None:
    """FTS5 MATCH + Bitmap AND の p95 評価."""

    # コーパスサイズに応じた DB 選択
    db = fts5_db_10k if corpus_size == 10_000 else fts5_db_100k

    def task():
        # TODO(spike): 実機で以下を実装:
        #   from pyroaring import BitMap
        #   import random
        #   query_words = ["機能 A", "文書 検索", "プロジェクト 設計"]
        #   q = random.choice(query_words)
        #   cursor = db.execute(
        #       "SELECT file_id FROM files WHERE files MATCH ? LIMIT 100", (q,)
        #   )
        #   hits = BitMap(row[0] for row in cursor)
        #   visible = visible_bitmap_factory(visibility_rate, corpus_size)
        #   return hits & visible
        raise NotImplementedError(
            "実機 spike で FTS5 MATCH + Roaring AND を実装. "
            "クエリは scripts/spike02_queries.txt から 50 種ランダムサンプリング."
        )

    # warm: 同一 (query, sid) ペアで 3 回 warmup → 200 試行 (§3.2.0)
    result = benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)

    # p95 抽出
    data = sorted(benchmark.stats.stats.data)
    p95_sec = data[int(len(data) * 0.95)] if data else float("inf")
    p95_ms = p95_sec * 1000

    # 期待値マップ (§3.2.2)
    expected_p95_ms = {
        (10_000, 0.1): 120,
        (10_000, 0.5): 200,
        (10_000, 0.9): 250,
        (100_000, 0.1): 250,
        (100_000, 0.5): 400,
        (100_000, 0.9): 500,
    }[(corpus_size, visibility_rate)]

    # 合否判定 (§3.2.3)
    # 主要シナリオ (1万 × 50%) の Fail 判定: > 250ms
    # 10万 × 50% の Fail 判定: > 1,200ms
    is_main_scenario = (corpus_size == 10_000 and visibility_rate == 0.5)
    if is_main_scenario and p95_ms > 250:
        verdict = "fail"
    elif corpus_size == 100_000 and visibility_rate == 0.5 and p95_ms > 1200:
        verdict = "fail"
    elif p95_ms <= expected_p95_ms:
        verdict = "pass"
    elif p95_ms <= expected_p95_ms * 1.15:
        verdict = "pass" if not is_main_scenario else "conditional"
    elif p95_ms <= expected_p95_ms * 1.30 and corpus_size == 100_000:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="02",
        verdict=verdict,
        metrics={
            "corpus_size": corpus_size,
            "visibility_rate": visibility_rate,
            "cache_state": cache_state,
            "p95_ms": p95_ms,
            "n_samples": len(data),
        },
        threshold={"target_ms": expected_p95_ms, "operator": "<="},
        rationale=(
            f"corpus={corpus_size}, vis={visibility_rate}: "
            f"p95={p95_ms:.1f}ms / 閾値 {expected_p95_ms}ms (§3.2.2)"
        ),
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-2" if verdict == "conditional" else None,
    )
    assert verdict != "fail", (
        f"Spike 02 Fail (corpus={corpus_size}, vis={visibility_rate}): "
        f"p95={p95_ms:.1f}ms > {expected_p95_ms}ms"
    )


# ---------------------------------------------------------------------------
# サブベンチ: ファセット集計遅延 (§3.2.6・v0.2 新規)
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_02_facet")
def test_facet_aggregation_p95(benchmark, fts5_db_10k, write_verdict) -> None:
    """NFR-P-09 ファセット集計の追加遅延 ≤ 100ms 直接検証.

    軸: {folder, year, owner, extension} の 4 軸同時集計.
    判定 (§3.2.6): Pass = p95 ≤ 80ms / Conditional = 80〜100ms / Fail = > 100ms
    """

    def task():
        # TODO(spike): 実機で以下を実装:
        #   from feature_locator.facets import FacetAggregator
        #   aggregator = FacetAggregator(db=fts5_db_10k)
        #   hits = BitMap(range(1000))  # 検索結果ヒット
        #   visible = BitMap(range(5000))
        #   return aggregator.aggregate(hits, facets=["folder", "year", "owner", "extension"],
        #                                visible=visible)
        raise NotImplementedError(
            "実機 spike で FacetAggregator (4 軸同時集計) を実装"
        )

    result = benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)

    data = sorted(benchmark.stats.stats.data)
    p95_sec = data[int(len(data) * 0.95)] if data else float("inf")
    p95_ms = p95_sec * 1000

    # 合否判定 (§3.2.6)
    if p95_ms <= 80:
        verdict = "pass"
    elif p95_ms <= 100:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="02_facet",
        verdict=verdict,
        metrics={"p95_ms": p95_ms, "n_samples": len(data), "facet_axes": 4},
        threshold={"target_ms": 80, "operator": "<="},
        rationale=(
            f"4 軸ファセット集計 p95={p95_ms:.1f}ms "
            f"(NFR-P-09 100ms 内に 20ms マージン目標)"
        ),
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="facet-precompute" if verdict == "conditional" else None,
    )
    assert verdict != "fail", f"Spike 02 Facet Fail: p95={p95_ms:.1f}ms > 100ms"
