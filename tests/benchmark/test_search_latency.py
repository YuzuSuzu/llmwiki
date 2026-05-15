"""NFR-P-01: 検索応答 p95 < 600ms 検証 (T21 Phase 9、Round 2 DR 修正版)。

シナリオ:
    1. 大規模 corpus (light/medium/heavy) を作成済
    2. ``SearchService.search`` を ACL フィルタ付きで request_count 回繰り返す
    3. p50 / p95 / p99 / stddev / CV を計測し、benchmark_results/ に JSON 出力
    4. p95 < 600ms を assert (NFR-P-01)、CV > 0.3 で warning

計測条件 (C-2 対応で明示):
    - SQLite DB: pytest tmp_path (ローカル SSD 上の一時ファイル)、WAL モード。
    - 検索バックエンド: ``SearchService.search`` (canonical_name LIKE スコア + ACL JOIN)。
      実本番経路と同じ application 層を経由する。
    - ACL JOIN: ``visible_file_ids`` で in-memory フィルタを実施
      (本番 ``AclQueryService`` から渡される BitMap と等価)。
    - 本番想定との差分: 50 万ファイル規模 (heavy) は本タスクで未計測。
      "warnings" フィールドに明示し、本番昇格判定では heavy + 本番経路の
      再計測を T22 初週に行う前提とする (M-6 整合)。
    - PRAGMA: ``synchronous`` / ``journal_mode`` を計測結果 JSON に記録。

Round 2 DR 修正点 (C-6 / M-2 / M-3 / M-4):
    - WARMUP_ROUNDS を捨て計測し ``warm_p95_ms`` を主指標化、加えて
      ``cold_first_ms`` (cache cold な 1 要求目) を別フィールドで記録 (M-2)。
    - 計測フェーズで ``gc.collect()`` + ``gc.disable()`` し、warmup 前後で
      明示的に GC を制御することで pause を排除 (C-6)。
    - SAMPLE_SIZE 件の同一クエリ反復実行で coefficient of variation (CV) を
      算出し、CV > 0.3 のときレポートに ``unstable=true`` を立てる (C-6)。
    - DB サイズ snapshot を計測前後で取得し latency vs db_size の drift を
      payload に残す (M-4)。
"""

from __future__ import annotations

import gc
import logging
import time
from pathlib import Path

import pytest

from feature_locator.application.search.search_service import (
    SearchService,
    search_service_from_db_path,
)
from feature_locator.calibration.stats import (
    CV_INSTABILITY_THRESHOLD,
    coefficient_of_variation,
)
from tests.benchmark.constants import SAMPLE_SIZE, WARMUP_ROUNDS
from tests.benchmark.helpers import (
    BuiltCorpus,
    collect_environment_metadata,
    measure_latencies,
    write_metrics,
)

logger = logging.getLogger(__name__)

#: NFR-P-01 検索応答 p95 上限 (ms)。本番昇格判定の主指標。
NFR_P_01_P95_MS_LIMIT: float = 600.0

#: ベンチマーク用に投げる検索クエリ列 (gold-set 機能名 + 部分一致用 prefix)。
_QUERIES: tuple[str, ...] = (
    "Akari",
    "Botan",
    "Catalog",
    "Denwa",
    "Eigyou",
    "Furiwake",
    "Gappei",
    "Houkoku",
    "Ikkatsu",
    "Jouhou",
    "BenchFeature",
    "Bench",
)


def _build_payload_warnings(profile_name: str) -> list[str]:
    """C-2 / M-6 整合: 計測条件の限界をレポートに正直に記載する。"""
    warnings: list[str] = []
    if profile_name != "heavy":
        warnings.append(
            "heavy_profile_not_executed: 50 万 file 規模は本タスクで未計測。"
            "T22 初週に本番経路 + UNC I/O で再計測必須 (M-6)。"
        )
    warnings.append(
        "queries_are_prefixes: 自然言語クエリ未含。gold-set 50 件拡充後に再評価。"
    )
    return warnings


def _db_size_bytes(db_path: str) -> int:
    """SQLite ファイルサイズ (WAL/SHM 含む) を返す。"""
    p = Path(db_path)
    total = 0
    for suffix in ("", "-wal", "-shm"):
        fp = Path(str(p) + suffix)
        if fp.exists():
            total += fp.stat().st_size
    return total


def _run_with_gc_control(
    service: SearchService,
    queries: tuple[str, ...],
    request_count: int,
    visible: set[int],
) -> tuple[float, list[float]]:
    """``request_count`` 回ループし、cold first と warm samples を返す。

    Round 2 C-6: 計測区間で gc.collect() → gc.disable() を呼び、
    pause 混入を排除する。終了後に GC を再有効化する。
    """
    # cold first: GC を走らせて clean state を作る
    gc.collect()
    cold_t0 = time.perf_counter()
    service.search(queries[0], limit=20, offset=0, visible_file_ids=visible)
    cold_first_sec = time.perf_counter() - cold_t0

    # warmup
    for i in range(WARMUP_ROUNDS):
        q = queries[(i + 1) % len(queries)]
        service.search(q, limit=20, offset=0, visible_file_ids=visible)

    # 本計測: GC を一旦止めて pause を排除
    gc.collect()
    gc.disable()
    samples: list[float] = []
    try:
        for i in range(request_count):
            q = queries[i % len(queries)]
            t0 = time.perf_counter()
            service.search(q, limit=20, offset=0, visible_file_ids=visible)
            samples.append(time.perf_counter() - t0)
    finally:
        gc.enable()
        gc.collect()

    return cold_first_sec, samples


