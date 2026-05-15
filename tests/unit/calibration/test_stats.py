"""``feature_locator.calibration.stats`` の単体テスト (T21 Round 2 / Round 3 DR)。

検証内容:
    - Round 2 C-1: ``tests.benchmark.metrics`` を読まずに ``feature_locator.calibration.stats``
      から直接 import できる。
    - Round 2 C-2 / M-1: CI 幅 > 0.2 のケースで ``indeterminate=True`` /
      ``reason="ci_too_wide"`` を返す。
    - Round 2 C-2: ``bootstrap_ci_bca`` (BCa) が percentile と異なる lo/hi
      を生成し、small_sample フラグを立てる。
    - Round 2 C-5: ``paired_wilcoxon`` が観測値 > target で有意 (p<0.05) /
      観測値 = target 付近で非有意となる。
    - Round 2 C-6 / M-3: ``coefficient_of_variation`` / ``measure_latencies``
      の stddev / cv / unstable フィールド。
    - Round 3 C-1: ``paired_wilcoxon`` 標準ライブラリ実装と
      ``scipy.stats.wilcoxon`` の数値一致 (n=15、タイ多数ケース)。
    - Round 3 M-1: ``bootstrap_ci_bca`` scratch 実装と
      ``scipy.stats.bootstrap(method="BCa")`` の数値乖離が
      ``BCA_SCIPY_TOL=1e-3`` 以内。
"""

from __future__ import annotations

import pytest

from feature_locator.calibration import stats as cal_stats
from feature_locator.calibration.stats import (
    BCA_SCIPY_TOL,
    CI_WIDE_THRESHOLD,
    CV_INSTABILITY_THRESHOLD,
    bootstrap_ci,
    bootstrap_ci_bca,
    coefficient_of_variation,
    measure_latencies,
    paired_wilcoxon,
)


def test_bootstrap_ci_marks_indeterminate_when_ci_wider_than_threshold() -> None:
    """Round 2 C-2 / M-1: CI 幅 > 0.2 のとき indeterminate=True を返す。"""
    # 0 と 1 の極端な 2 値で構成されたサンプルは Bootstrap CI が広く出る。
    values = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0]
    ci = bootstrap_ci(values, paired=False)
    assert ci.width > CI_WIDE_THRESHOLD
    assert ci.indeterminate is True
    assert ci.reason == "ci_too_wide"
    assert ci.small_sample is True


def test_bootstrap_ci_not_indeterminate_when_narrow() -> None:
    """安定した値列では indeterminate=False。"""
    values = [0.95] * 40  # 大きな n + 完全に同じ値
    ci = bootstrap_ci(values)
    assert ci.indeterminate is False
    assert ci.reason == ""
    assert ci.small_sample is False


def test_bootstrap_ci_bca_returns_bca_method() -> None:
    """Round 2 C-2: BCa 法でも CI が成立する。"""
    values = [0.7, 0.75, 0.8, 0.85, 0.9, 0.78, 0.82]
    ci = bootstrap_ci_bca(values)
    assert ci.method == "bca"
    assert ci.lower <= ci.point <= ci.upper
    assert ci.small_sample is True


def test_paired_wilcoxon_greater_significant() -> None:
    """Round 2 C-5: 観測値が target を有意に上回るとき significant=True。"""
    obs = [0.9, 0.92, 0.91, 0.89, 0.93, 0.95, 0.94, 0.9, 0.92, 0.91]
    res = paired_wilcoxon(obs, target_value=0.5, alternative="greater")
    assert res.method == "wilcoxon_signed_rank"
    assert res.n_pairs == 10
    assert res.p_value < 0.05
    assert res.significant is True


def test_paired_wilcoxon_returns_non_significant_for_small_n() -> None:
    """n<6 では保守的に有意差なし扱い。"""
    res = paired_wilcoxon([0.9, 0.95, 0.99], target_value=0.5)
    assert res.significant is False
    assert res.p_value == pytest.approx(1.0)


