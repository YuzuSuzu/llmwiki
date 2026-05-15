"""TOTP secret の DPAPI wrap/unwrap roundtrip 単体テスト (AUD-C-1)。

NFR-S-23 (DPAPI スコープ) / AUD-C-1 の本番昇格ブロッカー是正の根拠テスト。

検証内容:
    1. ``UserAdminService.add_user`` が DPAPI ラップ後の値を DB に格納する
       (``users.totp_secret`` 列に Base32 平文がそのまま入っていないこと)。
    2. ``SqlAlchemyUsersGateway.get_totp_secret`` が DPAPI unwrap して
       平文 Base32 に戻すこと。
    3. wrap 失敗 (異常な base64) で ``ValueError`` が伝播し、認証側で
       再 enrollment 要求のシグナルになること。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.admin.user_admin_service import (
    UserAdminService,
    _default_totp_secret_storage,
)
from feature_locator.auth.db_gateways import SqlAlchemyUsersGateway
from feature_locator.auth.totp_secret_storage import TotpSecretStorage
from feature_locator.db.connection import create_app_engine
from feature_locator.db.raw import users_repo
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.domain.services.totp_service import TotpService
from feature_locator.infrastructure.credential.dpapi_provider import (
    FakeCredentialProvider,
)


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


@pytest.fixture
def storage() -> TotpSecretStorage:
    """テスト用 ``TotpSecretStorage`` (Fake)。"""
    return TotpSecretStorage(FakeCredentialProvider(), scope="machine")


@pytest.fixture
def admin_service(
    tmp_path: Path, project_root: Path, storage: TotpSecretStorage
) -> UserAdminService:
    """テスト用 UserAdminService (DPAPI wrap 結線済)。"""
    db_path = tmp_path / "totp_dpapi.db"
    _apply_migrations(db_path, project_root)
    return UserAdminService.from_db_path(
        db_path,
        password_hasher=Argon2PasswordHasher(
            time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
        ),
        totp_service=TotpService(),
        sid_resolver=None,
        totp_secret_storage=storage,
    )


def test_add_user_stores_dpapi_wrapped_totp_secret(
    admin_service: UserAdminService, tmp_path: Path
) -> None:
    """admin 追加で DB に保存される値は Base32 平文ではなく DPAPI ラップ後 base64。"""
    result = admin_service.add_user(
        "root",
        password="pw",
        sid="S-1-5-21-9999",
        is_admin=True,
    )
    assert result.totp_secret is not None
    plain_b32 = result.totp_secret

    # DB を直接読んで生値を確認 (gateway 経由ではない、wrap 検証目的)
    engine = create_app_engine(str(tmp_path / "totp_dpapi.db"))
    stored = users_repo.get_totp_secret(engine, result.user_id)
    assert stored is not None
    # 重要: DB 内の値は wrap 後の base64 で、平文 Base32 と異なる
    assert stored != plain_b32
    # Base32 secret は典型的に長さ 32 文字。base64 化された wrap は更に長く、
    # base64 文字集合 (英数 + '+/=') を含む。
    assert len(stored) > len(plain_b32)


def test_users_gateway_unwraps_dpapi_to_plain_base32(
    admin_service: UserAdminService, tmp_path: Path, storage: TotpSecretStorage
) -> None:
    """SqlAlchemyUsersGateway.get_totp_secret は wrap を解いた平文を返す。"""
    result = admin_service.add_user(
        "root2",
        password="pw",
        sid="S-1-5-21-9998",
        is_admin=True,
    )
    engine = create_app_engine(str(tmp_path / "totp_dpapi.db"))
    gw = SqlAlchemyUsersGateway(engine, totp_storage=storage)
    plain = gw.get_totp_secret(result.user_id)
    assert plain == result.totp_secret


def test_reset_totp_round_trips_via_dpapi(
    admin_service: UserAdminService, tmp_path: Path, storage: TotpSecretStorage
) -> None:
    """reset_totp 後も wrap → unwrap roundtrip が成立する。"""
    initial = admin_service.add_user(
        "rotor",
        password="pw",
        sid="S-1-5-21-7777",
        is_admin=True,
    )
    reset = admin_service.reset_totp("rotor")
    assert reset.totp_secret != initial.totp_secret

    engine = create_app_engine(str(tmp_path / "totp_dpapi.db"))
    gw = SqlAlchemyUsersGateway(engine, totp_storage=storage)
    plain = gw.get_totp_secret(reset.user_id)
    assert plain == reset.totp_secret


def test_unwrap_failure_raises_for_corrupt_value(
    admin_service: UserAdminService, tmp_path: Path, storage: TotpSecretStorage
) -> None:
    """壊れた base64 を直接挿入すると unwrap で ValueError が出る。"""
    result = admin_service.add_user(
        "broken",
        password="pw",
        sid="S-1-5-21-5555",
        is_admin=True,
    )
    engine = create_app_engine(str(tmp_path / "totp_dpapi.db"))
    # DB に不正値を直接書き込む (machine SID 変更 / DPAPI key 破損のシミュレーション)
    users_repo.update_totp_secret(engine, result.user_id, "!!!not_base64!!!")
    gw = SqlAlchemyUsersGateway(engine, totp_storage=storage)
    with pytest.raises((ValueError, RuntimeError)):
        gw.get_totp_secret(result.user_id)


def test_default_totp_secret_storage_falls_back_to_fake_on_non_windows() -> None:
    """pywin32 不在環境では FakeCredentialProvider にフォールバックする。

    Linux CI / macOS / pywin32 未インストール Windows でも本ファクトリが
    例外なく ``TotpSecretStorage`` を返す挙動を保証する。
    """
    storage = _default_totp_secret_storage()
    # wrap → unwrap が成立すれば storage そのものは有効
    wrapped = storage.store("JBSWY3DPEHPK3PXP")
    unwrapped = storage.retrieve(wrapped)
    assert unwrapped == "JBSWY3DPEHPK3PXP"
