"""AuthN middleware (T12 Phase 6 / FR-14)。

Cookie (``fl_session``) または ヘッダ (``X-FL-Token``) で
session_id + bearer token を取得し、``AuthenticationService.verify_session``
で検証する。検証成功時は ``request.state.session`` に
``VerifiedSession`` を attach する。

CSRF:
    state-changing (POST/PUT/DELETE/PATCH) で Cookie session を利用する
    場合のみ ``X-CSRF-Token`` を必須にする (NFR-S-04)。

例外:
    認証失敗時はそのまま 401 を返さず、``request.state.session = None``
    とし、ハンドラ側の ``Depends(get_verified_session)`` で 401 を出す
    (public エンドポイント /health /auth/login を許可するため)。
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from feature_locator.api.constants import (
    CSRF_HEADER,
    SESSION_COOKIE_NAME,
    SESSION_TOKEN_HEADER,
)
from feature_locator.api.schemas.errors import AccessDenied, ErrorResponse

logger = logging.getLogger(__name__)

#: CSRF 必須メソッド集合 (RFC 7231 safe メソッドは除外)。
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

#: 認証スキップ対象パス (prefix 一致)。
PUBLIC_PATHS: tuple[str, ...] = (
    "/health",
    "/metrics",  # T24-BJ: Prometheus scrape 用 (NW 層で IP allow-list 推奨)
    "/auth/login",
    "/docs",
    "/openapi.json",
    "/redoc",
    # T13 Web UI: ログイン / ログアウト / ルート / 静的アセット
    "/login",
    "/logout",
    "/",
    "/static",
)


def _is_public_path(path: str) -> bool:
    """public 対象か。"""
    return any(path == p or path.startswith(p + "/") for p in PUBLIC_PATHS)


class AuthMiddleware(BaseHTTPMiddleware):
    """認証 middleware (Cookie + ヘッダ両対応)。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """セッション検証。"""
        request.state.session = None

        # public パスはそのまま通す
        if _is_public_path(request.url.path):
            return await call_next(request)

        container = getattr(request.app.state, "container", None)
        if container is None:
            logger.error("auth middleware: container is missing")
            return await call_next(request)

        # session_id + token 取得 (Cookie 優先、ヘッダフォールバック)
        cookie_value = request.cookies.get(SESSION_COOKIE_NAME)
        header_value = request.headers.get(SESSION_TOKEN_HEADER)
        token_for_check: str | None = None
        session_id: str | None = None

        # Cookie 形式: <session_id>.<token> を採用
        if cookie_value and "." in cookie_value:
            session_id, _, token_for_check = cookie_value.partition(".")
            using_cookie = True
        elif header_value and "." in header_value:
            session_id, _, token_for_check = header_value.partition(".")
            using_cookie = False
        else:
            return await call_next(request)

        if not session_id or not token_for_check:
            return await call_next(request)

        verified = container.auth_services.authentication.verify_session(
            session_id, token_for_check
        )
        if verified is None:
            return await call_next(request)

        # CSRF check (Cookie 経由 + state-changing メソッド)
        if using_cookie and request.method.upper() in _STATE_CHANGING_METHODS:
            csrf_header = request.headers.get(CSRF_HEADER)
            if not csrf_header:
                return self._csrf_error("missing csrf header")
            expected = hashlib.sha256(csrf_header.encode("utf-8")).hexdigest()
            if expected != verified.session.csrf_token_hash:
                logger.warning(
                    "csrf mismatch",
                    extra={"session_id": session_id},
                )
                return self._csrf_error("csrf token mismatch")

        request.state.session = verified
        return await call_next(request)

    @staticmethod
    def _csrf_error(message: str) -> JSONResponse:
        """CSRF エラー (403) JSON を返す。"""
        err = AccessDenied(message)
        body = ErrorResponse(
            code=err.code, message=err.message, detail=None
        ).model_dump()
        return JSONResponse(status_code=err.status_code, content=body)


__all__ = ["PUBLIC_PATHS", "AuthMiddleware"]
