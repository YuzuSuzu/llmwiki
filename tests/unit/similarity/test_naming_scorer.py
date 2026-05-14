"""NamingScorer の unit tests (T10 Phase 4)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.infrastructure.similarity.naming_score import (
    DEFAULT_NAMING_RANK,
    NO_MATCH_SCORE,
    NamingScorer,
)


class TestNamingScorerDefaults:
    """既定ランクの挙動。"""

    @pytest.fixture()
    def scorer(self) -> NamingScorer:
        return NamingScorer()

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("仕様書_最新.docx", 1.0),
            ("仕様書_latest.md", 1.0),
            ("仕様書_v3.md", 0.8),
            ("仕様書_v2.md", 0.6),
            ("仕様書_v1.md", 0.4),
            ("仕様書_old.md", 0.2),
        ],
    )
    def test_known_suffixes(
        self, scorer: NamingScorer, name: str, expected: float
    ) -> None:
        """既定の接尾辞それぞれが期待値を返す。"""
        assert scorer.score_name(name) == pytest.approx(expected)

    def test_no_match_returns_zero(self, scorer: NamingScorer) -> None:
        """マッチなしは NO_MATCH_SCORE。"""
        assert scorer.score_name("readme.md") == NO_MATCH_SCORE

    def test_empty_name(self, scorer: NamingScorer) -> None:
        """空文字は NO_MATCH_SCORE。"""
        assert scorer.score_name("") == NO_MATCH_SCORE

    def test_case_insensitive(self, scorer: NamingScorer) -> None:
        """``_LATEST`` のように大文字でもマッチ。"""
        assert scorer.score_name("DOC_LATEST.md") == 1.0

    def test_auto_version_inference_v4(self, scorer: NamingScorer) -> None:
        """``_v4`` は 0.2 + 0.2*4 = 1.0 ではなく 0.9 上限。"""
        assert scorer.score_name("foo_v4.md") == pytest.approx(0.9)

    def test_default_rank_keys_present(self) -> None:
        """既定マップの主要キーが揃っている。"""
        keys = set(DEFAULT_NAMING_RANK.keys())
        assert "_最新" in keys
        assert "_latest" in keys


class TestNamingScorerFromYaml:
    """``from_dict_path`` の YAML 読込挙動。"""

    def test_missing_file_uses_defaults(self, tmp_path: Path) -> None:
        """ファイル不在 → 既定。"""
        scorer = NamingScorer.from_dict_path(tmp_path / "missing.yaml")
        assert scorer.score_name("foo_最新.md") == 1.0

    def test_custom_rank_overrides(self, tmp_path: Path) -> None:
        """YAML の ``naming_rank`` で上書きできる。"""
        yaml_path = tmp_path / "dict.yaml"
        yaml_path.write_text(
            "naming_rank:\n  _最新: 0.5\n  _custom: 0.9\n",
            encoding="utf-8",
        )
        scorer = NamingScorer.from_dict_path(yaml_path)
        assert scorer.score_name("a_最新.md") == 0.5
        assert scorer.score_name("a_custom.md") == 0.9

    def test_yaml_without_naming_rank_uses_defaults(self, tmp_path: Path) -> None:
        """``naming_rank`` キー不在は既定。"""
        yaml_path = tmp_path / "dict.yaml"
        yaml_path.write_text("other_key: 1\n", encoding="utf-8")
        scorer = NamingScorer.from_dict_path(yaml_path)
        assert scorer.score_name("a_最新.md") == 1.0
