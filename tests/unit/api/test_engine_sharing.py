"""T24-M Engine 共有化の回帰テスト。

``_build_container`` が 1 DB に対して 1 app_engine + 1 audit_engine だけを
生成し、全 service に共有することを検証する。各 service が自前で
``create_app_engine`` を呼んでいないことも確認する。

参照: doc/output/56_t24m_engine_sharing.md
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest


def _tmp_db() -> str:
    """テスト用の空 sqlite ファイルパスを返す。"""
    tmpdir = Path(tempfile.mkdtemp(prefix="t24m_test_"))
    return str(tmpdir / "index.db")


class TestAppContainerEngineSharing:
    """T24-M: AppContainer の engine 共有契約。"""

    def test_build_container_exposes_shared_app_engine(self) -> None:
        """``_build_container`` は ``app_engine`` を保持する (None ではない)。"""
        from feature_locator.api.app import _build_container

        container = _build_container(_tmp_db())
        assert container.app_engine is not None, "shared app_engine must be exposed"
        assert container.audit_engine is not None, "shared audit_engine must be exposed"

    def test_acl_audit_user_admin_services_share_app_engine(self) -> None:
        """``AclServices`` / ``UserAdminService`` が同じ ``app_engine`` を共有する。"""
        from feature_locator.api.app import _build_container

        container = _build_container(_tmp_db())
        shared = container.app_engine
        assert container.acl_services.engine is shared
        assert container.auth_services.engine is shared
        # UserAdminService は engine を private 属性で保持
        assert container.user_admin_service._engine is shared

    def test_audit_services_uses_separate_audit_engine(self) -> None:
        """``AuditServices`` は writer 単一化のため ``audit_engine`` を使う (busy_timeout=30s)。"""
        from feature_locator.api.app import _build_container

        container = _build_container(_tmp_db())
        assert container.audit_services.engine is container.audit_engine
        assert container.audit_services.engine is not container.app_engine

    def test_search_service_holds_shared_engine(self) -> None:
        """``SearchService`` は AppContainer 経由で共有 engine を保持する。"""
        from feature_locator.api.app import _build_container

        container = _build_container(_tmp_db())
        # SearchService は _engine private 属性で engine を保持
        assert container.search_service._engine is container.app_engine

    def test_impact_service_holds_shared_engine(self) -> None:
        """``ImpactAnalysisService`` も同様に共有 engine を保持する。"""
        from feature_locator.api.app import _build_container

        container = _build_container(_tmp_db())
        assert container.impact_service._engine is container.app_engine


class TestServiceFactoryBackwardCompat:
    """T24-M: 既存 ``*_from_db_path`` / ``*.from_config_path`` の後方互換。"""

    def test_search_service_from_db_path_still_works(self) -> None:
        """``search_service_from_db_path`` は engine 未指定で動作する (旧 API)。"""
        from feature_locator.application.search.search_service import (
            search_service_from_db_path,
        )

        svc = search_service_from_db_path(_tmp_db())
        # engine 未指定 → 内部 lazy 生成
        assert svc._engine is None
        # 検索エンドポイントは empty query で空リスト
        assert svc.search("", limit=10, offset=0, visible_file_ids=None) == []

    def test_impact_service_from_db_path_still_works(self) -> None:
        """``impact_service_from_db_path`` も engine 未指定で動作する。"""
        from feature_locator.application.impact_service import (
            impact_service_from_db_path,
        )

        svc = impact_service_from_db_path(_tmp_db())
        assert svc._engine is None

    def test_search_service_from_engine_attaches_shared(self) -> None:
        """``search_service_from_engine`` は engine を保持する (T24-M)。"""
        from feature_locator.application.search.search_service import (
            search_service_from_engine,
        )
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = search_service_from_engine(engine)
        assert svc._engine is engine

    def test_impact_service_from_engine_attaches_shared(self) -> None:
        """``impact_service_from_engine`` も engine を attach する。"""
        from feature_locator.application.impact_service import (
            impact_service_from_engine,
        )
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = impact_service_from_engine(engine)
        assert svc._engine is engine


class TestPhaseServicesFromEngine:
    """T24-M: 各 phase Service の ``from_engine`` ファクトリ。"""

    @pytest.fixture
    def fake_config(self, tmp_path: Path) -> object:
        """最小 Config を ``config/default.yaml`` から流用。"""
        from feature_locator.config import load_config

        return load_config(Path("config/default.yaml").resolve())

    def test_scanner_service_from_engine(self, fake_config: object) -> None:
        """``ScannerService.from_engine`` は engine を保持する。"""
        from feature_locator.application.scanner_service import ScannerService
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = ScannerService.from_engine(fake_config, engine)  # type: ignore[arg-type]
        assert svc._engine is engine

    def test_extractor_service_from_engine(self, fake_config: object) -> None:
        """``ExtractorService.from_engine`` は engine を保持する。"""
        from feature_locator.application.extractor_service import ExtractorService
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = ExtractorService.from_engine(fake_config, engine)  # type: ignore[arg-type]
        assert svc._engine is engine

    def test_similarity_service_from_engine(self, fake_config: object) -> None:
        """``SimilarityService.from_engine`` は engine を保持する。"""
        from feature_locator.application.similarity_service import SimilarityService
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = SimilarityService.from_engine(fake_config, engine)  # type: ignore[arg-type]
        assert svc._engine is engine

    def test_wiki_service_from_engine(self, fake_config: object) -> None:
        """``WikiService.from_engine`` は engine を保持する。"""
        from feature_locator.application.wiki_service import WikiService
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = WikiService.from_engine(fake_config, engine)  # type: ignore[arg-type]
        assert svc._engine is engine

    def test_converter_service_from_engine(self, fake_config: object) -> None:
        """``ConverterService.from_engine`` は engine を保持する。"""
        from feature_locator.application.converter_service import ConverterService
        from feature_locator.db.connection import create_app_engine

        engine = create_app_engine(_tmp_db())
        svc = ConverterService.from_engine(fake_config, engine)  # type: ignore[arg-type]
        assert svc._engine is engine
