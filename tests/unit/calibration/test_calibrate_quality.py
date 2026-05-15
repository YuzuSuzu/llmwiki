"""calibrate_quality.py の単体テスト (T21 Round 1 + Round 2 DR 対応)。

検証内容:
    - load_acceptance_targets が YAML 由来の閾値を返す (C-5 / N-3)
    - calibrate が search_callable=None の dry 経路で 0..1 範囲を保つ (C-1)
    - alias_recall_for_query が expected_alias_hits を集合計算する (M-1)
    - schema_version が Round 2 で "1.1" にbumpされる (Round 2 C-2)
    - Bootstrap CI が point in [lower, upper] かつ paired Wilcoxon が同居 (Round 2 C-5)
    - Round 2 C-5: perfect search が gold-set 非依存になり、unit テストへの
      gold-set リーク (Round 2 DR C-5 指摘) が解消されていること
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# scripts/ を import path に追加 (CLI と同じ経路、M-3 対応)
_SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import calibrate_quality as cq  # type: ignore[import-not-found]  # noqa: E402


@pytest.fixture
def goldset_path() -> Path:
    """既存 gold-set YAML パス。"""
    return Path(__file__).resolve().parents[3] / "tests/fixtures/classifier_goldset.yaml"


def test_load_acceptance_targets_reads_yaml_thresholds(
    goldset_path: Path,
) -> None:
    """C-5 / N-3: YAML acceptance_criteria が single source of truth として読み込まれる。"""
    targets = cq.load_acceptance_targets(goldset_path)
    # YAML 側 ndcg_at_20 = 0.75 (gold-set 初版)、classifier_macro_f1 = 0.7
    assert targets["ndcg_at_20"] == pytest.approx(0.75)
    assert targets["f1"] == pytest.approx(0.7)
    # alias_recall / map は YAML 不在のためフォールバック既定値
    assert targets["alias_recall"] == pytest.approx(0.9)
    assert targets["map"] == pytest.approx(0.85)


def test_load_goldset_returns_queries(goldset_path: Path) -> None:
    """gold-set ローダが 20 件の GoldQuery を返す。"""
    queries = cq.load_goldset(goldset_path)
    assert len(queries) == 20
    assert {q.category for q in queries} >= {
        "direct_search",
        "alias",
        "archived",
    }


def test_calibrate_with_no_search_returns_zeroed_metrics(
    goldset_path: Path,
) -> None:
    """C-1: search_callable=None なら全 ranking 空 → 指標 0 (リーク不在の sanity)。"""
    queries = cq.load_goldset(goldset_path)
    targets = cq.load_acceptance_targets(goldset_path)
    report = cq.calibrate(
        queries,
        goldset_path=goldset_path,
        targets=targets,
        search_callable=None,
        engine=None,
        profile="light",
        dry_run=True,
    )
    assert report.schema_version == "1.1"
    # ranking 空 → 全指標 0、ただし alias_recall は expected_alias_hits が無い場合 1.0 で
    # 平均されるため、alias カテゴリ (3 件) のみで計算され >= 0 が保証される
    assert 0.0 <= report.ndcg_at_20 <= 1.0
    assert 0.0 <= report.f1 <= 1.0
    assert 0.0 <= report.alias_recall <= 1.0
    assert 0.0 <= report.map_score <= 1.0
    # search_callable 不在 → poc_in_memory_dry がバックエンドとして記録される
    assert report.search_backend == "poc_in_memory_dry"


def test_calibrate_with_synthetic_ranker_does_not_exceed_one(
    goldset_path: Path,
) -> None:
    """Round 2 C-5: スコア上限の sanity check は gold-set 非依存にする。

    Round 1 までは ``_perfect_search`` が gold-set の expected_features を直接
    返していたが、これは C-1 で禁じた「正解の評価器漏洩」と同型のアンチパターン
    だった。本テストはランダムな canonical_name (gold-set 非依存) を返すスタブで
    実施し、それでも assertion `0 <= metric <= 1` を満たすことだけを確認する。
    """
    from types import SimpleNamespace

    queries = cq.load_goldset(goldset_path)
    targets = cq.load_acceptance_targets(goldset_path)

    # gold-set とは独立な合成 canonical_name 列 (どの query にも一致しない)。
    synthetic_names = tuple(f"SyntheticFeature{i:03d}" for i in range(20))

    def _synthetic_search(
        query: str,
        *,
        limit: int,
        offset: int,
        visible_file_ids: set[int] | None,
    ) -> list[SimpleNamespace]:
        # 同じ静的列を毎回返す: gold-set の正解情報を含まないため、
        # 指標は一般に低いが「assertion 上限 1.0」の検証目的としては十分。
        return [SimpleNamespace(canonical_name=name) for name in synthetic_names[:limit]]

    report = cq.calibrate(
        queries,
        goldset_path=goldset_path,
        targets=targets,
        search_callable=_synthetic_search,
        engine=None,
        profile="light",
        dry_run=True,
    )
    # 正解漏洩がない以上、指標は 0 付近のはずだが、上限 1.0 を保証する。
    assert 0.0 <= report.ndcg_at_20 <= 1.0
    assert 0.0 <= report.f1 <= 1.0
    assert 0.0 <= report.alias_recall <= 1.0
    assert 0.0 <= report.map_score <= 1.0


def test_alias_recall_for_query_uses_expected_alias_hits() -> None:
    """M-1: expected_alias_hits の各 alias を独立評価し recall を返す。"""
    q = cq.GoldQuery(
        id="t1",
        category="alias",
        query="Akari 機能",
        expected_features=("Akari kinou",),
        expected_alias_hits=("Akari 機能", "Akari-kinou"),
    )

    # 1) 検索で半分しか解決できない (alias_recall = 0.5)
    from types import SimpleNamespace

    def _half_search(
        query: str,
        *,
        limit: int,
        offset: int,
        visible_file_ids: set[int] | None,
    ) -> list[SimpleNamespace]:
        if query == "Akari 機能":
            return [SimpleNamespace(canonical_name="Akari kinou")]
        return []

    score = cq.alias_recall_for_query(q, engine=None, search_callable=_half_search)
    assert score == pytest.approx(0.5)

    # 2) どちらも解決できれば 1.0
    def _full_search(
        query: str,
        *,
        limit: int,
        offset: int,
        visible_file_ids: set[int] | None,
    ) -> list[SimpleNamespace]:
        return [SimpleNamespace(canonical_name="Akari kinou")]

    score = cq.alias_recall_for_query(q, engine=None, search_callable=_full_search)
    assert score == pytest.approx(1.0)


def test_bootstrap_ci_attached(goldset_path: Path) -> None:
    """C-5: Bootstrap CI が JSON 出力に含まれ point in [lower, upper] となる。

    Round 2 C-5 拡張: ``wilcoxon`` フィールド (paired_wilcoxon の結果) も
    各指標に同居していることを確認する。
    """
    queries = cq.load_goldset(goldset_path)
    targets = cq.load_acceptance_targets(goldset_path)
    report = cq.calibrate(
        queries,
        goldset_path=goldset_path,
        targets=targets,
        search_callable=None,
        engine=None,
        dry_run=True,
    )
    assert "ci" in report.to_dict()
    ci = report.ci
    for key in ("ndcg_at_20", "f1", "alias_recall", "map_score"):
        triple = ci[key]
        assert triple["lower"] - 1e-9 <= triple["point"] <= triple["upper"] + 1e-9
        # Round 2: indeterminate / wilcoxon フィールドが揃うこと。
        assert "indeterminate" in triple
        assert "wilcoxon" in triple
        assert triple["wilcoxon"]["method"] == "wilcoxon_signed_rank"
    assert ci["bootstrap_samples"] > 0
    # CI 幅閾値の参照値が payload に出ていること
    assert "ci_wide_threshold" in ci
    # サンプル不足警告
    assert any("small_sample" in w for w in report.warnings)


def test_load_acceptance_targets_rejects_conflicting_f1_keys(
    tmp_path: Path,
) -> None:
    """Round 2 M-7: ``classifier_macro_f1`` と ``f1`` の同時存在を拒否する。"""
    yml = tmp_path / "conflict.yaml"
    yml.write_text(
        "queries: []\nacceptance_criteria:\n  classifier_macro_f1: 0.7\n  f1: 0.8\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="classifier_macro_f1"):
        cq.load_acceptance_targets(yml)