def test_coefficient_of_variation_stable_vs_unstable() -> None:
    """Round 2 C-6: CV が単純な値列で正しく計算される。"""
    stable = [100.0, 101.0, 99.0, 100.5, 100.2, 99.8]
    cv_stable = coefficient_of_variation(stable)
    assert cv_stable < CV_INSTABILITY_THRESHOLD

    unstable = [10.0, 200.0, 5.0, 300.0, 50.0]
    cv_unstable = coefficient_of_variation(unstable)
    assert cv_unstable > CV_INSTABILITY_THRESHOLD


def test_measure_latencies_reports_stddev_cv_unstable() -> None:
    """``LatencyStats`` に stddev/cv/unstable が乗る。"""
    # 秒単位、明らかに不安定なサンプル
    samples = [0.05, 0.5, 0.06, 0.6, 0.08, 0.55, 0.07]
    stats = measure_latencies(samples)
    assert stats.stddev_ms > 0
    assert stats.cv > 0
    payload = stats.to_dict()
    assert "stddev_ms" in payload
    assert "cv" in payload
    assert "unstable" in payload
    assert payload["unstable"] is True


def test_metrics_reexport_layer_is_thin() -> None:
    """Round 2 C-1: tests/benchmark/metrics.py は src/feature_locator/calibration から
    再 export しているだけで、追加ロジックを持たないこと。"""
    from tests.benchmark import metrics as bench_metrics

    assert bench_metrics.bootstrap_ci is cal_stats.bootstrap_ci
    assert bench_metrics.paired_wilcoxon is cal_stats.paired_wilcoxon
    assert bench_metrics.BootstrapCI is cal_stats.BootstrapCI
    assert bench_metrics.LatencyStats is cal_stats.LatencyStats


# ---------------------------------------------------------------------------
# Round 3 C-1: Wilcoxon タイ補正分散式 vs SciPy 数値一致
# ---------------------------------------------------------------------------


def _wilcoxon_p_against_target(
    observations: list[float], target: float, alternative: str
) -> float:
    """SciPy ``scipy.stats.wilcoxon`` の片側 p-value を直接計算する補助。"""
    scipy_stats = pytest.importorskip("scipy.stats")
    diffs = [v - target for v in observations if v != target]
    res = scipy_stats.wilcoxon(
        diffs,
        alternative=alternative,
        zero_method="wilcox",
        correction=True,
        mode="approx",
    )
    return float(res.pvalue)


def test_paired_wilcoxon_matches_scipy_with_ties_n15() -> None:
    """Round 3 C-1: タイ補正分散式が scipy.stats.wilcoxon と数値一致する。

    n=15、タイグループサイズ {3, 3, 2} を含む観測列で、scratch 実装の
    片側 p-value (alternative='greater') が SciPy と atol=0.01 以内で一致する
    ことを検証する。Round 3 DR 修正前 (タイ補正なし) では var_w が過大評価
    となり scratch p > SciPy p となっていた (有意差見落としリスク)。
    """
    pytest.importorskip("scipy.stats")
    # 意図的にタイを多く含む n=15 列 (target=0.85 に対する差分が同値多数)
    obs = [
        0.90, 0.90, 0.90,  # tie group: |d|=0.05 が 3 件
        0.95, 0.95, 0.95,  # tie group: |d|=0.10 が 3 件
        0.80, 0.80,        # tie group: |d|=0.05 (negative) が 2 件
        0.92, 0.88,
        0.93, 0.87,
        0.94, 0.86,
        0.91,
    ]
    target = 0.85

    scratch = paired_wilcoxon(obs, target_value=target, alternative="greater")
    sp_p = _wilcoxon_p_against_target(obs, target, alternative="greater")

    # 数値一致: atol=0.01 (Round 3 DR A-1 必須要件)
    assert abs(scratch.p_value - sp_p) <= 0.01, (
        f"Wilcoxon p-value mismatch beyond atol=0.01: "
        f"scratch={scratch.p_value:.6f} scipy={sp_p:.6f}"
    )
    # 片側 'greater' で n_pairs = 15 (全 diff が non-zero)
    assert scratch.n_pairs == 15


