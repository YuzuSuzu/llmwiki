"""Auth gateway 具象 (T07 Phase 9a)。

``domain.services.auth_service`` の ``UsersGateway`` / ``SessionsGateway``
Protocol を SQLAlchemy + ``db.raw`` で実装する glue 層。

設計上の位置づけ:
    レイヤ契約 (api → application → domain → infrastructure → db) の中で、
    ``db`` 層は ``domain`` を import できない。一方で ``application`` 層は
    ``db.raw`` を直接 import できない。これを両立するため、``scanner`` と
    同じく非レイヤパッケージ ``feature_locator.auth`` に glue を置き、
    raw record (``UserRecord``/``SessionRecord``) → domain モデル変換と
    ``application`` 層からの呼び出し受付の双方を担う。

参照:
- doc/output/02_functional_design.md v0.4 §2 AuthN ミドルウェア
- ``.importlinter`` `no_raw_db_from_application` 契約
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.engine import Engine

from feature_locator.auth.totp_secret_storage import TotpSecretStorage
from feature_locator.db.raw import sessions_repo, users_repo
from feature_locator.db.raw.sessions_repo import SessionRecord
from feature_locator.db.raw.users_repo import UserRecord
from feature_locator.domain.models.auth import Session, User, UserRole, UserStatus

logger = logging.getLogger(__name__)


def _parse_utc_iso(value: str) -> datetime:
    """ISO8601 文字列を **tz-aware UTC** datetime に復元する (T24-D)。

    旧コードは ``Clock.now()`` が tz-naive UTC を返していたため、DB に
    ``2026-05-17T12:00:00`` (オフセット無し) で保存された row が存在し得る。
    T24-D 以降 ``Clock.now()`` は aware UTC を返すので、aware 同士の比較で
    ``TypeError`` を回避するため、復元時に naive を **UTC として** aware 化する。

    Args:
        value: ISO8601 文字列 (オフセット有無いずれも可)。

    Returns:
        tz-aware UTC datetime。
    """
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        # 旧 row (オフセット無し) は naive UTC として保存されている前提
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _record_to_user(rec: UserRecord) -> User:
    """``UserRecord`` → ``User`` (ドメイン) 変換。

    T22-B (R2-N-3): ``role`` 列を ``UserRole`` Enum に変換する。未知の値が
    入っていた場合は安全側 (``GENERAL``) にフォールバックする。

    T24-D: ``lockout_until`` を tz-aware UTC で復元する (Clock との比較互換)。
    """
    lockout_dt: datetime | None = None
    if rec.lockout_until:
        lockout_dt = _parse_utc_iso(rec.lockout_until)
    try:
        role = UserRole(rec.role)
    except ValueError:
        logger.warning(
            "users.role contains unknown value; falling back to GENERAL",
            extra={"user_id": rec.user_id, "role_raw": rec.role},
        )
        role = UserRole.GENERAL
    return User(
        user_id=rec.user_id,
        username=rec.username,
        display_name=rec.display_name,
        sid=rec.sid,
        is_admin=rec.is_admin,
        status=UserStatus(rec.status),
        failed_attempts=rec.failed_attempts,
        lockout_until=lockout_dt,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        role=role,
    )


def _record_to_session(rec: SessionRecord) -> Session:
    """``SessionRecord`` → ``Session`` (ドメイン) 変換。

    T24-D: 日時列を tz-aware UTC で復元する (Clock との比較互換)。
    """
    return Session(
        session_id=rec.session_id,
        user_id=rec.user_id,
        token_hash=rec.token_hash,
        csrf_token_hash=rec.csrf_token_hash,
        expires_at=_parse_utc_iso(rec.expires_at),
        last_totp_at=_parse_utc_iso(rec.last_totp_at) if rec.last_totp_at else None,
        step_up_verified_at=(
            _parse_utc_iso(rec.step_up_verified_at)
            if rec.step_up_verified_at
            else None
        ),
        ip_address=rec.ip_address,
        user_agent=rec.user_agent,
        created_at=rec.created_at,
    )


class SqlAlchemyUsersGateway:
    """``users_repo`` をラップし ``UsersGateway`` Protocol を満たす。

    NFR-S-23 / AUD-C-1:
        DB 内の ``users.totp_secret`` は DPAPI ラップ済 base64 文字列で保存される。
        ``get_totp_secret`` 取得時に ``TotpSecretStorage.retrieve`` で平文 Base32
        に戻し、認証 (TOTP 検証) 側に渡す。``totp_storage`` 未指定時は wrap 機構
        を介さず生値を返す (DPAPI 移行前互換シナリオ、本番禁止)。
    """

    def __init__(
        self,
        engine: Engine,
        *,
        totp_storage: TotpSecretStorage | None = None,
    ) -> None:
        """Args:
        engine: SQLAlchemy ``Engine``。
        totp_storage: TOTP secret unwrap 用 Storage (None で unwrap 無効)。
        """
        self._engine = engine
        self._totp_storage = totp_storage

    def get_user_by_username(self, username: str) -> User | None:
        """``users_repo.get_user_by_username`` の委譲。"""
        rec = users_repo.get_user_by_username(self._engine, username)
        return _record_to_user(rec) if rec is not None else None

    def get_user_by_id(self, user_id: int) -> User | None:
        """``users_repo.get_user_by_id`` の委譲。"""
        rec = users_repo.get_user_by_id(self._engine, user_id)
        return _record_to_user(rec) if rec is not None else None

    def get_password_hash(self, user_id: int) -> str | None:
        """パスワード hash 取得 (検証用、最小権限)。"""
        return users_repo.get_password_hash(self._engine, user_id)

    def get_totp_secret(self, user_id: int) -> str | None:
        """TOTP secret 取得。

        ``TotpSecretStorage`` が DI されている場合は DPAPI unwrap した平文
        Base32 を返す。unwrap 失敗 (machine SID 変更等) 時は ``RuntimeError``
        を logger.warning と共に発生させ、認証側に再 enrollment 要求の判断を
        委ねる (ADR-012)。

        Returns:
            平文 Base32 secret (None 可)。
        """
        stored = users_repo.get_totp_secret(self._engine, user_id)
        if stored is None:
            return None
        if self._totp_storage is None:
            return stored
        try:
            return self._totp_storage.retrieve(stored)
        except (RuntimeError, ValueError) as exc:
            logger.warning(
                "totp_secret unwrap failed; reenrollment required",
                extra={"user_id": user_id, "error_kind": type(exc).__name__},
            )
            raise

    def increment_failed_attempts(self, user_id: int) -> int:
        """失敗回数 +1 (現在値を返す)。"""
        return users_repo.increment_failed_attempts(self._engine, user_id)

    def reset_failed_attempts(self, user_id: int) -> None:
        """失敗回数 0 + lockout 解除。"""
        users_repo.reset_failed_attempts(self._engine, user_id)

    def set_lockout(self, user_id: int, until: datetime) -> None:
        """``lockout_until`` を設定。"""
        users_repo.set_lockout(self._engine, user_id, until)

    def update_password_hash(self, user_id: int, new_hash: str) -> None:
        """パスワード hash 更新 (Argon2 再 hash 用)。"""
        users_repo.update_password_hash(self._engine, user_id, new_hash)


class SqlAlchemySessionsGateway:
    """``sessions_repo`` をラップし ``SessionsGateway`` Protocol を満たす。"""

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    def insert_session(
        self,
        *,
        session_id: str,
        user_id: int,
        token_hash: str,
        csrf_token_hash: str,
        expires_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
    ) -> bool:
        """``sessions_repo.insert_session`` の委譲。"""
        return sessions_repo.insert_session(
            self._engine,
            sessions_repo.SessionInsert(
                session_id=session_id,
                user_id=user_id,
                token_hash=token_hash,
                csrf_token_hash=csrf_token_hash,
                expires_at=expires_at,
                ip_address=ip_address,
                user_agent=user_agent,
            ),
        )

    def get_session(self, session_id: str) -> Session | None:
        """``sessions_repo.get_session`` の委譲。"""
        rec = sessions_repo.get_session(self._engine, session_id)
        return _record_to_session(rec) if rec is not None else None

    def update_session_step_up(
        self,
        session_id: str,
        *,
        last_totp_at: datetime,
        step_up_verified_at: datetime | None,
    ) -> bool:
        """セッションの TOTP / step-up 検証時刻を更新。"""
        return sessions_repo.update_session_step_up(
            self._engine,
            session_id,
            last_totp_at=last_totp_at,
            step_up_verified_at=step_up_verified_at,
        )

    def delete_session(self, session_id: str) -> bool:
        """セッション削除 (logout)。"""
        return sessions_repo.delete_session(self._engine, session_id)

    def delete_expired_sessions(self, now: datetime) -> int:
        """期限切れ一括削除 (バッチ用)。"""
        return sessions_repo.delete_expired_sessions(self._engine, now)
