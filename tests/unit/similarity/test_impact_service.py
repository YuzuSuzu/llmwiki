"""ImpactAnalysisService の unit tests (T10 Phase 4)。

NFR-S-10: requesting_sid 指定時に ACL filter (visible_file_ids) が適用される。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.application.impact_service import (
    ImpactAnalysisService,
    impact_report_to_json,
)
from feature_locator.application.similarity_service import SimilarityService
from feature_locator.domain.models.feature import FileCategory


class _FakeAclQueryService:
    """``AclQueryService`` 互換の最小 fake (テスト用)。

    ``get_visible_file_ids`` を async で返す。指定 SID 未登録なら空集合。
    """

    def __init__(self, mapping: dict[str, set[int]]) -> None:
        self._mapping = mapping

    async def get_visible_file_ids(self, sid: str) -> set[int]:
        return set(self._mapping.get(sid, set()))


class TestImpactAnalyze:
    """``analyze`` の基本挙動。"""

    @pytest.fixture()
    def computed(
        self, populated_db, sim_config, project_root: Path
    ) -> tuple[Path, dict[str, int]]:
        """SimilarityService.run_once 済の DB を返す。"""
        db_path, _engine, ids = populated_db
        SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        ).run_once()
        return db_path, ids

    def test_analyze_returns_categorized_files(
        self, computed
    ) -> None:
        """発注機能の影響範囲が 5 カテゴリ別に取得できる。"""
        db_path, ids = computed
        service = ImpactAnalysisService(db_path=str(db_path))
        report = service.analyze(ids["feat_a"])

        assert report.feature_id == ids["feat_a"]
        assert report.feature_name == "発注機能"

        # categorized は 5 カテゴリ key を全て持つ (空 tuple でも OK)
        assert set(report.categorized.keys()) == set(FileCategory)
        req_paths = [r.path for r in report.categorized[FileCategory.REQUIREMENTS]]
        impl_paths = [r.path for r in report.categorized[FileCategory.IMPLEMENTATION]]
        # requirements に v1/v2/最新 (old は archive 配列に移動)
        assert "/proj/docs/spec_v1.md" in req_paths
        assert "/proj/docs/spec_v2.md" in req_paths
        assert "/proj/docs/spec_最新.md" in req_paths
        # implementation に service.md
        assert "/proj/src/service.md" in impl_paths

    def test_analyze_archived_separated(self, computed) -> None:
        """archive フォルダのファイルは archived に分離される。"""
        db_path, ids = computed
        service = ImpactAnalysisService(db_path=str(db_path))
        report = service.analyze(ids["feat_a"])

        archived_paths = [r.path for r in report.archived]
        assert "/proj/old/spec_old.md" in archived_paths
        # 通常カテゴリには出てこない
        for refs in report.categorized.values():
            for r in refs:
                assert r.path != "/proj/old/spec_old.md"

    def test_analyze_includes_cooccurring_features(self, computed) -> None:
        """共起 features が co_occurring に含まれる。"""
        db_path, ids = computed
        service = ImpactAnalysisService(db_path=str(db_path))
        report = service.analyze(ids["feat_a"])

        assert len(report.co_occurring) >= 1
        pair = report.co_occurring[0]
        assert pair.score >= 0.0
        assert pair.same_file_count >= 1

    def test_analyze_by_name(self, computed) -> None:
        """canonical_name でも analyze できる。"""
        db_path, ids = computed
        service = ImpactAnalysisService(db_path=str(db_path))
        report = service.analyze("発注機能")
        assert report.feature_id == ids["feat_a"]

    def test_analyze_unknown_raises(self, computed) -> None:
        """未知の feature は LookupError。"""
        db_path, _ids = computed
        service = ImpactAnalysisService(db_path=str(db_path))
        with pytest.raises(LookupError):
            service.analyze("存在しない機能")


class TestImpactAclFilter:
    """NFR-S-10 ACL フィルタ。"""

    @pytest.fixture()
    def computed(
        self, populated_db, sim_config, project_root: Path
    ) -> tuple[Path, dict[str, int]]:
        db_path, _engine, ids = populated_db
        SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        ).run_once()
        return db_path, ids

    def test_visible_subset_filters_files(self, computed) -> None:
        """visible_file_ids を絞ると categorized 件数が減る。"""
        db_path, ids = computed
        # spec_v1 と service.md だけ可視
        acl = _FakeAclQueryService(
            {"S-1-5-21-test": {ids["f_v1"], ids["f_service"]}}
        )
        service = ImpactAnalysisService(
            db_path=str(db_path), acl_query_service=acl
        )
        report = service.analyze(
            ids["feat_a"], requesting_sid="S-1-5-21-test"
        )
        all_visible_paths = {
            r.path
            for refs in report.categorized.values()
            for r in refs
        } | {r.path for r in report.archived}
        assert all_visible_paths == {
            "/proj/docs/spec_v1.md",
            "/proj/src/service.md",
        }
        assert report.meta.get("acl_filtered") is True

    def test_no_visible_file_returns_empty(self, computed) -> None:
        """未知 SID → 空集合扱い (Fail Closed)。"""
        db_path, ids = computed
        acl = _FakeAclQueryService({})
        service = ImpactAnalysisService(
            db_path=str(db_path), acl_query_service=acl
        )
        report = service.analyze(
            ids["feat_a"], requesting_sid="S-1-5-21-unknown"
        )
        files_total = sum(len(v) for v in report.categorized.values()) + len(
            report.archived
        )
        assert files_total == 0


class TestImpactJsonSerialization:
    """``impact_report_to_json`` で CLI 用 dict が壊れない。"""

    def test_json_dict_shape(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        db_path, _engine, ids = populated_db
        SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        ).run_once()
        service = ImpactAnalysisService(db_path=str(db_path))
        report = service.analyze(ids["feat_a"])
        payload = impact_report_to_json(report)
        assert payload["feature_id"] == ids["feat_a"]
        assert payload["feature_name"] == "発注機能"
        assert "co_occurring" in payload
        assert "categorized" in payload
        # categorized の全 5 カテゴリが揃う
        assert set(payload["categorized"].keys()) >= {
            "requirements",
            "design",
            "implementation",
            "test",
            "other",
        }


class TestProjectLabels:
    """``feature-projects`` 用集計。"""

    def test_get_project_labels(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        """folder.label から ProjectA が取れる。"""
        db_path, _engine, ids = populated_db
        SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        ).run_once()
        service = ImpactAnalysisService(db_path=str(db_path))
        result = service.get_project_labels(ids["feat_a"])
        assert result["feature_id"] == ids["feat_a"]
        projects = result["projects"]
        assert isinstance(projects, list)
        labels = {p["label"] for p in projects}
        assert "ProjectA" in labels
