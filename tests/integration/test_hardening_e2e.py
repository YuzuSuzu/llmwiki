"""T16 Phase 9c ハードニング e2e 統合テスト。

シナリオ:
    1. Alembic upgrade で DB 作成
    2. UserAdminService でユーザ追加 → AuthenticationService で認証成功
    3. AuditService.record_event で hash chain 書込
    4. AuditService.verify_integrity で改ざんなし確認 (pass)
    5. AuditService.sync_anchor で LocalFileAnchor に書込確認
    6. SID 再利用検知シミュレーション (FakeSidReuseDetector) → L1/L2 invalidate
       が 30 秒以内に完了
    7. WFP preflight (mock) を呼んで graceful 動作確認
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.acl_service import build_acl_services
from feature_locator.application.admin.auth_services import auth_services_from_db_path
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.application.audit_service import build_audit_services
from feature_locator.application.hardening_service import (
    SidReuseDetectionJob,
    WfpPreflightCheck,
)
from feature_locator.db.connection import create_app_engine, create_audit_engine
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.domain.services.totp_service import TotpService
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider
from feature_locator.infrastructure.audit.anchor_sync import LocalFileAnchor

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _light_admin(db_path: Path) -> UserAdminService:
    return UserAdminService.from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
        totp_service=TotpService(),
        sid_resolver=None,
    )


class _FakeSidReuse:
    def __init__(self, reused: set[str]) -> None:
        self._reused = reused

    def is_reused(self, sid: str) -> bool:
        return sid in self._reused


def test_hardening_e2e_pipeline(tmp_path: Path, project_root: Path) -> None:
    """auth → audit hash chain → anchor → SID purge → WFP の通し動作。"""
    db_path = tmp_path / "harden_e2e.db"
    _apply_migrations(db_path, project_root)

    # 1. ユーザ追加 + 認証
    admin = _light_admin(db_path)
    result = admin.add_user(
        "alice",
        password="StrongPw!23",
        display_name="Alice",
        sid="S-1-5-21-ALICE",
        is_admin=False,
    )
    assert result.user_id > 0

    auth = auth_services_from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
    )
    auth_result = auth.authentication.authenticate("alice", "StrongPw!23")
    assert auth_result.ok is True

    # 2. 監査ログ記録 (3 件) + verify
    audit_engine = create_audit_engine(str(db_path))
    audit_services = build_audit_services(
        audit_engine, anchor=LocalFileAnchor(anchor_dir=tmp_path / "anchors")
    )
    for action in ["login", "search", "logout"]:
        audit_id = audit_services.audit_service.record_event(
            action=action,
            user_id=result.user_id,
            resource_type="file" if action == "search" else None,
            resource_id=1 if action == "search" else None,
            allowed=True,
            query="顧客管理機能" if action == "search" else None,
        )
        assert audit_id > 0

    verify_result = audit_services.audit_service.verify_integrity()
    assert verify_result.ok is True, verify_result.error_message
    assert verify_result.checked_rows == 3

    # 3. anchor sync
    sync_report = audit_services.audit_service.sync_anchor()
    assert sync_report.sent is True
    anchor_files = list((tmp_path / "anchors").iterdir())
    assert len(anchor_files) == 1

    # 4. SID 再利用検知 → L1/L2 purge SLA ≤ 30s
    app_engine = create_app_engine(str(db_path))
    acl_services = build_acl_services(app_engine, provider=FakeAclProvider())
    job = SidReuseDetectionJob(
        detector=_FakeSidReuse({"S-1-5-21-ALICE"}),
        orchestrator=acl_services.orchestrator,
        sync_service=acl_services.sync_service,
    )
    start = time.monotonic()
    sid_report = job.run(["S-1-5-21-ALICE", "S-1-5-21-OTHER"])
    elapsed = time.monotonic() - start
    assert sid_report.reused_sids == ["S-1-5-21-ALICE"]
    assert sid_report.purged_sids == ["S-1-5-21-ALICE"]
    assert sid_report.sla_met is True
    assert elapsed < 30.0

    # 5. WFP preflight (graceful)
    wfp_report = WfpPreflightCheck(rule_name="NonExistent-T16").run()
    assert wfp_report.ok is True  # PoC は警告のみ
