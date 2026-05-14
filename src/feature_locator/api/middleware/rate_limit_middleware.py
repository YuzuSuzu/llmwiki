"""レートリミット middleware (T12 Phase 6 / NFR-S-17)。

3 軸 (user / ip / session) AND バケットで判定し、超過は 429 を返す。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from feature_locator.api.schemas.errors import ErrorResponse, TooManyRequests

logger = logging.getLogger(__name__)

#: 認証前ユーザのキー (匿名・login 試行用)。
_ANON_USER_KEY: str = "anon"
_ANON_SESSION_KEY: str = "none"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """token bucket 3 軸 AND middleware。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """rate limit を判定。"""
        container = getattr(request.app.state, "container", None)
        if container is None:
            return await call_next(request)

        session = getattr(request.state, "session", None)
        user_key = (
            str(session.user.user_id) if session is not None else _ANON_USER_KEY
        )
        session_key = (
            session.session.session_id if session is not None else _ANON_SESSION_KEY
        )
        client = request.client
        ip_key = client.host if client and client.host else "0.0.0.0"  # noqa: S104

        if container.rate_limiter.allow(
            user_key=user_key, ip_key=ip_key, session_key=session_key
        ):
            return await call_next(request)

        logger.warning(
            "rate limit exceeded",
            extra={
                "user_key": user_key,
                "ip_key": ip_key,
                "path": request.url.path,
            },
        )
        err = TooManyRequests("rate limit exceeded")
        body = ErrorResponse(
            code=err.code, message=err.message, detail=None
        ).model_dump()
        return JSONResponse(status_code=err.status_code, content=body)


__all__ = ["RateLimitMiddleware"]
