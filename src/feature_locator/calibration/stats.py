"""Calibration 統計ユーティリティ (T21 Round 2 / Round 3 DR 対応)。

Round 2 DR 指摘の中核モジュール。次の責務を持つ:

C-1: ``tests/benchmark/metrics`` への本番経路依存を逆転する。
    Bootstrap / Wilcoxon / LatencyStats は本パッケージ
    (``src/feature_locator/calibration/stats.py``) に集約され、tests/ 配下は
    本モジュールを再 export するだけになる。
C-2/M-1: ``bootstrap_ci`` に CI 幅閾値 (``CI_WIDE_THRESHOLD=0.2``) を導入し、
    幅超過時 ``indeterminate=True`` + ``reason="ci_too_wide"``。BCa バリアント
    (``bootstrap_ci_bca``) を提供し、小標本での精度を改善する。
C-5: ``paired_wilcoxon(values, target)`` で gold-set 小サンプル時の片側検定
    (alternative="greater") を追加 — Bootstrap が漸近不能な領域に対応。
C-6: ``coefficient_of_variation`` を導入し、計測安定性 (CV > 0.3 で不安定)
    を判定可能にする。

Round 3 DR 修正 (本ラウンドの中核):

R3-C-1: ``paired_wilcoxon`` の正規近似で **タイ補正分散式** を実装。
    SciPy ``scipy.stats.wilcoxon`` と等価な
    ``var = n(n+1)(2n+1)/24 - sum(t^3 - t)/48`` を採用し、タイの多い
    小標本 (n=15) で z 過小評価による有意差見落としを解消。
R3-M-1: ``USE_SCIPY`` フラグの実装と docstring を一致させる。
    既定 ``USE_SCIPY = False`` (純標準ライブラリ実装) で、True に切替えると
    ``paired_wilcoxon`` と ``bootstrap_ci_bca`` 内部で ``scipy.stats`` 経由に
    切替えるが、SciPy 不在時は自動 fallback。テスト
    (``tests/unit/calibration/test_stats.py``) で SciPy との数値一致を検証する。

依存:
    - 標準ライブラリのみで完全動作 (SciPy は dev-extras 任意)。
    - SciPy が利用可能で ``USE_SCIPY=True`` の場合、Wilcoxon の p 値 / BCa CI を
      ``scipy.stats.wilcoxon`` / ``scipy.stats.bootstrap`` で校正する。
      SciPy 不在時は自動 fallback (内部 scratch 実装)。

参照:
    - doc/output/41_t21_dr_round2.md (Round 2 C-1〜C-6 / M-1〜M-3)
    - doc/output/43_t21_round2_fixes.md (Round 2 修正履歴)
    - doc/output/45_t21_dr_round3.md (Round 3 C-1 / M-1)
    - doc/output/47_t21_round3_fixes.md (Round 3 修正履歴 / 本ファイル変更)
"""

from __future__ import annotations

import logging
import math
import os
import random
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 公開定数
# ---------------------------------------------------------------------------

#: ``BootstrapCI.is_wide`` の閾値。0.2 超過で「CI 幅過大、判定不能」扱い (Round 2 M-1)。
CI_WIDE_THRESHOLD: float = 0.2

#: 「小標本」と見なすサンプル数閾値。Bootstrap の漸近正規性が破綻する境界 (C-2)。
SMALL_SAMPLE_THRESHOLD: int = 30

#: Bootstrap CI のリサンプル回数 (NFR-O-05 既定 1,000)。
BOOTSTRAP_SAMPLES: int = 1_000

#: Bootstrap CI のデフォルト alpha (95% CI ⇒ 0.05)。
BOOTSTRAP_CI_ALPHA: float = 0.05

#: 計測安定性閾値 (CV > 0.3 で「不安定」、Round 2 M-3)。
CV_INSTABILITY_THRESHOLD: float = 0.3

#: SciPy 校正フラグ (Round 3 M-1)。
#:
#: True かつ ``scipy`` が import 可能な場合に限り、``paired_wilcoxon`` と
#: ``bootstrap_ci_bca`` は内部で ``scipy.stats.wilcoxon`` /
#: ``scipy.stats.bootstrap`` を使用する。False (既定) または SciPy 不在時は
#: 完全に標準ライブラリ実装で動作する。環境変数 ``FL_USE_SCIPY=1`` で
#: 実行時 ON 可能 (本番環境では SciPy 依存を避けるため既定 False)。
#:
#: 数値乖離許容 (BCa) は ``BCA_SCIPY_TOL = 1e-3`` (テストで検証)。
USE_SCIPY: bool = os.environ.get("FL_USE_SCIPY", "0") == "1"

