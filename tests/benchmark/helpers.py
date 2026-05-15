"""ベンチマーク共通 helper (T21 Phase 9、Round 1 DR N-1 で SRP 分割)。

責務 (本ファイルは「測定 helper + I/O のみ」 < 200 行):
    - 再エクスポート (旧 import 経路の後方互換)
    - benchmark_results/ への JSON 結果出力
    - 計測環境メタデータ収集 (NFR-O-05 C-4 対応)

分割ファイル:
    - ``tests/benchmark/fixtures.py`` (LoadProfile / build_corpus / Alembic)
    - ``tests/benchmark/metrics.py`` (percentile / LatencyStats / Bootstrap CI)
    - ``tests/benchmark/constants.py`` (マジックナンバー定数化)

参照:
    - doc/output/37_t21_dr_round1.md M-2 / N-1 / N-4
    - doc/output/39_t21_round1_fixes.md
"""

from __future__ import annotations

import json
import logging
import os
import platform
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.benchmark.constants import SAMPLE_SIZE, TIMEOUT_SEC, WARMUP_ROUNDS
from tests.benchmark.fixtures import (
    PROFILES,
    BuiltCorpus,
    LoadProfile,
    apply_migrations,
    build_corpus,
    get_active_profile,
)
from tests.benchmark.metrics import (
    BootstrapCI,
    LatencyStats,
    bootstrap_ci,
    measure_latencies,
    percentile,
)

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------------
# 環境メタデータ (NFR-O-05 C-4 対応)
# ----------------------------------------------------------------------------


def collect_environment_metadata(engine: Engine | None = None) -> dict[str, Any]:
    """OS / CPU / Python / SQLite / PRAGMA を 1 dict にまとめて返す。

    Round 2 DR M-6: Windows で ``platform.processor()`` が空文字列を返す問題を
    回避するため、``os.cpu_count`` / メモリサイズを併記する。psutil があれば
    より詳細な値を優先採用し、無ければ標準ライブラリにフォールバック。

    Args:
        engine: 与えられた場合 ``PRAGMA journal_mode`` / ``synchronous`` も計上。

    Returns:
        計測レポートに添付するメタデータ。
    """
    cpu_label = platform.processor() or platform.machine() or "unknown"
    cpu_count = os.cpu_count() or 0
    memory_total_mb: int | None = None
    try:
        import psutil  # type: ignore[import-not-found]

        memory_total_mb = int(psutil.virtual_memory().total / (1024 * 1024))
        if not platform.processor():
            cpu_label = (
                f"{platform.machine()} (psutil cores={psutil.cpu_count(logical=True)})"
            )
    except ImportError:
        memory_total_mb = None
    meta: dict[str, Any] = {
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "cpu": cpu_label,
        "cpu_count": cpu_count,
        "memory_total_mb": memory_total_mb,
        "sqlite_runtime": sqlite3.sqlite_version,
        "sqlite_python_module": sqlite3.version,
    }
    if engine is not None:
        try:
            with engine.connect() as conn:
                journal = conn.execute(text("PRAGMA journal_mode")).scalar()
                synchronous = conn.execute(text("PRAGMA synchronous")).scalar()
                page_size = conn.execute(text("PRAGMA page_size")).scalar()
                meta["sqlite_pragma"] = {
                    "journal_mode": str(journal) if journal is not None else None,
                    "synchronous": str(synchronous)
                    if synchronous is not None
                    else None,
                    "page_size": int(page_size) if page_size is not None else None,
                }
        except Exception as exc:  # pragma: no cover - 計測中の安全網
            logger.warning("PRAGMA collection failed: %s", exc)
            meta["sqlite_pragma"] = {"error": str(exc)[:120]}
    return meta


# ----------------------------------------------------------------------------
# 計測結果出力 (M-5 対応: project_root 基点に固定)
# ----------------------------------------------------------------------------


def benchmark_results_dir(project_root: Path | None = None) -> Path:
    """benchmark 結果出力ディレクトリ (``benchmark_results/``、gitignore 済)。

    M-5 対応: 環境変数 ``FL_BENCHMARK_DIR`` が相対パスの場合、
    ``project_root`` (与えられた場合) を基点に解決し、CWD 依存を排除する。
    """
    raw = os.environ.get("FL_BENCHMARK_DIR")
    if raw:
        candidate = Path(raw)
        if not candidate.is_absolute() and project_root is not None:
            candidate = (project_root / candidate).resolve()
    else:
        if project_root is not None:
            candidate = (project_root / "benchmark_results").resolve()
        else:
            candidate = Path("benchmark_results").resolve()
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def write_metrics(
    name: str,
    profile: LoadProfile,
    payload: dict[str, Any],
    *,
    project_root: Path | None = None,
) -> Path:
    """benchmark_results/<name>/<profile>_<ts>.json として書き出す。"""
    out_dir = benchmark_results_dir(project_root=project_root) / name
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    body = {
        "name": name,
        "profile": profile.name,
        "profile_config": {
            "file_count": profile.file_count,
            "feature_count": profile.feature_count,
            "user_count": profile.user_count,
            "concurrent_users": profile.concurrent_users,
            "request_count": profile.request_count,
        },
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "metrics": payload,
    }
    out_path = out_dir / f"{profile.name}_{ts}.json"
    out_path.write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("benchmark metrics written: %s", out_path)
    return out_path


__all__ = [
    "PROFILES",
    "SAMPLE_SIZE",
    "TIMEOUT_SEC",
    "WARMUP_ROUNDS",
    "BootstrapCI",
    "BuiltCorpus",
    "LatencyStats",
    "LoadProfile",
    "apply_migrations",
    "benchmark_results_dir",
    "bootstrap_ci",
    "build_corpus",
    "collect_environment_metadata",
    "get_active_profile",
    "measure_latencies",
    "percentile",
    "write_metrics",
]
