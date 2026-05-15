"""管理者ユースケース用 DB ヘルパ (T07 Phase 9a)。

``application.admin.user_admin_service`` から ``db.raw.users_repo`` への
glue 関数群。``application`` 層は ``db.raw`` を直接 import できないため、
本モジュール経由でデータ操作を行う。raw record → ドメインモデルの変換も
ここで実施する。
"""

from __future__ import annotations

import logging

from sqlalchemy.engine import Engine

from feature_locator.auth.db_gateways import _record_to_user
from feature_locator.db.raw import users_repo
from feature_locator.domain.models.auth import User

logger = logging.getLogger(__name__)


def insert_user(
    engine: Engine,
    *,
    username: str,
    display_name: str | None,
    sid: str | None,
    password_hash: str,
    totp_secret: str | None,
    is_admin: bool,
    role: str = "general",
) -> int:
    """``users_repo.insert_user`` の委譲 + キーワード引数化。

    Args:
        engine: SQLAlchemy ``Engine``。
        username: ログイン名。
        display_name: 表示名。
        sid: Windows SID (None 可)。
        password_hash: Argon2id hash 済の文字列。
        totp_secret: TOTP secret (admin のみ)。
        is_admin: 管理者フラグ。
        role: ロール文字列 (``'admin'`` / ``'audit_viewer'`` / ``'general'``)。
            ``is_admin=True`` の場合は内部で ``'admin'`` に正規化される。

    Returns:
        作成された user_id。
    """
    return users_repo.insert_user(
        engine,
        users_repo.UserInsert(
            username=username,
            display_name=display_name,
            sid=sid,
            password_hash=password_hash,
            totp_secret=totp_secret,
            is_admin=is_admin,
            role=role,
        ),
    )


def list_users(engine: Engine, *, include_disabled: bool = False) -> list[User]:
    """ユーザ一覧をドメインモデルで返す。"""
    records = users_repo.list_users(engine, include_disabled=include_disabled)
    return [_record_to_user(r) for r in records]


def disable_user(engine: Engine, user_id: int) -> bool:
    """ユーザを無効化する (``users_repo.disable_user`` 委譲)。"""
    return users_repo.disable_user(engine, user_id)


def update_totp_secret(engine: Engine, user_id: int, secret: str | None) -> None:
    """TOTP secret を更新する。"""
    users_repo.update_totp_secret(engine, user_id, secret)
