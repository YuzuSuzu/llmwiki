"""OBO (On-Behalf-Of) middleware (T12 Phase 6 / FR-18)。

設計:
    ``Authorization: OBO <token>`` を受け取り、token を session_id.bearer
    として扱う。実体は ``AuthMiddleware`` と同じ verify_session 経路に流す。
    別ヘッダにする理由は、Codex CLI 等から発行する OBO 経路を audit に
    別アクション ``obo_call`` で記録できるようにするため (T16 連携)。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from feature_locator.api.constants import OBO_HEADER, OBO_SCHEME

logger = logging.getLogger(__name__)


class OboMiddleware(BaseHTTPMiddleware):
    """OBO ヘッダから session を attach する middleware。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """``Authorization: OBO <session_id>.<token>`` を解釈する。"""
        # AuthMiddleware が既に session を attach 済なら何もしない
        if getattr(request.state, "session", None) is not None:
            return await call_next(request)

        auth = request.headers.get(OBO_HEADER)
        if not auth:
            return await call_next(request)
        scheme, _, value = auth.partition(" ")
        if scheme != OBO_SCHEME or not value or "." not in value:
            return await call_next(request)

        container = getattr(request.app.state, "container", None)
        if container is None:
            return await call_next(request)

        session_id, _, token = value.partition(".")
        verified = container.auth_services.authentication.verify_session(
            session_id, token
        )
        if verified is None:
            return await call_next(request)
        request.state.session = verified
        request.state.obo = True
        return await call_next(request)


__all__ = ["OboMiddleware"]
