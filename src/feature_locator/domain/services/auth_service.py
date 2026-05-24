"""認証ドメインサービス (T07 Phase 9a)。

責務:
- ``Argon2PasswordHasher``: Argon2id 実装 (argon2-cffi、NFR-S-18)。
- ``Sha256SessionTokenGenerator``: ``secrets.token_urlsafe`` + sha256 を使った
  bearer / CSRF token 生成。
- ``AuthenticationService``: パスワード + TOTP の認証フロー、ロックアウト管理、
  session 検証 / logout、step-up MFA への伏線 (record_totp_verification)。

import-linter 整合:
    domain → infrastructure / db 直接 import 禁止に従い、DB 操作は
    ``UsersGateway`` / ``SessionsGateway`` Protocol 経由で受け取る。
    具象 (``db.raw.*``) は application 層が ``AuthServices`` ファクトリで結線する。

参照:
- doc/output/01_requirements.md v1.0 FR-14 / NFR-S-05 / NFR-S-18
- doc/output/02_functional_design.md v0.4 §2 AuthN ミドルウェア
- doc/output/04_architecture.md v0.4 §5.1 AuthN/AuthZ
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from argon2 import PasswordHasher as _Argon2Hasher
from argon2 import Type as _Argon2Type
from argon2.exceptions import (
    InvalidHash,
    VerificationError,
    VerifyMismatchError,
)

from feature_locator.domain.models.auth import Session, User, UserStatus
from feature_locator.domain.ports.clock import Clock
from feature_locator.domain.ports.password_hasher import PasswordHasher
from feature_locator.domain.ports.session_token_generator import (
    GeneratedSessionToken,
    SessionTokenGenerator,
)
from feature_locator.domain.services.totp_service import TOTP_WINDOW, TotpService

logger = logging.getLogger(__name__)

#: ロックアウト発火しきい値 (連続失敗回数)
LOCKOUT_THRESHOLD: int = 5
#: ロックアウト期間 (分)
LOCKOUT_DURATION_MINUTES: int = 15
#: セッション TTL (分)
SESSION_TTL_MINUTES: int = 60


class AuthFailureReason(StrEnum):
    """``AuthResult.reason`` に格納する失敗理由の列挙。"""

    OK = "ok"
    UNKNOWN_USER = "unknown_user"
    DISABLED = "disabled"
    LOCKED_OUT = "locked_out"
    BAD_PASSWORD = "bad_password"  # noqa: S105 - 失敗理由ラベル (機密値ではない)
    UNMAPPED_SID = "unmapped_sid"
    TOTP_REQUIRED = "totp_required"
    TOTP_INVALID = "totp_invalid"


@dataclass(frozen=True)
class AuthResult:
    """認証試行の結果。

    Attributes:
        ok: 成功時 ``True``。
        reason: 失敗理由 (成功時は ``OK``)。
        user: 成功時の認証済ユーザ。
        session: 発行されたセッション (token / csrf 平文を含む)。
        plaintext_token: クライアントに返す bearer token (平文)。
        plaintext_csrf: クライアントに返す CSRF token (平文)。
    """

    ok: bool
    reason: AuthFailureReason
    user: User | None = None
    session: Session | None = None
    plaintext_token: str | None = None
    plaintext_csrf: str | None = None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class VerifiedSession:
    """``verify_session`` の成功時返却 (user + session)。"""

    user: User
    session: Session


# ---------------------------------------------------------------------------
# Gateway Protocol (DB の代替境界)
# ---------------------------------------------------------------------------


class UsersGateway(Protocol):
    """``users`` テーブルへの最小アクセス境界 (DIP)。"""

    def get_user_by_username(self, username: str) -> User | None: ...
    def get_user_by_id(self, user_id: int) -> User | None: ...
    def get_password_hash(self, user_id: int) -> str | None: ...
    def get_totp_secret(self, user_id: int) -> str | None: ...
    def increment_failed_attempts(self, user_id: int) -> int: ...
    def reset_failed_attempts(self, user_id: int) -> None: ...
    def set_lockout(self, user_id: int, until: datetime) -> None: ...
    def update_password_hash(self, user_id: int, new_hash: str) -> None: ...


class SessionsGateway(Protocol):
    """``sessions`` テーブルへの最小アクセス境界 (DIP)。"""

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
    ) -> bool: ...
    def get_session(self, session_id: str) -> Session | None: ...
    def update_session_step_up(
        self,
        session_id: str,
        *,
        last_totp_at: datetime,
        step_up_verified_at: datetime | None,
    ) -> bool: ...
    def delete_session(self, session_id: str) -> bool: ...


# ---------------------------------------------------------------------------
# 具象実装
# ---------------------------------------------------------------------------


class Argon2PasswordHasher:
    """Argon2id ベースの ``PasswordHasher`` 実装 (NFR-S-18)。"""

    def __init__(
        self,
        *,
        time_cost: int = 3,
        memory_cost_kib: int = 64 * 1024,
        parallelism: int = 2,
    ) -> None:
        """初期化。

        Args:
            time_cost: Argon2 t パラメータ。
            memory_cost_kib: メモリ (KiB)。
            parallelism: 並列度。
        """
        self._hasher = _Argon2Hasher(
            time_cost=time_cost,
            memory_cost=memory_cost_kib,
            parallelism=parallelism,
            hash_len=32,
            salt_len=16,
            type=_Argon2Type.ID,
        )

    def hash(self, password: str) -> str:
        """平文パスワードから Argon2id hash を生成する。"""
        if not isinstance(password, str) or password == "":
            raise ValueError("password must be a non-empty string")
        return self._hasher.hash(password)

    def verify(self, password: str, hash_value: str) -> bool:
        """hash と平文を照合する (タイミング攻撃耐性)。"""
        if not password or not hash_value:
            return False
        try:
            return self._hasher.verify(hash_value, password)
        except (VerifyMismatchError, VerificationError, InvalidHash):
            return False
        except Exception:
            logger.exception("argon2 verify unexpected error")
            return False

    def needs_rehash(self, hash_value: str) -> bool:
        """パラメータが古いか判定する。"""
        try:
            return self._hasher.check_needs_rehash(hash_value)
        except InvalidHash:
            return True


class Sha256SessionTokenGenerator:
    """``secrets.token_urlsafe`` + sha256 で token を発行する実装。"""

    #: token のバイト長 (URL-safe Base64 で 43 文字相当)
    TOKEN_BYTES: int = 32

    def generate(self) -> GeneratedSessionToken:
        """新しい session_id / token / csrf token を生成する。"""
        session_id = secrets.token_urlsafe(self.TOKEN_BYTES)
        token = secrets.token_urlsafe(self.TOKEN_BYTES)
        csrf_token = secrets.token_urlsafe(self.TOKEN_BYTES)
        return GeneratedSessionToken(
            session_id=session_id,
            token=token,
            token_hash=self.hash_token(token),
            csrf_token=csrf_token,
            csrf_token_hash=self.hash_token(csrf_token),
        )

    def hash_token(self, token: str) -> str:
        """token の sha256 hex を返す (DB 保存用)。"""
        if not token:
            raise ValueError("token must not be empty")
        return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# AuthenticationService (主役)
# ---------------------------------------------------------------------------


class AuthenticationService:
    """認証フロー: password + (admin の場合) TOTP + session 発行。

    依存はすべて Port / Protocol で注入 (DIP)。
    実時間取得は ``Clock`` Port 経由 (ADR-017、テスト決定論性)。
    """

    def __init__(
        self,
        *,
        users: UsersGateway,
        sessions: SessionsGateway,
        password_hasher: PasswordHasher,
        token_generator: SessionTokenGenerator,
        totp_service: TotpService,
        clock: Clock,
        lockout_threshold: int = LOCKOUT_THRESHOLD,
        lockout_duration_minutes: int = LOCKOUT_DURATION_MINUTES,
        session_ttl_minutes: int = SESSION_TTL_MINUTES,
        totp_window: int = TOTP_WINDOW,
        totp_required: bool = True,
    ) -> None:
        """初期化。

        Args:
            totp_required: admin ユーザに対する TOTP 検証を要求するか。
                既定 ``True`` (admin = 2FA 必須、本来のセキュリティ要件)。
                ``False`` を渡すと admin でも password のみで認証可能になる
                (T24-AA、config ``auth.totp_required: false`` で切替)。
                注意: 開発・PoC 用の緩和設定であり、production では ``True``
                を強く推奨する (NFR-S-04)。
        """
        self._users = users
        self._sessions = sessions
        self._hasher = password_hasher
        self._token_gen = token_generator
        self._totp = totp_service
        self._clock = clock
        self._lockout_threshold = int(lockout_threshold)
        self._lockout_duration = timedelta(minutes=int(lockout_duration_minutes))
        self._session_ttl = timedelta(minutes=int(session_ttl_minutes))
        self._totp_window = int(totp_window)
        self._totp_required = bool(totp_required)

    @property
    def totp_required(self) -> bool:
        """admin に対する TOTP 検証要求の現在設定値 (read-only)。

        UI 側 (login form) が「TOTP 入力欄を出すかどうか」の判定に使う。
        """
        return self._totp_required

    # ---------------------------------------------------------------
    # 認証本体
    # ---------------------------------------------------------------

    def authenticate(
        self,
        username: str,
        password: str,
        totp_code: str | None = None,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResult:
        """username + password (+ admin は TOTP) で認証してセッションを発行する。

        Args:
            username: ログイン名。
            password: 平文パスワード。
            totp_code: TOTP コード (非 admin は無視)。
            ip_address: 監査用 IP。
            user_agent: 監査用 UA。

        Returns:
            ``AuthResult``。失敗時は ``ok=False`` + 理由 + 副作用 (失敗回数 inc)。
        """
        if not username or not password:
            return AuthResult(ok=False, reason=AuthFailureReason.UNKNOWN_USER)

        user = self._users.get_user_by_username(username)
        if user is None:
            logger.info("auth: unknown user", extra={"username": username})
            return AuthResult(ok=False, reason=AuthFailureReason.UNKNOWN_USER)

        if user.status != UserStatus.ACTIVE:
            logger.info("auth: disabled user", extra={"user_id": user.user_id})
            return AuthResult(ok=False, reason=AuthFailureReason.DISABLED, user=user)

        now = self._clock.now()
        if user.lockout_until is not None and user.lockout_until > now:
            logger.warning(
                "auth: locked out",
                extra={"user_id": user.user_id, "until": user.lockout_until.isoformat()},
            )
            return AuthResult(
                ok=False,
                reason=AuthFailureReason.LOCKED_OUT,
                user=user,
                extra={"lockout_until": user.lockout_until.isoformat()},
            )

        password_hash = self._users.get_password_hash(user.user_id)
        if not password_hash or not self._hasher.verify(password, password_hash):
            self._handle_failed_attempt(user, now)
            return AuthResult(ok=False, reason=AuthFailureReason.BAD_PASSWORD, user=user)

        if user.sid is None:
            logger.warning("auth: unmapped sid", extra={"user_id": user.user_id})
            return AuthResult(ok=False, reason=AuthFailureReason.UNMAPPED_SID, user=user)

        if user.is_admin and self._totp_required:
            secret = self._users.get_totp_secret(user.user_id)
            if not secret:
                logger.warning(
                    "auth: admin without totp secret", extra={"user_id": user.user_id}
                )
                return AuthResult(
                    ok=False, reason=AuthFailureReason.TOTP_REQUIRED, user=user
                )
            if not totp_code:
                return AuthResult(
                    ok=False, reason=AuthFailureReason.TOTP_REQUIRED, user=user
                )
            if not self._totp.verify_code(secret, totp_code, now=now, window=self._totp_window):
                self._handle_failed_attempt(user, now)
                return AuthResult(
                    ok=False, reason=AuthFailureReason.TOTP_INVALID, user=user
                )
        elif user.is_admin and not self._totp_required:
            # T24-AA: 開発・PoC 緩和モード。admin でも password のみで通過する。
            # production 環境では構成ガード (T24-W 系) または運用警告で検知する。
            logger.warning(
                "auth: admin TOTP verification skipped (totp_required=False)",
                extra={"user_id": user.user_id},
            )

        # 認証成功
        self._users.reset_failed_attempts(user.user_id)
        if self._hasher.needs_rehash(password_hash):
            try:
                self._users.update_password_hash(user.user_id, self._hasher.hash(password))
            except Exception:
                logger.exception("password rehash failed (non-fatal)")

        token = self._token_gen.generate()
        expires_at = now + self._session_ttl
        inserted = self._sessions.insert_session(
            session_id=token.session_id,
            user_id=user.user_id,
            token_hash=token.token_hash,
            csrf_token_hash=token.csrf_token_hash,
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if not inserted:
            logger.error("auth: insert_session failed")
            return AuthResult(ok=False, reason=AuthFailureReason.UNKNOWN_USER, user=user)

        # admin の場合は authenticate 時点で TOTP も検証済なので step-up 完了
        last_totp_at = now if user.is_admin else None
        if last_totp_at is not None:
            self._sessions.update_session_step_up(
                token.session_id,
                last_totp_at=last_totp_at,
                step_up_verified_at=last_totp_at,
            )

        session = self._sessions.get_session(token.session_id)
        return AuthResult(
            ok=True,
            reason=AuthFailureReason.OK,
            user=user,
            session=session,
            plaintext_token=token.token,
            plaintext_csrf=token.csrf_token,
        )

    # ---------------------------------------------------------------
    # session 検証 / logout / step-up
    # ---------------------------------------------------------------

    def verify_session(self, session_id: str, token: str) -> VerifiedSession | None:
        """session_id + bearer token を検証して ``VerifiedSession`` を返す。

        Args:
            session_id: クライアント提示のセッション ID。
            token: クライアント提示の平文 bearer token。

        Returns:
            検証成功時は ``VerifiedSession``、失敗は ``None``。
        """
        if not session_id or not token:
            return None
        session = self._sessions.get_session(session_id)
        if session is None:
            return None
        now = self._clock.now()
        if session.expires_at <= now:
            logger.info("session: expired", extra={"session_id": session_id})
            return None
        expected = self._token_gen.hash_token(token)
        if not secrets.compare_digest(expected, session.token_hash):
            logger.warning("session: token mismatch", extra={"session_id": session_id})
            return None
        user = self._users.get_user_by_id(session.user_id)
        if user is None or user.status != UserStatus.ACTIVE:
            return None
        return VerifiedSession(user=user, session=session)

    def logout(self, session_id: str) -> bool:
        """セッションを削除する (logout)。"""
        if not session_id:
            return False
        return self._sessions.delete_session(session_id)

    def record_totp_verification(self, session_id: str, *, step_up: bool = False) -> bool:
        """TOTP 検証イベントを ``sessions`` に記録する (step-up MFA 用)。

        Args:
            session_id: 対象セッション。
            step_up: ``True`` で ``step_up_verified_at`` も更新 (T16 で利用)。

        Returns:
            更新できれば ``True``。
        """
        now = self._clock.now()
        return self._sessions.update_session_step_up(
            session_id,
            last_totp_at=now,
            step_up_verified_at=now if step_up else None,
        )

    # ---------------------------------------------------------------
    # 内部ヘルパ
    # ---------------------------------------------------------------

    def _handle_failed_attempt(self, user: User, now: datetime) -> None:
        """失敗を 1 回加算し、しきい値超過時に lockout を掛ける。"""
        new_count = self._users.increment_failed_attempts(user.user_id)
        if new_count >= self._lockout_threshold:
            until = now + self._lockout_duration
            self._users.set_lockout(user.user_id, until)
            logger.warning(
                "auth: lockout triggered",
                extra={
                    "user_id": user.user_id,
                    "failed_attempts": new_count,
                    "until": until.isoformat(),
                },
            )
            # T24-BD (TR-INC-6): lockout 発火を HIGH incident emit
            # 同一 user_id で繰り返し発生する場合 (継続攻撃) は count++ で集約される。
            # T24-BG (TR-INC-17): dedupe_key の user_id を sha256[:8] でハッシュ化し、
            # recon (どの user が lockout 中か攻撃者が読み取れる) を緩和する。
            try:
                import hashlib

                from feature_locator.observability import (
                    Category,
                    Severity,
                    emit_incident,
                )
                user_id_hash = hashlib.sha256(
                    str(user.user_id).encode("utf-8")
                ).hexdigest()[:8]
                emit_incident(
                    severity=Severity.HIGH,
                    category=Category.AUTH_LOCKOUT,
                    title="認証失敗が閾値を超え、ユーザがロックアウトされた",
                    detail={
                        "user_id": user.user_id,  # detail 側はマスキング規約で hash 化される
                        "failed_attempts": new_count,
                        "lockout_until": until.isoformat(),
                        "threshold": self._lockout_threshold,
                    },
                    source="auth_service.lockout",
                    dedupe_key=f"auth_lockout|user_id_hash={user_id_hash}",
                    runbook="docs/admin/02_user_management.md",
                )
            except Exception:
                # incident emit 失敗で認証フロー自体は壊さない (best-effort)
                logger.exception("incident emit failed for auth lockout")
