"""DriftDetectionJob / SidReuseDetectionJob / WfpPreflightCheck の unit テスト。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.acl_service import build_acl_services
from feature_locator.application.hardening_service import (
    DRIFT_CHECK_INTERVAL_HOURS,
    SID_REUSE_PURGE_SLA_SEC,
    DriftDetectionJob,
    SidReuseDetectionJob,
    WfpPreflightCheck,
    WFP_EXPECTED_RULE_NAME,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


class TestConstants:
    def test_constants_defined(self) -> None:
        assert DRIFT_CHECK_INTERVAL_HOURS == 24
        assert SID_REUSE_PURGE_SLA_SEC == 30
        assert WFP_EXPECTED_RULE_NAME == "FeatureLocator-Egress-Block"


class TestDriftDetectionJob:
    def test_runs_on_empty_db(self, tmp_path: Path, project_root: Path) -> None:
        db_path = tmp_path / "drift.db"
        _apply_migrations(db_path, project_root)
        engine = create_app_engine(str(db_path))
        provider = FakeAclProvider()
        acl_services = build_acl_services(engine, provider=provider)
        job = DriftDetectionJob(acl_services=acl_services)
        report = job.run_daily(now=datetime(2026, 5, 14, 3, 0, 0))
        assert report.checked == 0
        assert report.drifted == 0
        assert report.ran_at == datetime(2026, 5, 14, 3, 0, 0)

    def test_uses_provided_now(self, tmp_path: Path, project_root: Path) -> None:
        db_path = tmp_path / "drift2.db"
        _apply_migrations(db_path, project_root)
        engine = create_app_engine(str(db_path))
        acl_services = build_acl_services(engine, provider=FakeAclProvider())
        job = DriftDetectionJob(acl_services=acl_services)
        fixed = datetime(2026, 1, 1, 0, 0, 0)
        report = job.run_daily(now=fixed)
        assert report.ran_at == fixed


class _FakeSidReuseDetector:
    """指定 SID のみ再利用と判定する Fake。"""

    def __init__(self, reused: set[str]) -> None:
        self._reused = reused

    def is_reused(self, sid: str) -> bool:
        return sid in self._reused


class TestSidReuseDetectionJob:
    def test_no_reuse_detected(self, tmp_path: Path, project_root: Path) -> None:
        db_path = tmp_path / "sid1.db"
        _apply_migrations(db_path, project_root)
        engine = create_app_engine(str(db_path))
        acl_services = build_acl_services(engine, provider=FakeAclProvider())
        job = SidReuseDetectionJob(
            detector=_FakeSidReuseDetector(set()),
            orchestrator=acl_services.orchestrator,
            sync_service=acl_services.sync_service,
        )
        report = job.run(["S-1-5-21-AAA", "S-1-5-21-BBB"])
        assert report.checked == 2
        assert report.reused_sids == []
        assert report.purged_sids == []
        assert report.sla_met is True

    def test_reuse_triggers_purge(
        self, tmp_path: Path, project_root: Path
    ) -> None:
        db_path = tmp_path / "sid2.db"
        _apply_migrations(db_path, project_root)
        engine = create_app_engine(str(db_path))
        acl_services = build_acl_services(engine, provider=FakeAclProvider())

        # L1 cache に何か入れて purge 検証可能にする
        # (orchestrator.invalidate_sid が呼ばれることを確認)
        orchestrator = MagicMock(wraps=acl_services.orchestrator)
        job = SidReuseDetectionJob(
            detector=_FakeSidReuseDetector({"S-1-5-21-BAD"}),
            orchestrator=orchestrator,
            sync_service=acl_services.sync_service,
        )
        report = job.run(["S-1-5-21-OK", "S-1-5-21-BAD"])
        assert report.checked == 2
        assert report.reused_sids == ["S-1-5-21-BAD"]
        assert report.purged_sids == ["S-1-5-21-BAD"]
        assert report.sla_met is True
        orchestrator.invalidate_sid.assert_called_once_with("S-1-5-21-BAD")

    def test_empty_sids_skipped(
        self, tmp_path: Path, project_root: Path
    ) -> None:
        db_path = tmp_path / "sid3.db"
        _apply_migrations(db_path, project_root)
        engine = create_app_engine(str(db_path))
        acl_services = build_acl_services(engine, provider=FakeAclProvider())
        job = SidReuseDetectionJob(
            detector=_FakeSidReuseDetector(set()),
            orchestrator=acl_services.orchestrator,
        )
        report = job.run(["", None, "S-1-5-21-X"])  # type: ignore[list-item]
        assert report.checked == 1


class TestWfpPreflightCheck:
    def test_handles_missing_netsh(self) -> None:
        check = WfpPreflightCheck(netsh_path="nonexistent_command_xyz")
        report = check.run()
        # netsh 不在は警告のみで ok=True
        assert report.ok is True
        assert report.rule_present is False
        assert report.error == "netsh_unavailable"

    def test_handles_missing_rule(self) -> None:
        # 実際の netsh があっても、ありえないルール名にすれば rule_present=False
        check = WfpPreflightCheck(
            rule_name="NonexistentRule-xyz-12345",
        )
        report = check.run()
        assert report.ok is True
        # ルール存在しない -> rule_present=False
        assert report.rule_present is False