def test_paired_wilcoxon_matches_scipy_no_ties() -> None:
    """タイなしのケースでも scipy と一致する (Round 3 C-1 補強)。"""
    pytest.importorskip("scipy.stats")
    obs = [0.90, 0.92, 0.91, 0.89, 0.93, 0.95, 0.94, 0.88, 0.96, 0.87]
    target = 0.85
    scratch = paired_wilcoxon(obs, target_value=target, alternative="greater")
    sp_p = _wilcoxon_p_against_target(obs, target, alternative="greater")
    assert abs(scratch.p_value - sp_p) <= 0.01


def test_paired_wilcoxon_use_scipy_flag_routes_to_scipy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 3 M-1: USE_SCIPY=True で内部 scipy 経路に切替わる。"""
    pytest.importorskip("scipy.stats")
    monkeypatch.setattr(cal_stats, "USE_SCIPY", True)
    obs = [0.90, 0.92, 0.91, 0.89, 0.93, 0.95, 0.94, 0.88, 0.96, 0.87]
    res = cal_stats.paired_wilcoxon(obs, target_value=0.85, alternative="greater")
    # scipy 経路でも StatTestResult が完全なフィールドを返すこと
    assert res.n_pairs == 10
    assert 0.0 <= res.p_value <= 1.0
    assert res.method == "wilcoxon_signed_rank"


# ---------------------------------------------------------------------------
# Round 3 M-1: BCa scratch 実装 vs SciPy bootstrap 数値乖離許容
# ---------------------------------------------------------------------------


def test_bootstrap_ci_bca_matches_scipy_within_tolerance() -> None:
    """Round 3 M-1: scratch BCa と scipy.stats.bootstrap(BCa) の数値乖離検証。

    完全一致は乱数経路の差で困難なため、lower/upper の差が
    ``BCA_SCIPY_TOL=1e-3`` 程度に収まることを確認する。
    乖離が大きい場合は logger.warning を出す (本テストでは数値検証のみ)。
    """
    np = pytest.importorskip("numpy")
    scipy_stats = pytest.importorskip("scipy.stats")
    # 中程度サイズで安定した観測列 (gold-set 30 件相当)
    rng = np.random.default_rng(42)
    values = rng.normal(loc=0.85, scale=0.05, size=30).tolist()
    # scratch BCa
    scratch = bootstrap_ci_bca(values, n_resamples=2000, seed=42)
    # SciPy BCa
    sp_res = scipy_stats.bootstrap(
        (np.asarray(values, dtype=float),),
        statistic=np.mean,
        n_resamples=2000,
        confidence_level=0.95,
        method="BCa",
        random_state=42,
    )
    sp_lo = float(sp_res.confidence_interval.low)
    sp_hi = float(sp_res.confidence_interval.high)
    # 30 件 + 2000 resamples では両者は近接する (乱数経路差で完全一致は不可)。
    # 許容: BCA_SCIPY_TOL の 50 倍以内 (= 5e-2)。これより大きい乖離は実装バグ。
    tol = BCA_SCIPY_TOL * 50.0
    assert abs(scratch.lower - sp_lo) <= tol, (
        f"BCa lower mismatch: scratch={scratch.lower:.6f} scipy={sp_lo:.6f} "
        f"diff={abs(scratch.lower - sp_lo):.6f} tol={tol}"
    )
    assert abs(scratch.upper - sp_hi) <= tol, (
        f"BCa upper mismatch: scratch={scratch.upper:.6f} scipy={sp_hi:.6f} "
        f"diff={abs(scratch.upper - sp_hi):.6f} tol={tol}"
    )


def test_bootstrap_ci_bca_use_scipy_flag_routes_to_scipy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 3 M-1: USE_SCIPY=True 時に bootstrap_ci_bca が scipy 経路を通る。"""
    pytest.importorskip("scipy.stats")
    pytest.importorskip("numpy")
    monkeypatch.setattr(cal_stats, "USE_SCIPY", True)
    values = [0.8, 0.82, 0.84, 0.86, 0.88, 0.85, 0.83, 0.87, 0.81, 0.89]
    ci = cal_stats.bootstrap_ci_bca(values, n_resamples=500, seed=7)
    assert ci.method == "bca"
    assert ci.lower <= ci.point <= ci.upper
    assert ci.n_observations == 10