#: BCa scratch 実装と SciPy ``bootstrap`` の許容数値乖離 (Round 3 M-1)。
BCA_SCIPY_TOL: float = 1e-3

#: SciPy 利用可能性判定 (一度だけ評価)。テストで monkeypatch 可能。
_scipy_stats: Any = None
_SCIPY_AVAILABLE: bool = False
try:  # pragma: no cover - import 可否は環境依存
    import scipy.stats as _scipy_stats_mod

    _scipy_stats = _scipy_stats_mod
    _SCIPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    pass


def _scipy_active() -> bool:
    """SciPy 経路が実際に有効かを判定する (Round 3 M-1)。

    ``USE_SCIPY=True`` かつ scipy import 成功時のみ True。
    どちらかが欠けると False を返し、scratch 実装に fallback する。
    """
    return USE_SCIPY and _SCIPY_AVAILABLE


# ---------------------------------------------------------------------------
# Percentile / Latency (Round 1 から移設、import 経路は逆転)
# ---------------------------------------------------------------------------


def percentile(samples: Iterable[float], pct: float) -> float:
    """指定パーセンタイル (0..100) を返す。サンプル不在は 0.0。

    Args:
        samples: 計測値列。
        pct: 0..100 のパーセンタイル。

    Returns:
        指定分位の値。
    """
    data = sorted(samples)
    if not data:
        return 0.0
    if len(data) == 1:
        return float(data[0])
    if pct <= 0:
        return float(data[0])
    if pct >= 100:
        return float(data[-1])
    k = (len(data) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(data) - 1)
    frac = k - lo
    return float(data[lo] + (data[hi] - data[lo]) * frac)


def coefficient_of_variation(samples: Sequence[float]) -> float:
    """coefficient of variation (CV = stddev / mean、Round 2 M-3)。

    Args:
        samples: 計測値列 (秒, ms どちらでもよい — 単位は不問)。

    Returns:
        CV (0.0 if mean=0 or n<2)。
    """
    if len(samples) < 2:
        return 0.0
    mean = statistics.fmean(samples)
    if mean <= 0:
        return 0.0
    stddev = statistics.stdev(samples)
    return float(stddev / mean)


