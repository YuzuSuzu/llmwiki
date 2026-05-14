"""レートリミット middleware (T12 Phase 6 / NFR-S-17)。

3 軸 (user / ip / session) AND バケットで判定し、超過は 429 を返す。
"""

from __future__ import annotations

import logging
import os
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

#: ``X-Forwarded-For`` を信頼するプロキシ IP の許可リスト (環境変数経由)。
#: カンマ区切り。空なら ``request.client.host`` を使う既定動作を維持する。
_TRUSTED_PROXIES_ENV: str = "FL_TRUSTED_PROXIES"

#: rate limit を skip するパス (R2-M-6)。
#:
#: 監視 / ヘルスチェック由来のリクエストでバケットが枯渇しないようにする。
#: 完全一致または ``prefix + "/"`` の前方一致 (例: ``/static/app.css``) で判定。
_RATE_LIMIT_SKIP_PATHS: tuple[str, ...] = ("/health", "/static")


def _should_skip(path: str) -> bool:
    """``path`` が rate limit skip 対象かを判定する (R2-M-6)。"""
    for skip in _RATE_LIMIT_SKIP_PATHS:
        if path == skip or path.startswith(skip + "/"):
            return True
    return False


def _trusted_proxies() -> frozenset[str]:
    """``FL_TRUSTED_PROXIES`` を解釈する (起動時 1 回ではなく request 単位の get)。"""
    raw = os.environ.get(_TRUSTED_PROXIES_ENV, "")
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def _resolve_client_ip(request: Request) -> str:
    """rate limit 用クライアント IP を解決する。

    ``X-Forwarded-For`` を信頼するのは ``request.client.host`` が
    ``FL_TRUSTED_PROXIES`` に登録されている場合のみ (NFR-S-17、Major-T12-6)。
    """
    client = request.client
    fallback_ip = client.host if client and client.host else "0.0.0.0"  # noqa: S104
    trusted = _trusted_proxies()
    if not trusted or fallback_ip not in trusted:
        return fallback_ip
    xff = request.headers.get("x-forwarded-for")
    if not xff:
        return fallback_ip
    # 先頭 (left-most) を「外部の元クライアント」とみなす
    first = xff.split(",")[0].strip()
    return first or fallback_ip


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
        # ヘルスチェック / 静的アセットは rate limit 対象外 (R2-M-6 / NFR-O-05)。
        if _should_skip(request.url.path):
            return await call_next(request)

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
        ip_key = _resolve_client_ip(request)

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
