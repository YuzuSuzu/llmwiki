"""``users`` テーブルの低レベル CRUD (T07 Phase 9a)。

SQLAlchemy Core (``text + bindparam``) で生 SQL を実行する Pure SQL ベース。
api / application 層からの直接 import は ``.importlinter`` で禁止 (NFR-M-10)。
``application`` 層からは ``feature_locator.auth.db_gateways`` 経由で呼び出す。

設計方針:
    ``db.raw`` は ``domain`` を import しない (layered contract、scanner と同じ)。
    本モジュールでは ``UserRecord`` という raw DTO を返し、glue 層が
    ``domain.models.auth.User`` への変換を担当する。

参照:
- doc/output/01_requirements.md v1.0 FR-14 / FR-16
- doc/output/02_functional_design.md v0.4 §3 users テーブル
- ``db/migrations/versions/20260514_0001_initial_schema.py`` users DDL
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UserRecord:
    """``users`` テーブル 1 行の raw 表現 (domain 非依存)。

    ``role`` は migration 0003 で追加された列 (``general`` がデフォルト)。
    旧 DB (migration 0002 まで) との互換のため、選択時に列が未存在の場合は
    ``general`` / ``admin`` (``is_admin=1`` の場合) を補完する。
    """

    user_id: int
    username: str
    display_name: str | None
    sid: str | None
    is_admin: bool
    status: str  # 'active' | 'disabled'
    failed_attempts: int
    lockout_until: str | None  # ISO8601 文字列または None
    created_at: str
    updated_at: str
    role: str = "general"  # 'admin' | 'audit_viewer' | 'general'


@dataclass(frozen=True)
class UserInsert:
    """``insert_user`` の入力 DTO。

    Attributes:
        username: 一意のログイン名。
        display_name: 表示名 (None 可)。
        sid: Windows SID (None 可、未マップ)。
        password_hash: Argon2id ハッシュ済の文字列。
        totp_secret: TOTP secret (admin 必須、None 可)。
        is_admin: 管理者フラグ。
        role: ロール文字列 ('admin' | 'audit_viewer' | 'general')。
            ``is_admin=True`` の場合は強制的に ``admin`` 扱い。
    """

    username: str
    display_name: str | None
    sid: str | None
    password_hash: str
    totp_secret: str | None
    is_admin: bool
    role: str = "general"


_SELECT_COLUMNS = (
    "user_id, username, display_name, sid, is_admin, status, "
    "failed_attempts, lockout_until, created_at, updated_at, role"
)


def _row_to_record(row: tuple) -> UserRecord:  # type: ignore[type-arg]
    """SQL 行 → ``UserRecord`` 変換 (``role`` 列含む)。"""
    (
        user_id,
        username,
        display_name,
        sid,
        is_admin,
        status,
        failed_attempts,
        lockout_until,
        created_at,
        updated_at,
        role,
    ) = row
    return UserRecord(
        user_id=int(user_id),
        username=str(username),
        display_name=str(display_name) if display_name is not None else None,
        sid=str(sid) if sid is not None else None,
        is_admin=bool(int(is_admin)),
        status=str(status),
        failed_attempts=int(failed_attempts),
        lockout_until=str(lockout_until) if lockout_until else None,
        created_at=str(created_at),
        updated_at=str(updated_at),
        role=str(role) if role is not None else ("admin" if int(is_admin) else "general"),
    )


def insert_user(engine: Engine, user: UserInsert) -> int:
    """``users`` に 1 行 INSERT して ``user_id`` を返す。

    Args:
        engine: SQLAlchemy ``Engine``。
        user: ``UserInsert`` DTO (パスワードは hash 済必須)。

    Returns:
        生成された ``user_id``。

    Raises:
        ValueError: ``username`` が空、または既に存在する場合。
    """
    if not user.username:
        raise ValueError("username must not be empty")

    # is_admin=True の場合は role を 'admin' に正規化 (整合性保証)。
    role_value = "admin" if user.is_admin else (user.role or "general")
    if role_value not in {"admin", "audit_viewer", "general"}:
        raise ValueError(f"invalid role: {role_value}")

    insert_sql = text(
        """
        INSERT INTO users (
            username, display_name, sid, password_hash, totp_secret, is_admin, role
        ) VALUES (
            :username, :display_name, :sid, :password_hash, :totp_secret, :is_admin, :role
        )
        RETURNING user_id
        """
    )
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT 1 FROM users WHERE username = :u"),
            {"u": user.username},
        ).fetchone()
        if existing is not None:
            raise ValueError(f"username already exists: {user.username}")
        new_id = conn.execute(
            insert_sql,
            {
                "username": user.username,
                "display_name": user.display_name,
                "sid": user.sid,
                "password_hash": user.password_hash,
                "totp_secret": user.totp_secret,
                "is_admin": 1 if user.is_admin else 0,
                "role": role_value,
            },
        ).scalar_one()
    return int(new_id)


def get_user_by_username(engine: Engine, username: str) -> UserRecord | None:
    """``username`` で ``users`` を 1 件取得する。"""
    # NOTE: _SELECT_COLUMNS は定数、bind param は :u のみ (S608 false positive)
    sql = text(f"SELECT {_SELECT_COLUMNS} FROM users WHERE username = :u")  # noqa: S608
    with engine.connect() as conn:
        row = conn.execute(sql, {"u": username}).fetchone()
    return _row_to_record(tuple(row)) if row is not None else None


def get_user_by_id(engine: Engine, user_id: int) -> UserRecord | None:
    """``user_id`` で ``users`` を 1 件取得する。"""
    # NOTE: _SELECT_COLUMNS は定数、bind param は :i のみ (S608 false positive)
    sql = text(f"SELECT {_SELECT_COLUMNS} FROM users WHERE user_id = :i")  # noqa: S608
    with engine.connect() as conn:
        row = conn.execute(sql, {"i": int(user_id)}).fetchone()
    return _row_to_record(tuple(row)) if row is not None else None


def get_password_hash(engine: Engine, user_id: int) -> str | None:
    """``user_id`` のパスワードハッシュを取得する (認証用、最小権限)。"""
    sql = text("SELECT password_hash FROM users WHERE user_id = :i")
    with engine.connect() as conn:
        row = conn.execute(sql, {"i": int(user_id)}).fetchone()
    return None if row is None else str(row[0])


def get_totp_secret(engine: Engine, user_id: int) -> str | None:
    """``user_id`` の TOTP secret を取得する (None 可)。"""
    sql = text("SELECT totp_secret FROM users WHERE user_id = :i")
    with engine.connect() as conn:
        row = conn.execute(sql, {"i": int(user_id)}).fetchone()
    if row is None:
        return None
    value = row[0]
    return None if value is None else str(value)


def list_users(engine: Engine, *, include_disabled: bool = False) -> list[UserRecord]:
    """ユーザ一覧を取得する。

    Args:
        engine: SQLAlchemy ``Engine``。
        include_disabled: ``True`` で disabled も含める。

    Returns:
        ``username`` 昇順の ``UserRecord`` 列。
    """
    # NOTE: _SELECT_COLUMNS は定数 / status は bind (S608 false positive)
    base_select = f"SELECT {_SELECT_COLUMNS} FROM users"  # noqa: S608
    if include_disabled:
        sql = text(f"{base_select} ORDER BY username")
        params: dict[str, object] = {}
    else:
        sql = text(f"{base_select} WHERE status = :s ORDER BY username")
        params = {"s": "active"}
    with engine.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_record(tuple(r)) for r in rows]


def disable_user(engine: Engine, user_id: int) -> bool:
    """``status = 'disabled'`` に更新する。

    Returns:
        実際に 1 行更新できれば ``True``。
    """
    sql = text(
        "UPDATE users SET status = :s, updated_at = CURRENT_TIMESTAMP "
        "WHERE user_id = :i AND status != :s"
    )
    with engine.begin() as conn:
        result = conn.execute(sql, {"s": "disabled", "i": int(user_id)})
    return (result.rowcount or 0) > 0


def increment_failed_attempts(engine: Engine, user_id: int) -> int:
    """連続失敗回数を +1 する。

    Returns:
        更新後の ``failed_attempts``。
    """
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE users SET failed_attempts = failed_attempts + 1, "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = :i"
            ),
            {"i": int(user_id)},
        )
        row = conn.execute(
            text("SELECT failed_attempts FROM users WHERE user_id = :i"),
            {"i": int(user_id)},
        ).fetchone()
    return int(row[0]) if row is not None else 0


def reset_failed_attempts(engine: Engine, user_id: int) -> None:
    """連続失敗回数を 0 にし、lockout を解除する。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE users SET failed_attempts = 0, lockout_until = NULL, "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = :i"
            ),
            {"i": int(user_id)},
        )


def set_lockout(engine: Engine, user_id: int, until: datetime) -> None:
    """``lockout_until`` を更新する。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE users SET lockout_until = :u, updated_at = CURRENT_TIMESTAMP "
                "WHERE user_id = :i"
            ),
            {"u": until.isoformat(), "i": int(user_id)},
        )


def update_password_hash(engine: Engine, user_id: int, new_hash: str) -> None:
    """パスワード hash を更新する (再ハッシュ / リセット用)。"""
    if not new_hash:
        raise ValueError("new_hash must not be empty")
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE users SET password_hash = :h, updated_at = CURRENT_TIMESTAMP "
                "WHERE user_id = :i"
            ),
            {"h": new_hash, "i": int(user_id)},
        )


def update_totp_secret(engine: Engine, user_id: int, secret: str | None) -> None:
    """TOTP secret を更新する (``None`` で無効化)。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE users SET totp_secret = :s, updated_at = CURRENT_TIMESTAMP "
                "WHERE user_id = :i"
            ),
            {"s": secret, "i": int(user_id)},
        )
