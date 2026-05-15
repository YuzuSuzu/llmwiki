"""Calibration 統計ユーティリティ (T21 Round 2 DR C-1 対応)。

DR Round 2 C-1: ``scripts/calibrate_quality.py`` から ``tests/benchmark/metrics``
への本番経路汚染を解消するため、Bootstrap / Wilcoxon / LatencyStats を
``feature_locator.calibration.stats`` に集約した。

公開 API:
    - :class:`BootstrapCI`, :func:`bootstrap_ci`, :func:`bootstrap_ci_bca`
    - :class:`StatTestResult`, :func:`paired_wilcoxon`
    - :class:`LatencyStats`, :func:`measure_latencies`, :func:`coefficient_of_variation`
    - :func:`percentile`
"""

from __future__ import annotations

from feature_locator.calibration.stats import (
    CI_WIDE_THRESHOLD,
    SMALL_SAMPLE_THRESHOLD,
    BootstrapCI,
    LatencyStats,
    StatTestResult,
    bootstrap_ci,
    bootstrap_ci_bca,
    coefficient_of_variation,
    measure_latencies,
    paired_wilcoxon,
    percentile,
)

__all__ = [
    "CI_WIDE_THRESHOLD",
    "SMALL_SAMPLE_THRESHOLD",
    "BootstrapCI",
    "LatencyStats",
    "StatTestResult",
    "bootstrap_ci",
    "bootstrap_ci_bca",
    "coefficient_of_variation",
    "measure_latencies",
    "paired_wilcoxon",
    "percentile",
]
