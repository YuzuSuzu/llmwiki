"""SearchService スケーラビリティ計測 (T24-L 専用 spike)。

目的:
    260 features (現実機相当) と 5,000 features (合成) で
    ``SearchService.search`` の p50/p95/p99 を計測する。
    改修前後で同じスクリプトを走らせ、JSON 結果を test-results/ に出力する。

実行例:
    PYTHONUTF8=1 .venv/Scripts/python scripts/bench_search_scalability.py \
        --label baseline

注意:
    - 計測は in-memory な ``sqlite:///:memory:`` ではなく一時ファイル DB を使う
      (本番経路と journal/PRAGMA を揃えるため)。
    - GC を本計測中だけ disable し、pause を排除する。
"""

from __future__ import annotations

import argparse
import gc
import json
import logging
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text
from tests.benchmark.fixtures import LoadProfile, build_corpus

from feature_locator.application.search.search_service import (
    search_service_from_db_path,
)
from feature_locator.db.connection import create_app_engine

logger = logging.getLogger(__name__)

#: 計測クエリ列。実機に近い 1-2 文字 prefix と長め名を混ぜる。
QUERIES: tuple[str, ...] = (
    "Bench",
    "Feature",
    "BenchFeature_0001",
    "0050",
    "0100",
    "0500",
    "1000",
    "2000",
    "BenchFeature_0250",
    "BenchFeature_4999",
)

#: 1 クエリあたりの繰り返し回数。
ITERATIONS: int = 50

#: ウォームアップ回数。
WARMUP: int = 5


def _percentile(values: list[float], pct: float) -> float:
    """nearest-rank 法で percentile を返す (空なら 0.0)。"""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(pct / 100.0 * (len(s) - 1))))
    return s[k]


def _stats(samples_ms: list[float]) -> dict[str, Any]:
    """latency サンプル列を統計 dict に圧縮する。"""
    return {
        "n": len(samples_ms),
        "p50_ms": round(_percentile(samples_ms, 50), 3),
        "p95_ms": round(_percentile(samples_ms, 95), 3),
        "p99_ms": round(_percentile(samples_ms, 99), 3),
        "mean_ms": round(statistics.fmean(samples_ms), 3) if samples_ms else 0.0,
        "stdev_ms": round(statistics.pstdev(samples_ms), 3) if len(samples_ms) > 1 else 0.0,
    }


def _measure(
    db_path: Path, queries: tuple[str, ...], visible: set[int] | None
) -> dict[str, Any]:
    """1 プロファイル分の latency 計測 (search のみ / search+total 両方)。

    API handler 互換シナリオを再現するため、``search + total_matching`` を
    1 リクエスト相当として併記する (実 endpoint は両方を呼ぶ)。
    """
    service = search_service_from_db_path(str(db_path))

    # warmup
    for i in range(WARMUP):
        q = queries[i % len(queries)]
        service.search(q, limit=20, offset=0, visible_file_ids=visible)
        service.total_matching(q, visible_file_ids=visible)

    search_ms: list[float] = []
    total_ms: list[float] = []
    combined_ms: list[float] = []
    gc.collect()
    gc.disable()
    try:
        for _ in range(ITERATIONS):
            for q in queries:
                t0 = time.perf_counter()
                service.search(q, limit=20, offset=0, visible_file_ids=visible)
                t1 = time.perf_counter()
                service.total_matching(q, visible_file_ids=visible)
                t2 = time.perf_counter()
                search_ms.append((t1 - t0) * 1000.0)
                total_ms.append((t2 - t1) * 1000.0)
                combined_ms.append((t2 - t0) * 1000.0)
    finally:
        gc.enable()
        gc.collect()

    return {
        "search_only": _stats(search_ms),
        "total_only": _stats(total_ms),
        "search_plus_total": _stats(combined_ms),
    }


def _build_profile(name: str, feature_count: int, file_count: int) -> LoadProfile:
    """T24-L 専用に LoadProfile を即席で作る (PROFILES に追加しない)。"""
    return LoadProfile(
        name=name,
        file_count=file_count,
        feature_count=feature_count,
        user_count=2,
        concurrent_users=1,
        request_count=50,
    )


def _count_features(db_path: Path) -> int:
    """SQLite から features 件数を返す。"""
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM features")).fetchone()
    return int(row[0]) if row else 0


def main() -> None:
    """CLI entry。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--label",
        required=True,
        help="出力ファイル名のラベル (例: baseline / patched)",
    )
    parser.add_argument(
        "--small",
        type=int,
        default=260,
        help="小規模プロファイルの features 数 (default: 260)",
    )
    parser.add_argument(
        "--large",
        type=int,
        default=5000,
        help="大規模プロファイルの features 数 (default: 5000)",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    out_dir = project_root / "test-results"
    out_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, Any] = {
        "label": args.label,
        "iterations": ITERATIONS,
        "queries": list(QUERIES),
    }

    # Windows で SQLite ファイルがプロセスに掴まれたまま rmtree すると WinError 32 になる。
    # ignore_cleanup_errors=True で best-effort 削除に切り替える (本 spike は ephemeral)。
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_root = Path(tmp)
        for tag, fc, fl in (
            ("small_260", args.small, max(args.small * 2, 100)),
            ("large_5000", args.large, max(args.large * 2, 100)),
        ):
            db_path = tmp_root / f"bench_{tag}.db"
            profile = _build_profile(tag, fc, fl)
            corpus = build_corpus(db_path, project_root, profile)
            actual = _count_features(db_path)
            visible = set(corpus.file_ids)
            stats_full = _measure(db_path, QUERIES, visible)
            stats_no_acl = _measure(db_path, QUERIES, None)
            results[tag] = {
                "features": actual,
                "files": len(corpus.file_ids),
                "full_visible": stats_full,
                "no_acl": stats_no_acl,
            }

            # 早めに書き出して中断時もデータを失わない
            out_path = out_dir / f"bench_search_scalability_{args.label}.json"
            out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    out_path = out_dir / f"bench_search_scalability_{args.label}.json"
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\n[OK] wrote {out_path}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()
