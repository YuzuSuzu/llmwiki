"""``sessions`` テーブルの低レベル CRUD (T07 Phase 9a)。

``db.raw`` は ``domain`` を import しない (layered contract)。本モジュールは
``SessionRecord`` という raw DTO を返し、glue 層が ``domain.models.auth.Session``
への変換を担う。

参照:
- doc/output/02_functional_design.md v0.4 §3 sessions テーブル
- ``db/migrations/versions/20260514_0001_initial_schema.py`` sessions DDL
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionRecord:
    """``sessions`` テーブル 1 行の raw 表現 (domain 非依存)。"""

    session_id: str
    user_id: int
    token_hash: str
    csrf_token_hash: str
    expires_at: str  # ISO8601
    last_totp_at: str | None
    step_up_verified_at: str | None
    ip_address: str | None
    user_agent: str | None
    created_at: str


@dataclass(frozen=True)
class SessionInsert:
    """``insert_session`` の入力 DTO。"""

    session_id: str
    user_id: int
    token_hash: str
    csrf_token_hash: str
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None


_SELECT_COLUMNS = (
    "session_id, user_id, token_hash, csrf_token_hash, expires_at, "
    "last_totp_at, step_up_verified_at, ip_address, user_agent, created_at"
)


def _row_to_record(row: tuple) -> SessionRecord:
    """SQL 行 → ``SessionRecord`` 変換。"""
    (
        session_id,
        user_id,
        token_hash,
        csrf_token_hash,
        expires_at,
        last_totp_at,
        step_up_verified_at,
        ip_address,
        user_agent,
        created_at,
    ) = row
    return SessionRecord(
        session_id=str(session_id),
        user_id=int(user_id),
        token_hash=str(token_hash),
        csrf_token_hash=str(csrf_token_hash),
        expires_at=str(expires_at),
        last_totp_at=str(last_totp_at) if last_totp_at else None,
        step_up_verified_at=str(step_up_verified_at) if step_up_verified_at else None,
        ip_address=str(ip_address) if ip_address is not None else None,
        user_agent=str(user_agent) if user_agent is not None else None,
        created_at=str(created_at),
    )


def insert_session(engine: Engine, session: SessionInsert) -> bool:
    """``sessions`` に 1 行 INSERT する。

    Returns:
        成功時 ``True``、PK 衝突などで失敗時 ``False``。
    """
    sql = text(
        """
        INSERT INTO sessions (
            session_id, user_id, token_hash, csrf_token_hash, expires_at,
            ip_address, user_agent
        ) VALUES (
            :session_id, :user_id, :token_hash, :csrf_token_hash, :expires_at,
            :ip_address, :user_agent
        )
        """
    )
    try:
        with engine.begin() as conn:
            conn.execute(
                sql,
                {
                    "session_id": session.session_id,
                    "user_id": int(session.user_id),
                    "token_hash": session.token_hash,
                    "csrf_token_hash": session.csrf_token_hash,
                    "expires_at": session.expires_at.isoformat(),
                    "ip_address": session.ip_address,
                    "user_agent": session.user_agent,
                },
            )
    except Exception as exc:
        logger.warning("insert_session failed", extra={"error": str(exc)})
        return False
    return True


def get_session(engine: Engine, session_id: str) -> SessionRecord | None:
    """``session_id`` でセッションを 1 件取得する。"""
    # NOTE: _SELECT_COLUMNS は定数、bind param は :s のみ (S608 false positive)
    sql = text(f"SELECT {_SELECT_COLUMNS} FROM sessions WHERE session_id = :s")  # noqa: S608
    with engine.connect() as conn:
        row = conn.execute(sql, {"s": session_id}).fetchone()
    return _row_to_record(tuple(row)) if row is not None else None


def update_session_step_up(
    engine: Engine,
    session_id: str,
    *,
    last_totp_at: datetime,
    step_up_verified_at: datetime | None = None,
) -> bool:
    """セッションの ``last_totp_at`` / ``step_up_verified_at`` を更新する。"""
    if step_up_verified_at is not None:
        sql = text(
            "UPDATE sessions SET last_totp_at = :t, step_up_verified_at = :v "
            "WHERE session_id = :s"
        )
        params = {
            "t": last_totp_at.isoformat(),
            "v": step_up_verified_at.isoformat(),
            "s": session_id,
        }
    else:
        sql = text("UPDATE sessions SET last_totp_at = :t WHERE session_id = :s")
        params = {"t": last_totp_at.isoformat(), "s": session_id}
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return (result.rowcount or 0) > 0


def delete_session(engine: Engine, session_id: str) -> bool:
    """セッションを 1 件削除する (logout)。"""
    sql = text("DELETE FROM sessions WHERE session_id = :s")
    with engine.begin() as conn:
        result = conn.execute(sql, {"s": session_id})
    return (result.rowcount or 0) > 0


def delete_expired_sessions(engine: Engine, now: datetime) -> int:
    """``expires_at <= now`` のセッションを一括削除する。"""
    sql = text("DELETE FROM sessions WHERE expires_at <= :n")
    with engine.begin() as conn:
        result = conn.execute(sql, {"n": now.isoformat()})
    return int(result.rowcount or 0)
