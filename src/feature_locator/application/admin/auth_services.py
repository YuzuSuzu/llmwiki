"""認証サービス DI コンテナ (T07 Phase 9a)。

``AuthenticationService`` + 依存ポート (PasswordHasher / SessionTokenGenerator
/ TotpService / Clock) を 1 つの構造体にまとめ、CLI / API ハンドラ /
統合テストの双方から共通インタフェースで取得できるようにする。

参照: ``application.scanner_service.ScannerService.from_config_path`` の
ファクトリパターンを踏襲。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import Engine

from feature_locator.auth.db_gateways import (
    SqlAlchemySessionsGateway,
    SqlAlchemyUsersGateway,
)
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.ports.clock import Clock
from feature_locator.domain.ports.password_hasher import PasswordHasher
from feature_locator.domain.ports.session_token_generator import SessionTokenGenerator
from feature_locator.domain.services.auth_service import (
    Argon2PasswordHasher,
    AuthenticationService,
    Sha256SessionTokenGenerator,
)
from feature_locator.domain.services.totp_service import TotpService

logger = logging.getLogger(__name__)


class _UtcClock:
    """``datetime.utcnow`` ベースの ``Clock`` Port 実装 (本番用)。"""

    def now(self) -> datetime:
        """現在時刻を UTC (tz-naive) で返す。"""
        # tz 比較で違反しないよう naive UTC を返す
        return datetime.now(UTC).replace(tzinfo=None)

    def monotonic(self) -> float:
        """単調増加クロック (秒)。"""
        import time

        return time.monotonic()


@dataclass(frozen=True)
class AuthServices:
    """認証関連の DI 一式。

    Attributes:
        engine: SQLAlchemy ``Engine``。
        authentication: ``AuthenticationService``。
        password_hasher: PasswordHasher 実装。
        token_generator: SessionTokenGenerator 実装。
        totp_service: TotpService。
        clock: Clock Port。
    """

    engine: Engine
    authentication: AuthenticationService
    password_hasher: PasswordHasher
    token_generator: SessionTokenGenerator
    totp_service: TotpService
    clock: Clock


def build_auth_services(
    engine: Engine,
    *,
    password_hasher: PasswordHasher | None = None,
    token_generator: SessionTokenGenerator | None = None,
    totp_service: TotpService | None = None,
    clock: Clock | None = None,
) -> AuthServices:
    """既存 ``Engine`` から ``AuthServices`` を構築する。

    Args:
        engine: SQLAlchemy ``Engine``。
        password_hasher: 差し替えたい場合のみ指定。既定は ``Argon2PasswordHasher``。
        token_generator: 同上。既定は ``Sha256SessionTokenGenerator``。
        totp_service: 同上。
        clock: 同上。既定は ``_UtcClock``。

    Returns:
        構築済 ``AuthServices``。
    """
    hasher = password_hasher or Argon2PasswordHasher()
    tokens = token_generator or Sha256SessionTokenGenerator()
    totp = totp_service or TotpService()
    real_clock: Clock = clock or _UtcClock()

    users_gw = SqlAlchemyUsersGateway(engine)
    sessions_gw = SqlAlchemySessionsGateway(engine)
    auth = AuthenticationService(
        users=users_gw,
        sessions=sessions_gw,
        password_hasher=hasher,
        token_generator=tokens,
        totp_service=totp,
        clock=real_clock,
    )
    return AuthServices(
        engine=engine,
        authentication=auth,
        password_hasher=hasher,
        token_generator=tokens,
        totp_service=totp,
        clock=real_clock,
    )


def auth_services_from_db_path(
    db_path: str | Path | None = None,
    **overrides: object,
) -> AuthServices:
    """DB パスから ``AuthServices`` を構築する (CLI / 統合テスト用)。"""
    path = str(db_path) if db_path is not None else get_default_db_path()
    engine = create_app_engine(path)
    return build_auth_services(engine, **overrides)  # type: ignore[arg-type]


def verify_user_totp_code(
    services: AuthServices, *, user_id: int, code: str
) -> bool:
    """``services.totp_service`` を使ってユーザの TOTP を検証する (T12 連携)。

    Args:
        services: ``AuthServices``。
        user_id: 対象ユーザ ID。
        code: ユーザ提示 TOTP コード。

    Returns:
        正しければ True。secret 未登録 / 検証失敗 / 形式不正は False。
    """
    secret = SqlAlchemyUsersGateway(services.engine).get_totp_secret(user_id)
    if not secret:
        return False
    try:
        return services.totp_service.verify_code(
            secret, code, now=services.clock.now()
        )
    except (ValueError, TypeError) as exc:
        logger.warning("verify_user_totp_code failed", extra={"error": str(exc)})
        return False
