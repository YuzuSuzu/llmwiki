"""``infrastructure.credential.totp_storage`` factory 単体テスト (T24-O P2 #3)。

旧 ``application/admin/auth_services._default_totp_secret_storage`` と
``application/admin/user_admin_service._default_totp_secret_storage`` を
``infrastructure.credential.totp_storage.default_totp_secret_storage`` に
集約 (DRY 違反解消) した際の回帰テスト。

検証観点:
    1. ``default_totp_secret_storage()`` が wrap → unwrap で roundtrip する
    2. scope 引数 (``machine`` / ``user``) を受け取り、戻り値の
       ``TotpSecretStorage`` の内部 scope と一致する
    3. 既存 caller (auth_services / user_admin_service の私的シム関数) が
       同じ factory に委譲しており、roundtrip が破壊されていない
"""

from __future__ import annotations

from feature_locator.application.admin.auth_services import (
    _default_totp_secret_storage as _auth_services_factory,
)
from feature_locator.application.admin.user_admin_service import (
    _default_totp_secret_storage as _user_admin_factory,
)
from feature_locator.infrastructure.credential.totp_storage import (
    default_totp_secret_storage,
)


def test_factory_roundtrips_on_non_windows() -> None:
    """pywin32 不在環境 (Linux CI) でも factory が roundtrip 可能な storage を返す。"""
    storage = default_totp_secret_storage()
    plain = "JBSWY3DPEHPK3PXP"
    wrapped = storage.store(plain)
    assert wrapped != plain
    unwrapped = storage.retrieve(wrapped)
    assert unwrapped == plain


def test_factory_accepts_user_scope() -> None:
    """scope='user' を受け取った場合、内部 scope が反映される。"""
    storage = default_totp_secret_storage(scope="user")
    # private 属性だが、scope 引数の伝搬を検証する目的で参照
    assert storage._scope == "user"


def test_factory_default_scope_is_machine() -> None:
    """既定 scope は 'machine' (NFR-S-23、マルチユーザ共有運用前提)。"""
    storage = default_totp_secret_storage()
    assert storage._scope == "machine"


def test_auth_services_legacy_shim_delegates_to_factory() -> None:
    """``auth_services._default_totp_secret_storage`` は scope='machine' 固定。"""
    storage = _auth_services_factory()
    assert storage._scope == "machine"
    # roundtrip
    wrapped = storage.store("ABCDEFGHIJK")
    assert storage.retrieve(wrapped) == "ABCDEFGHIJK"


def test_user_admin_legacy_shim_accepts_scope() -> None:
    """``user_admin_service._default_totp_secret_storage`` は scope 引数を受ける。"""
    storage_user = _user_admin_factory(scope="user")
    assert storage_user._scope == "user"

    storage_machine = _user_admin_factory()
    assert storage_machine._scope == "machine"
