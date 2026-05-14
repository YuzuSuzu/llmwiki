"""監査ログ middleware (T12 Phase 6 / NFR-S-13)。

全リクエスト完了時に ``AuditService.record_event`` を呼び、
``audit_log`` (hash chain) へ 1 行追加する。

設計:
    - 成功 (2xx/3xx) は ``allowed=True``、4xx 5xx は ``allowed=False``。
    - resource_type / resource_id は path から推測 (best-effort、
      不明時は None)。
    - 例外発生時は middleware 自身で握り潰す (audit 失敗で API 全体を
      落とさない、NFR-R-01)。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import sqlalchemy.exc
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)

#: 監査記録対象外 (ヘルスチェック等は除外)。
_AUDIT_SKIP_PATHS: tuple[str, ...] = ("/health",)


def _should_skip(path: str) -> bool:
    """audit を skip する path か。"""
    return any(path == p or path.startswith(p + "/") for p in _AUDIT_SKIP_PATHS)


class AuditMiddleware(BaseHTTPMiddleware):
    """レスポンス送信前に audit_log へ 1 行追記する middleware。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """call_next → audit 書込 (失敗しても応答は返す)。"""
        response = await call_next(request)
        path = request.url.path
        if _should_skip(path):
            return response

        container = getattr(request.app.state, "container", None)
        if container is None:
            return response

        try:
            session = getattr(request.state, "session", None)
            user_id = session.user.user_id if session else None
            action = f"{request.method.upper()} {path}"
            allowed = response.status_code < 400
            obo_flag = bool(getattr(request.state, "obo", False))
            metadata: dict[str, str] = {"status_code": str(response.status_code)}
            if obo_flag:
                metadata["obo"] = "1"
            container.audit_services.audit_service.record_event(
                action=action,
                user_id=user_id,
                resource_type=None,
                resource_id=None,
                allowed=allowed,
                query=None,
                metadata=metadata,
            )
        except (sqlalchemy.exc.SQLAlchemyError, RuntimeError, ValueError, LookupError):
            # 監査記録の失敗で API 応答を落とさない (NFR-R-01)。例外型を絞り、
            # 想定外の例外は再投擲して可視化する (Major-T12-3 緩和)。
            logger.exception("audit middleware write failed (non-fatal)")
        return response


__all__ = ["AuditMiddleware"]