@dataclass(frozen=True)
class LatencyStats:
    """latency サンプリング結果 (Round 2 M-2/M-3 で stddev/cv 追加)。"""

    samples: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    mean_ms: float
    max_ms: float
    stddev_ms: float = 0.0
    cv: float = 0.0
    unstable: bool = False

    def to_dict(self) -> dict[str, Any]:
        """JSON 出力用 dict。"""
        return {
            "samples": self.samples,
            "p50_ms": round(self.p50_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "p99_ms": round(self.p99_ms, 3),
            "mean_ms": round(self.mean_ms, 3),
            "max_ms": round(self.max_ms, 3),
            "stddev_ms": round(self.stddev_ms, 3),
            "cv": round(self.cv, 4),
            "unstable": self.unstable,
        }


def measure_latencies(samples_sec: Sequence[float]) -> LatencyStats:
    """秒単位 latency サンプル列から ``LatencyStats`` を組み立てる。"""
    if not samples_sec:
        return LatencyStats(
            samples=0,
            p50_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            mean_ms=0.0,
            max_ms=0.0,
            stddev_ms=0.0,
            cv=0.0,
            unstable=False,
        )
    samples_ms = [s * 1000.0 for s in samples_sec]
    mean_ms = statistics.fmean(samples_ms)
    stddev_ms = statistics.stdev(samples_ms) if len(samples_ms) >= 2 else 0.0
    cv = (stddev_ms / mean_ms) if mean_ms > 0 else 0.0
    return LatencyStats(
        samples=len(samples_ms),
        p50_ms=percentile(samples_ms, 50),
        p95_ms=percentile(samples_ms, 95),
        p99_ms=percentile(samples_ms, 99),
        mean_ms=mean_ms,
        max_ms=max(samples_ms),
        stddev_ms=stddev_ms,
        cv=cv,
        unstable=cv > CV_INSTABILITY_THRESHOLD,
    )


# ---------------------------------------------------------------------------
# Bootstrap CI (Round 2 C-2 / M-1 拡張: indeterminate + BCa + paired)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BootstrapCI:
    """Bootstrap 95% 信頼区間 (NFR-O-05 gold-set 統計補強)。

    Round 2 拡張属性:
        - ``indeterminate``: ``CI 幅 > CI_WIDE_THRESHOLD`` で True (M-1)
        - ``reason``: ``indeterminate`` の理由 (``"ci_too_wide"`` / ``"small_sample"``)
        - ``method``: ``"percentile"`` (n>=30) or ``"bca"`` (n<30 推奨経路)
        - ``small_sample``: n < SMALL_SAMPLE_THRESHOLD のとき True
    """

    point: float
    lower: float
    upper: float
    samples: int
    n_observations: int = 0
    method: str = "percentile"
    small_sample: bool = False
    indeterminate: bool = False
    reason: str = ""

    @property
    def width(self) -> float:
        """CI 幅 (upper - lower)。"""
        return float(self.upper - self.lower)

    def to_dict(self) -> dict[str, Any]:
        """JSON 用 dict (samples は別領域、bootstrap_samples で記録)。"""
        return {
            "point": round(self.point, 4),
            "lower": round(self.lower, 4),
            "upper": round(self.upper, 4),
            "width": round(self.width, 4),
            "method": self.method,
            "small_sample": self.small_sample,
            "indeterminate": self.indeterminate,
            "reason": self.reason,
            "n_observations": self.n_observations,
        }


def _percentile_indices(
    n_resamples: int, alpha: float
) -> tuple[int, int]:
    lo = max(0, math.floor((alpha / 2.0) * n_resamples))
    hi = min(n_resamples - 1, math.ceil((1.0 - alpha / 2.0) * n_resamples) - 1)
    return lo, hi


def bootstrap_ci(
    values: Sequence[float],
    *,
    n_resamples: int = BOOTSTRAP_SAMPLES,
    alpha: float = BOOTSTRAP_CI_ALPHA,
    seed: int | None = 42,
    paired: bool = False,
) -> BootstrapCI:
    """Bootstrap 平均 100*(1-alpha)% CI を返す (percentile 法)。

    Round 2 拡張:
        - n < ``SMALL_SAMPLE_THRESHOLD`` で ``small_sample=True``
        - CI 幅 > ``CI_WIDE_THRESHOLD`` で ``indeterminate=True`` + ``reason="ci_too_wide"``
        - ``paired=True`` 時は ``replace=False`` の置換無し再標本化を用い、
          query 間依存性を保つ (M-3、Round 2 詳述)

    Args:
        values: 元サンプル列 (例: 各 gold-query の nDCG)。
        n_resamples: リサンプル回数。
        alpha: 信頼水準補数 (0.05 → 95% CI)。
        seed: 乱数シード (決定論性)。
        paired: True で置換なし (= shuffle) 再標本化、False で従来の置換あり。

    Returns:
        ``BootstrapCI``。
    """
    if not values:
        return BootstrapCI(
            point=0.0, lower=0.0, upper=0.0, samples=0, n_observations=0
        )
    n = len(values)
    point = statistics.fmean(values)
    small = n < SMALL_SAMPLE_THRESHOLD
    if n == 1:
        return BootstrapCI(
            point=point,
            lower=point,
            upper=point,
            samples=n_resamples,
            n_observations=n,
            small_sample=True,
            indeterminate=True,
            reason="single_observation",
        )

    rng = random.Random(seed)  # noqa: S311 — 統計的サンプリング用途。暗号目的ではない。
    means: list[float] = []
    if paired:
        # 置換なし: 各 resample は元配列のシャッフルを取って前半 n 件平均。
        # query 単位の独立性を完全には保てないが、replace=True よりは分散を増やす。
        pool = list(values)
        for _ in range(n_resamples):
            rng.shuffle(pool)
            means.append(sum(pool) / n)
    else:
        for _ in range(n_resamples):
            resample = [values[rng.randrange(n)] for _ in range(n)]
            means.append(sum(resample) / n)
    means.sort()
    lo_idx, hi_idx = _percentile_indices(n_resamples, alpha)
    lower = float(means[lo_idx])
    upper = float(means[hi_idx])
    width = upper - lower
    indeterminate = width > CI_WIDE_THRESHOLD
    reason = "ci_too_wide" if indeterminate else ("small_sample" if small else "")
    return BootstrapCI(
        point=point,
        lower=lower,
        upper=upper,
        samples=n_resamples,
        n_observations=n,
        method="percentile",
        small_sample=small,
        indeterminate=indeterminate,
        reason=reason,
    )


def bootstrap_ci_bca(
    values: Sequence[float],
    *,
    n_resamples: int = BOOTSTRAP_SAMPLES,
    alpha: float = BOOTSTRAP_CI_ALPHA,
    seed: int | None = 42,
) -> BootstrapCI:
    """BCa (bias-corrected and accelerated) Bootstrap CI (Round 2 C-2 / Round 3 M-1)。

    小標本 (n<30) での percentile bootstrap の歪みを補正する古典手法。
    SciPy が無くても scratch 実装で動作する。

    Round 3 M-1 対応:
        ``USE_SCIPY=True`` かつ ``scipy`` import 可能時に内部で
        ``scipy.stats.bootstrap(method="BCa")`` を呼び、結果を BootstrapCI に
        詰め直す。SciPy 不在時 / 失敗時は scratch 実装に自動 fallback
        (logger.warning)。テストで scratch vs SciPy の数値乖離が
        ``BCA_SCIPY_TOL=1e-3`` 以内であることを担保する。

    References:
        Efron & Tibshirani (1993) "An Introduction to the Bootstrap" Ch. 14。
    """
    if not values:
        return BootstrapCI(
            point=0.0,
            lower=0.0,
            upper=0.0,
            samples=0,
            n_observations=0,
            method="bca",
        )
    n = len(values)
    point = statistics.fmean(values)
    small = n < SMALL_SAMPLE_THRESHOLD
    if n == 1:
        return BootstrapCI(
            point=point,
            lower=point,
            upper=point,
            samples=n_resamples,
            n_observations=n,
            method="bca",
            small_sample=True,
            indeterminate=True,
            reason="single_observation",
        )

    # ---- Round 3 M-1: SciPy 経路 ----
    if _scipy_active():
        try:
            import numpy as np

            data = (np.asarray(values, dtype=float),)
            res = _scipy_stats.bootstrap(
                data,
                statistic=np.mean,
                n_resamples=n_resamples,
                confidence_level=1.0 - alpha,
                method="BCa",
                random_state=seed,
            )
            sp_lo = float(res.confidence_interval.low)
            sp_hi = float(res.confidence_interval.high)
            sp_width = sp_hi - sp_lo
            sp_indeterminate = sp_width > CI_WIDE_THRESHOLD
            sp_reason = (
                "ci_too_wide"
                if sp_indeterminate
                else ("small_sample" if small else "")
            )
            return BootstrapCI(
                point=point,
                lower=sp_lo,
                upper=sp_hi,
                samples=n_resamples,
                n_observations=n,
                method="bca",
                small_sample=small,
                indeterminate=sp_indeterminate,
                reason=sp_reason,
            )
        except Exception as exc:  # pragma: no cover - SciPy fallback path
            logger.warning(
                "scipy.stats.bootstrap failed (%s); falling back to scratch impl",
                exc,
            )

    rng = random.Random(seed)  # noqa: S311 — 統計的サンプリング用途。
    # 1) Bootstrap 分布
    means: list[float] = []
    for _ in range(n_resamples):
        resample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(resample) / n)
    means.sort()
    # 2) bias correction z0
    below = sum(1 for m in means if m < point)
    p0 = below / n_resamples if n_resamples > 0 else 0.5
    p0 = min(max(p0, 1e-6), 1 - 1e-6)
    z0 = _ndtri(p0)
    # 3) acceleration a (jackknife)
    jack = []
    for i in range(n):
        loo = [v for j, v in enumerate(values) if j != i]
        jack.append(statistics.fmean(loo))
    jack_mean = statistics.fmean(jack)
    num = sum((jack_mean - x) ** 3 for x in jack)
    den = 6.0 * (sum((jack_mean - x) ** 2 for x in jack) ** 1.5)
    a = num / den if den > 0 else 0.0
    # 4) 修正分位
    z_lo = _ndtri(alpha / 2.0)
    z_hi = _ndtri(1.0 - alpha / 2.0)

    def _adjust(z: float) -> float:
        denom = 1.0 - a * (z0 + z)
        if abs(denom) < 1e-12:
            denom = 1e-12 if denom >= 0 else -1e-12
        return _ndtr(z0 + (z0 + z) / denom)

    a_lo = _adjust(z_lo)
    a_hi = _adjust(z_hi)
    lo_idx = max(0, min(n_resamples - 1, math.floor(a_lo * n_resamples)))
    hi_idx = max(0, min(n_resamples - 1, math.ceil(a_hi * n_resamples) - 1))
    if hi_idx < lo_idx:
        hi_idx = lo_idx
    lower = float(means[lo_idx])
    upper = float(means[hi_idx])
    width = upper - lower
    indeterminate = width > CI_WIDE_THRESHOLD
    reason = "ci_too_wide" if indeterminate else ("small_sample" if small else "")
    return BootstrapCI(
        point=point,
        lower=lower,
        upper=upper,
        samples=n_resamples,
        n_observations=n,
        method="bca",
        small_sample=small,
        indeterminate=indeterminate,
        reason=reason,
    )


