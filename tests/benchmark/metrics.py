"""benchmark 用 latency / 統計 helper (T21 Round 2 DR C-1 で本番側へ移設)。

Round 2 DR C-1 対応:
    本番スクリプト ``scripts/calibrate_quality.py`` から ``tests.benchmark.metrics``
    を直接 import していたことを是正するため、Bootstrap / Wilcoxon / LatencyStats /
    percentile を ``src/feature_locator/calibration/stats.py`` に移設した。
    本ファイルは tests のみが参照する薄い再 export スイッチ。

    新規コードは ``feature_locator.calibration.stats`` を直接 import する事。
"""

from __future__ import annotations

from feature_locator.calibration.stats import (
    BOOTSTRAP_CI_ALPHA,
    BOOTSTRAP_SAMPLES,
    CI_WIDE_THRESHOLD,
    CV_INSTABILITY_THRESHOLD,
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
    "BOOTSTRAP_CI_ALPHA",
    "BOOTSTRAP_SAMPLES",
    "CI_WIDE_THRESHOLD",
    "CV_INSTABILITY_THRESHOLD",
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