@pytest.mark.slow
def test_search_latency_p95(benchmark_corpus: BuiltCorpus) -> None:
    """``SearchService.search`` の p50/p95/p99 が NFR-P-01 目標を満たす。

    Round 2 拡張: cold/warm 分離 + CV 計測 + DB drift snapshot。
    """
    service: SearchService = search_service_from_db_path(benchmark_corpus.db_path)
    visible = set(benchmark_corpus.file_ids)  # フル可視 SID 相当
    profile = benchmark_corpus.profile

    # CV 安定性確認のため最低 SAMPLE_SIZE 回ループする (M-3)。
    request_count = max(profile.request_count, SAMPLE_SIZE)

    db_size_before = _db_size_bytes(benchmark_corpus.db_path)
    cold_first_sec, samples = _run_with_gc_control(
        service, _QUERIES, request_count, visible
    )
    db_size_after = _db_size_bytes(benchmark_corpus.db_path)

    stats = measure_latencies(samples)
    cv = coefficient_of_variation([s * 1000.0 for s in samples])
    env_meta = collect_environment_metadata(benchmark_corpus.engine)
    payload_warnings = _build_payload_warnings(profile.name)
    if cv > CV_INSTABILITY_THRESHOLD:
        payload_warnings.append(
            f"measurement_unstable: CV={cv:.3f} > {CV_INSTABILITY_THRESHOLD}; "
            "GC pause / antivirus 等のジッタ混入の可能性。再計測推奨 (Round 2 C-6)。"
        )

    payload = {
        "nfr_id": "NFR-P-01",
        "limit_p95_ms": NFR_P_01_P95_MS_LIMIT,
        "latency": stats.to_dict(),
        "warm_p95_ms": round(stats.p95_ms, 3),
        "cold_first_ms": round(cold_first_sec * 1000.0, 3),
        "cv": round(cv, 4),
        "unstable": cv > CV_INSTABILITY_THRESHOLD,
        "db_size_bytes_before": db_size_before,
        "db_size_bytes_after": db_size_after,
        "db_size_delta_bytes": db_size_after - db_size_before,
        "queries_used": list(_QUERIES),
        "request_count": request_count,
        "warmup_rounds": WARMUP_ROUNDS,
        "scenario": "full_visible_warm",
        "environment": env_meta,
        "warnings": payload_warnings,
        "pass": stats.p95_ms < NFR_P_01_P95_MS_LIMIT,
    }
    write_metrics("NFR-P-01_search_latency", profile, payload)

    logger.info(
        "search latency: p50=%.2fms p95=%.2fms p99=%.2fms (samples=%d, cv=%.3f)",
        stats.p50_ms,
        stats.p95_ms,
        stats.p99_ms,
        stats.samples,
        cv,
    )

    assert stats.p95_ms < NFR_P_01_P95_MS_LIMIT, (
        f"NFR-P-01 violated: p95={stats.p95_ms:.2f}ms "
        f"(limit < {NFR_P_01_P95_MS_LIMIT}ms, samples={stats.samples})"
    )


@pytest.mark.slow
def test_search_latency_acl_restricted(benchmark_corpus: BuiltCorpus) -> None:
    """ACL 制限 (10% 可視) でも p95 が limit 以内であること。

    Round 2 拡張: warm/cold + CV + DB drift。
    """
    service = search_service_from_db_path(benchmark_corpus.db_path)
    n = max(1, len(benchmark_corpus.file_ids) // 10)
    visible = set(benchmark_corpus.file_ids[:n])
    profile = benchmark_corpus.profile

    request_count = max(profile.request_count, SAMPLE_SIZE)
    db_size_before = _db_size_bytes(benchmark_corpus.db_path)
    cold_first_sec, samples = _run_with_gc_control(
        service, _QUERIES, request_count, visible
    )
    db_size_after = _db_size_bytes(benchmark_corpus.db_path)

    stats = measure_latencies(samples)
    cv = coefficient_of_variation([s * 1000.0 for s in samples])
    env_meta = collect_environment_metadata(benchmark_corpus.engine)
    payload_warnings = _build_payload_warnings(profile.name)
    if cv > CV_INSTABILITY_THRESHOLD:
        payload_warnings.append(
            f"measurement_unstable: CV={cv:.3f} > {CV_INSTABILITY_THRESHOLD}"
        )
    write_metrics(
        "NFR-P-01_search_latency_acl",
        profile,
        {
            "nfr_id": "NFR-P-01",
            "scenario": "acl_10pct_visible_warm",
            "latency": stats.to_dict(),
            "warm_p95_ms": round(stats.p95_ms, 3),
            "cold_first_ms": round(cold_first_sec * 1000.0, 3),
            "cv": round(cv, 4),
            "unstable": cv > CV_INSTABILITY_THRESHOLD,
            "db_size_bytes_before": db_size_before,
            "db_size_bytes_after": db_size_after,
            "environment": env_meta,
            "warnings": payload_warnings,
            "pass": stats.p95_ms < NFR_P_01_P95_MS_LIMIT,
        },
    )

    assert stats.p95_ms < NFR_P_01_P95_MS_LIMIT, (
        f"NFR-P-01 (ACL 制限) violated: p95={stats.p95_ms:.2f}ms"
    )