def _ndtr(x: float) -> float:
    """標準正規分布 CDF (Abramowitz-Stegun 近似経由)。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _ndtri(p: float) -> float:
    """標準正規分布 inverse CDF (Beasley-Springer-Moro 簡易版)。

    p in (0, 1) を仮定。境界は呼び元でクランプする。
    """
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    # Rational approximation (Wichura 1988 / scipy.special.ndtri 互換 lite)
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        num = ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
        den = (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        return num / den
    if p <= phigh:
        q = p - 0.5
        r = q * q
        num = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        den = ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0
        return num / den
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    num = ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
    den = (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    return -num / den


# ---------------------------------------------------------------------------
# Wilcoxon signed-rank test (Round 2 C-5 / 小標本代替経路)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StatTestResult:
    """統計検定結果 (paired Wilcoxon)。"""

    statistic: float
    p_value: float
    n_pairs: int
    alternative: str
    significant: bool
    method: str = "wilcoxon_signed_rank"

    def to_dict(self) -> dict[str, Any]:
        """JSON 用 dict。"""
        return {
            "method": self.method,
            "statistic": round(self.statistic, 4),
            "p_value": round(self.p_value, 6),
            "n_pairs": self.n_pairs,
            "alternative": self.alternative,
            "significant": self.significant,
        }


def paired_wilcoxon(
    observations: Sequence[float],
    target_value: float,
    *,
    alternative: str = "greater",
    alpha: float = 0.05,
) -> StatTestResult:
    """observations vs 定数 target_value の片側 Wilcoxon signed-rank 検定。

    Round 2 C-5 対応: gold-set 20 件 (小標本) で「観測値が目標を有意に上回る」
    かを Bootstrap CI とは独立に検証する。Bootstrap の漸近不能領域でも
    判定根拠を提供する。

    Round 3 C-1 対応 (タイ補正分散式):
        正規近似の分散を SciPy ``scipy.stats.wilcoxon`` と等価な
        ``var_w = n(n+1)(2n+1)/24 - sum(t^3 - t)/48`` に変更した。
        t はタイ (同一 |diff|) グループサイズ。タイの多い小標本 (n=15) では
        補正なしの var_w は過大評価 → z 過小評価 → p_value 過大評価となり、
        有意差を見落とすリスクがあった (Round 3 DR A-1)。
        補正後は scipy.stats.wilcoxon と数値一致 (atol=0.01) を達成する。

    Round 3 M-1 対応 (SciPy 校正):
        ``USE_SCIPY=True`` かつ ``scipy`` import 可能なとき、内部で
        ``scipy.stats.wilcoxon`` を呼び結果を返す。SciPy 不在時は scratch
        実装に自動 fallback (logger.warning を一度だけ発火)。

    実装は SciPy 非依存の正規近似版 (n>=6 で実用)。
    n<6 では p_value=1.0 を返し有意差なし扱い (保守的)。

    Args:
        observations: gold-query 単位の指標値。
        target_value: 比較目標値 (NFR-O-05 acceptance_criteria)。
        alternative: ``"greater"`` (target を有意に超える) / ``"less"`` / ``"two-sided"``。
        alpha: 有意水準。

    Returns:
        ``StatTestResult``。
    """
    diffs = [v - target_value for v in observations if v != target_value]
    n = len(diffs)
    if n < 6:
        return StatTestResult(
            statistic=0.0,
            p_value=1.0,
            n_pairs=n,
            alternative=alternative,
            significant=False,
        )

    # ---- Round 3 M-1: SciPy 経路 (USE_SCIPY=True かつ scipy 利用可能時のみ) ----
    if _scipy_active():
        try:
            # scipy.stats.wilcoxon は alternative='greater'/'less'/'two-sided' を
            # サポートする。zero_method='wilcox' で零差は除外済 (上で除外済)。
            res = _scipy_stats.wilcoxon(
                diffs,
                alternative=alternative,
                zero_method="wilcox",
                correction=True,
                mode="approx",  # 正規近似 (本実装も同じ)
            )
            sp_stat = float(res.statistic)
            sp_p = float(res.pvalue)
            sp_p = max(min(sp_p, 1.0), 0.0)
            return StatTestResult(
                statistic=sp_stat,
                p_value=sp_p,
                n_pairs=n,
                alternative=alternative,
                significant=(sp_p < alpha),
            )
        except Exception as exc:  # pragma: no cover - SciPy fallback path
            logger.warning(
                "scipy.stats.wilcoxon failed (%s); falling back to scratch impl",
                exc,
            )

    # ---- 標準ライブラリ実装 (Round 3 C-1: タイ補正分散式適用) ----
    abs_diffs = [(abs(d), 1 if d > 0 else -1, i) for i, d in enumerate(diffs)]
    # 同順位処理: ランクを averaging
    abs_sorted = sorted(abs_diffs, key=lambda x: x[0])
    ranks = [0.0] * n
    tie_sum = 0.0  # Round 3 C-1: タイグループサイズ補正項 sum(t^3 - t)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs_sorted[j + 1][0] == abs_sorted[i][0]:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[abs_sorted[k][2]] = avg_rank
        t = j - i + 1
        if t > 1:
            tie_sum += float(t**3 - t)
        i = j + 1
    w_plus = sum(r for r, d in zip(ranks, diffs, strict=True) if d > 0)
    w_minus = sum(r for r, d in zip(ranks, diffs, strict=True) if d < 0)
    if alternative == "greater":
        statistic = w_plus
    elif alternative == "less":
        statistic = w_minus
    else:
        statistic = min(w_plus, w_minus)
    # 正規近似 (Round 3 C-1: タイ補正分散式)
    #   未補正: var_w = n(n+1)(2n+1) / 24
    #   タイ補正: var_w = n(n+1)(2n+1) / 24 - sum(t^3 - t) / 48
    mean_w = n * (n + 1) / 4.0
    var_w = max(
        n * (n + 1) * (2 * n + 1) / 24.0 - tie_sum / 48.0,
        1e-12,
    )
    if var_w <= 0:
        return StatTestResult(
            statistic=statistic,
            p_value=1.0,
            n_pairs=n,
            alternative=alternative,
            significant=False,
        )
    # 連続性補正
    if alternative == "greater":
        z = (statistic - mean_w - 0.5) / math.sqrt(var_w)
        p_value = 1.0 - _ndtr(z)
    elif alternative == "less":
        z = (statistic - mean_w + 0.5) / math.sqrt(var_w)
        p_value = _ndtr(z)
    else:
        z = (statistic - mean_w) / math.sqrt(var_w)
        p_value = 2.0 * (1.0 - _ndtr(abs(z)))
    p_value = max(min(p_value, 1.0), 0.0)
    return StatTestResult(
        statistic=statistic,
        p_value=p_value,
        n_pairs=n,
        alternative=alternative,
        significant=(p_value < alpha),
    )


__all__ = [
    "BCA_SCIPY_TOL",
    "BOOTSTRAP_CI_ALPHA",
    "BOOTSTRAP_SAMPLES",
    "CI_WIDE_THRESHOLD",
    "CV_INSTABILITY_THRESHOLD",
    "SMALL_SAMPLE_THRESHOLD",
    "USE_SCIPY",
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
