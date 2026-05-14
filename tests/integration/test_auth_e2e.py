"""認証 e2e 統合テスト (T07 Phase 9a)。

Alembic マイグレーション → UserAdminService でユーザ作成 →
AuthenticationService で認証 → セッション検証 → logout の通し動作を確認する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.admin.auth_services import (
    auth_services_from_db_path,
)
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.domain.services.auth_service import (
    Argon2PasswordHasher,
    AuthFailureReason,
)
from feature_locator.domain.services.totp_service import TotpService

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を一時 DB に適用する (cp932 回避のため空 Config 経由)。"""
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    alembic_cfg.set_main_option(
        "sqlalchemy.url", f"sqlite:///{db_path.as_posix()}"
    )
    command.upgrade(alembic_cfg, "head")


def _make_admin_service(db_path: Path) -> UserAdminService:
    """テスト軽量化のための低 cost hasher を持つ UserAdminService。"""
    return UserAdminService.from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
        totp_service=TotpService(),
        sid_resolver=None,
    )


def test_auth_end_to_end_login_verify_logout(
    tmp_path: Path, project_root: Path
) -> None:
    """ユーザ作成 → ログイン → セッション検証 → logout の通し動作。"""
    db_path = tmp_path / "auth_e2e.db"
    _apply_migrations(db_path, project_root)

    admin = _make_admin_service(db_path)
    add_result = admin.add_user(
        "alice",
        password="StrongPw!23",
        display_name="Alice",
        sid="S-1-5-21-ALICE",
        is_admin=False,
    )
    assert add_result.user_id > 0

    services = auth_services_from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
    )
    auth_result = services.authentication.authenticate("alice", "StrongPw!23")
    assert auth_result.ok, auth_result.reason
    assert auth_result.session is not None
    assert auth_result.plaintext_token is not None
    session_id = auth_result.session.session_id

    verified = services.authentication.verify_session(
        session_id, auth_result.plaintext_token
    )
    assert verified is not None
    assert verified.user.username == "alice"

    assert services.authentication.logout(session_id) is True
    assert (
        services.authentication.verify_session(session_id, auth_result.plaintext_token)
        is None
    )


def test_auth_end_to_end_admin_with_totp(
    tmp_path: Path, project_root: Path
) -> None:
    """admin ユーザ作成 → TOTP コードを生成してログイン成功。"""
    db_path = tmp_path / "auth_admin_e2e.db"
    _apply_migrations(db_path, project_root)

    admin = _make_admin_service(db_path)
    add_result = admin.add_user(
        "root",
        password="AdminPw!23",
        sid="S-1-5-21-ROOT",
        is_admin=True,
    )
    assert add_result.totp_secret is not None
    services = auth_services_from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
        totp_service=TotpService(),
    )
    code = services.totp_service.generate_code(
        add_result.totp_secret, now=services.clock.now()
    )
    auth_result = services.authentication.authenticate("root", "AdminPw!23", code)
    assert auth_result.ok, auth_result.reason

    # TOTP 未入力なら TOTP_REQUIRED
    no_totp = services.authentication.authenticate("root", "AdminPw!23")
    assert no_totp.ok is False
    assert no_totp.reason == AuthFailureReason.TOTP_REQUIRED
