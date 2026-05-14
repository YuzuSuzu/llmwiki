"""認証 handler (T12 Phase 6 / FR-14)。

エンドポイント:
    - POST /auth/login (TOTP 含む)
    - POST /auth/logout
    - POST /auth/totp-verify (step-up MFA 用)
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from feature_locator.api.constants import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    SESSION_COOKIE_NAME,
)
from feature_locator.api.deps import get_auth_services, get_verified_session
from feature_locator.api.schemas.auth import (
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    SessionInfo,
    TotpChallenge,
    TotpVerifyResponse,
)
from feature_locator.api.schemas.errors import AccessDenied, Unauthorized
from feature_locator.application.admin.auth_services import (
    AuthServices,
    verify_user_totp_code,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

#: Cookie の age (秒)。session TTL と一致 (1 時間)。
_COOKIE_MAX_AGE_SEC: int = 60 * 60


def _make_session_info(domain_session: Any, user: Any) -> SessionInfo:
    """domain ``Session`` + ``User`` から API DTO へ変換する。"""
    return SessionInfo(
        user_id=int(user.user_id),
        username=str(user.username),
        display_name=getattr(user, "display_name", None),
        is_admin=bool(user.is_admin),
        expires_at=domain_session.expires_at.isoformat(timespec="seconds"),
        step_up_verified=domain_session.step_up_verified_at is not None,
    )


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    auth_services: AuthServices = Depends(get_auth_services),
) -> LoginResponse:
    """ユーザ認証 + セッション発行 (FR-14)。

    Raises:
        Unauthorized: 認証失敗 (詳細理由は内部ログのみ、レスポンスは一括 401)。
    """
    client = request.client
    ip_address = client.host if client else None
    user_agent = request.headers.get("user-agent")
    result = auth_services.authentication.authenticate(
        body.username,
        body.password,
        body.totp_code,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if (
        not result.ok
        or result.session is None
        or result.user is None
        or result.plaintext_token is None
        or result.plaintext_csrf is None
    ):
        logger.info("login failed", extra={"reason": str(result.reason)})
        raise Unauthorized("authentication failed")

    cookie_value = f"{result.session.session_id}.{result.plaintext_token}"
    # ``secure`` / ``samesite`` は ``FL_COOKIE_SECURE`` 環境変数で制御 (NFR-S-04 / NFR-S-14)。
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_value,
        max_age=_COOKIE_MAX_AGE_SEC,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        path="/",
    )
    return LoginResponse(
        session=_make_session_info(result.session, result.user),
        token=result.plaintext_token,
        csrf_token=result.plaintext_csrf,
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    response: Response,
    verified: Any = Depends(get_verified_session),
    auth_services: AuthServices = Depends(get_auth_services),
) -> LogoutResponse:
    """セッションを破棄し Cookie をクリアする。"""
    ok = auth_services.authentication.logout(verified.session.session_id)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return LogoutResponse(ok=bool(ok))


@router.post("/totp-verify", response_model=TotpVerifyResponse)
def totp_verify(
    body: TotpChallenge,
    verified: Any = Depends(get_verified_session),
    auth_services: AuthServices = Depends(get_auth_services),
) -> TotpVerifyResponse:
    """step-up MFA (admin 必須)。

    Notes:
        admin が監査ログ閲覧等を行う直前に呼び、``sessions.step_up_verified_at``
        を更新する。失敗は 403 (理由は伏せる)。
    """
    user = verified.user
    if not user.is_admin:
        raise AccessDenied("admin role required for totp-verify")

    ok = verify_user_totp_code(
        auth_services, user_id=int(user.user_id), code=body.totp_code
    )
    if not ok:
        raise AccessDenied("invalid totp code")
    auth_services.authentication.record_totp_verification(
        verified.session.session_id, step_up=body.step_up
    )
    return TotpVerifyResponse(ok=True, step_up_verified=body.step_up)


__all__ = ["router"]
