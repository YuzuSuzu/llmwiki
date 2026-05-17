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
from feature_locator.auth.totp_secret_storage import TotpSecretStorage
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
from feature_locator.infrastructure.credential.dpapi_provider import (
    CredentialProvider,
    DpapiCredentialProvider,
    FakeCredentialProvider,
)

logger = logging.getLogger(__name__)


def _default_totp_secret_storage() -> TotpSecretStorage:
    """環境に応じた既定 ``TotpSecretStorage`` (NFR-S-23, AUD-C-1)。"""
    provider: CredentialProvider
    try:
        provider = DpapiCredentialProvider()
    except RuntimeError:
        logger.info(
            "Auth TOTP storage: pywin32 unavailable, using FakeCredentialProvider"
        )
        provider = FakeCredentialProvider()
    return TotpSecretStorage(provider, scope="machine")


class _UtcClock:
    """``datetime.now(UTC)`` ベースの ``Clock`` Port 実装 (本番用)。

    T24-D / Issue #2:
        以前は ``datetime.now(UTC).replace(tzinfo=None)`` で tz-naive UTC を
        返していたが、tz-naive datetime の ``.timestamp()`` は POSIX 仕様で
        「ローカルタイムとして解釈」されるため、JST 環境では UTC ベースの
        外部 authenticator アプリの TOTP コードが 9 時間ずれて常に拒否される
        不具合 (totp_invalid) を引き起こしていた。
        本実装は **tz-aware UTC** を返す。下流 (TotpService 等) も
        defensive に aware/naive 双方を UTC 解釈する。
    """

    def now(self) -> datetime:
        """現在時刻を **tz-aware UTC** で返す (T24-D fix)。"""
        return datetime.now(UTC)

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
    totp_secret_storage: TotpSecretStorage | None = None,
) -> AuthServices:
    """既存 ``Engine`` から ``AuthServices`` を構築する。

    Args:
        engine: SQLAlchemy ``Engine``。
        password_hasher: 差し替えたい場合のみ指定。既定は ``Argon2PasswordHasher``。
        token_generator: 同上。既定は ``Sha256SessionTokenGenerator``。
        totp_service: 同上。
        clock: 同上。既定は ``_UtcClock``。
        totp_secret_storage: DB 保存値の DPAPI unwrap に用いる Storage。
            ``None`` の場合は本番環境では DPAPI、Linux CI / pywin32 不在では
            Fake を自動選択する (AUD-C-1)。明示的に ``None`` を渡しても
            自動選択が走るが、テストで unwrap 無効化したい場合は
            ``SqlAlchemyUsersGateway`` を直接構築すること。

    Returns:
        構築済 ``AuthServices``。
    """
    hasher = password_hasher or Argon2PasswordHasher()
    tokens = token_generator or Sha256SessionTokenGenerator()
    totp = totp_service or TotpService()
    real_clock: Clock = clock or _UtcClock()
    real_storage = totp_secret_storage or _default_totp_secret_storage()

    users_gw = SqlAlchemyUsersGateway(engine, totp_storage=real_storage)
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
    # AUD-C-1: DPAPI unwrap した平文 Base32 を渡す。AuthServices が
    # 既に保持する users gateway を再利用すれば totp_storage 結線も維持される。
    try:
        # AuthenticationService が保持している users gateway を取り出す。
        users_gw = services.authentication._users
        secret = users_gw.get_totp_secret(user_id)
    except (RuntimeError, ValueError) as exc:
        logger.warning(
            "verify_user_totp_code: totp unwrap failed",
            extra={"user_id": user_id, "error_kind": type(exc).__name__},
        )
        return False
    if not secret:
        return False
    try:
        return services.totp_service.verify_code(
            secret, code, now=services.clock.now()
        )
    except (ValueError, TypeError) as exc:
        logger.warning("verify_user_totp_code failed", extra={"error": str(exc)})
        return False
