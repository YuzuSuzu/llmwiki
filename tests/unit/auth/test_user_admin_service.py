"""UserAdminService の単体テスト (T07 Phase 9a)。

Alembic マイグレーション + 一時 SQLite DB で動かす。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.admin.user_admin_service import (
    UserAdminService,
)
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.domain.services.totp_service import TotpService


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を一時 DB に適用する。"""
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    alembic_cfg.set_main_option(
        "sqlalchemy.url", f"sqlite:///{db_path.as_posix()}"
    )
    command.upgrade(alembic_cfg, "head")


class FakeSidResolver:
    """テスト用 SidResolver (固定マッピング)。"""

    def __init__(self, mapping: dict[str, str]) -> None:
        """Args: mapping: username → SID。"""
        self._mapping = mapping

    def resolve_username_to_sid(self, username: str) -> str | None:
        """マップを参照。"""
        return self._mapping.get(username)


@pytest.fixture
def admin_service(tmp_path: Path, project_root: Path) -> UserAdminService:
    """テスト用 UserAdminService。"""
    db_path = tmp_path / "admin.db"
    _apply_migrations(db_path, project_root)
    return UserAdminService.from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
        totp_service=TotpService(),
        sid_resolver=FakeSidResolver({"alice": "S-1-5-21-FAKE-100"}),
    )


def test_add_user_basic(admin_service: UserAdminService) -> None:
    """非 admin ユーザ追加が成功し TOTP は発行されない。"""
    result = admin_service.add_user(
        "alice",
        password="pw",
        display_name="Alice",
        sid="S-1-5-21-1",
        is_admin=False,
    )
    assert result.user_id > 0
    assert result.user.username == "alice"
    assert result.user.is_admin is False
    assert result.totp_provisioning_uri is None
    assert result.totp_secret is None


def test_add_user_admin_gets_totp(admin_service: UserAdminService) -> None:
    """admin ユーザ追加で TOTP secret + provisioning URI が返る。"""
    result = admin_service.add_user(
        "root",
        password="pw",
        sid="S-1-5-21-9999",
        is_admin=True,
    )
    assert result.totp_secret is not None
    assert result.totp_provisioning_uri is not None
    assert result.totp_provisioning_uri.startswith("otpauth://totp/")


def test_add_user_uses_sid_resolver(admin_service: UserAdminService) -> None:
    """--lookup-sid 相当: SidResolver で SID 解決される。"""
    result = admin_service.add_user(
        "alice",
        password="pw",
        is_admin=False,
        lookup_sid=True,
    )
    assert result.user.sid == "S-1-5-21-FAKE-100"


def test_add_user_duplicate_raises(admin_service: UserAdminService) -> None:
    """同名ユーザの再追加は ValueError。"""
    admin_service.add_user("bob", password="pw", sid="S-1-5-21-2", is_admin=False)
    with pytest.raises(ValueError):
        admin_service.add_user("bob", password="pw", sid="S-1-5-21-3", is_admin=False)


def test_list_users_excludes_disabled_by_default(
    admin_service: UserAdminService,
) -> None:
    """list_users は disabled を既定で除外する。"""
    admin_service.add_user("u1", password="pw", sid="S-1-5-21-1", is_admin=False)
    admin_service.add_user("u2", password="pw", sid="S-1-5-21-2", is_admin=False)
    assert admin_service.disable_user("u2") is True

    visible = admin_service.list_users()
    assert {u.username for u in visible} == {"u1"}

    all_users = admin_service.list_users(include_disabled=True)
    assert {u.username for u in all_users} == {"u1", "u2"}


def test_disable_user_unknown_returns_false(admin_service: UserAdminService) -> None:
    """存在しないユーザの disable は False。"""
    assert admin_service.disable_user("ghost") is False


def test_reset_totp_rotates_secret(admin_service: UserAdminService) -> None:
    """reset_totp で新しい secret + URI が返る。"""
    add = admin_service.add_user(
        "kim", password="pw", sid="S-1-5-21-5", is_admin=True
    )
    initial_secret = add.totp_secret
    reset = admin_service.reset_totp("kim")
    assert reset.totp_secret != initial_secret
    assert reset.provisioning_uri.startswith("otpauth://totp/")


def test_reset_totp_unknown_raises(admin_service: UserAdminService) -> None:
    """未知ユーザの reset_totp は LookupError。"""
    with pytest.raises(LookupError):
        admin_service.reset_totp("ghost")


# ---- T24-B: find_admin_by_sid (CLI OBO 認可検証用) ----


def test_find_admin_by_sid_returns_admin(
    admin_service: UserAdminService,
) -> None:
    """admin として登録された SID は admin user を返す。"""
    admin_service.add_user(
        "root", password="pw", sid="S-1-5-21-ADMIN-1", is_admin=True
    )
    found = admin_service.find_admin_by_sid("S-1-5-21-ADMIN-1")
    assert found is not None
    assert found.username == "root"
    assert found.is_admin is True


def test_find_admin_by_sid_rejects_non_admin(
    admin_service: UserAdminService,
) -> None:
    """非 admin の SID は None。"""
    admin_service.add_user(
        "guest", password="pw", sid="S-1-5-21-GUEST-1", is_admin=False
    )
    assert admin_service.find_admin_by_sid("S-1-5-21-GUEST-1") is None


def test_find_admin_by_sid_unknown_returns_none(
    admin_service: UserAdminService,
) -> None:
    """未登録 SID は None。"""
    assert admin_service.find_admin_by_sid("S-1-5-21-UNKNOWN") is None


def test_find_admin_by_sid_empty_returns_none(
    admin_service: UserAdminService,
) -> None:
    """空文字 SID は None (防御的)。"""
    assert admin_service.find_admin_by_sid("") is None


def test_find_admin_by_sid_excludes_disabled(
    admin_service: UserAdminService,
) -> None:
    """disabled な admin SID は None (active のみ照合)。"""
    admin_service.add_user(
        "former_admin",
        password="pw",
        sid="S-1-5-21-FORMER-1",
        is_admin=True,
    )
    assert admin_service.disable_user("former_admin") is True
    assert admin_service.find_admin_by_sid("S-1-5-21-FORMER-1") is None


def test_get_user_by_username_returns_user(
    admin_service: UserAdminService,
) -> None:
    """``get_user_by_username``: 既存 username を引ける (T24-B)。"""
    admin_service.add_user(
        "dave", password="pw", sid="S-1-5-21-DAVE-1", is_admin=False
    )
    user = admin_service.get_user_by_username("dave")
    assert user is not None
    assert user.username == "dave"
    assert user.sid == "S-1-5-21-DAVE-1"


def test_get_user_by_username_unknown_returns_none(
    admin_service: UserAdminService,
) -> None:
    """``get_user_by_username``: 未知 username は None。"""
    assert admin_service.get_user_by_username("nobody") is None


def test_get_user_by_username_empty_returns_none(
    admin_service: UserAdminService,
) -> None:
    """``get_user_by_username``: 空文字は None (防御的)。"""
    assert admin_service.get_user_by_username("") is None
