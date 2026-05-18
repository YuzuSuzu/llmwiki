"""ACL middleware (T12 Phase 6 / NFR-S-10)。

認証済 session.user.sid から ``AclQueryService.get_visible_file_ids`` を
遅延評価で取得し、``request.state.visible_file_ids`` に attach する。

Lazy:
    middleware 段階では「セッションだけ」を見て、実体はハンドラ側で
    必要なときだけ ``ensure_visible_file_ids`` を呼ぶ設計とする。
    全リクエストで全可視 ID を計算すると重いので、本 middleware は
    helper を ``request.state`` に詰めるのみ。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)


class AclMiddleware(BaseHTTPMiddleware):
    """ACL クエリ用 helper を attach する middleware。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """request.state.visible_file_ids loader を attach する。"""
        request.state.visible_file_ids_cache = None
        request.state.acl_query_service = None
        container = getattr(request.app.state, "container", None)
        if container is not None:
            request.state.acl_query_service = container.acl_services.query_service
        return await call_next(request)


async def ensure_visible_file_ids(request: Request) -> set[int] | None:
    """必要時に可視 file_id を解決する helper (ハンドラから直接呼ぶ)。

    Returns:
        visible file_id 集合。session 無し / sid 未マップなら ``None``。
        T24-AG: ``config.auth.acl_enforce=False`` の場合も ``None`` を返し
        全件可視扱いにする (開発機で acl-sync 未実行でも検索結果を返す)。
    """
    # T24-AG: ACL 強制 OFF (config.auth.acl_enforce=False) なら早期 None。
    # container が無いテストでは default True で従来動作維持。
    container = getattr(request.app.state, "container", None)
    if container is not None and not getattr(container, "acl_enforce", True):
        return None
    session = getattr(request.state, "session", None)
    if session is None or session.user.sid is None:
        return None
    cached = getattr(request.state, "visible_file_ids_cache", None)
    if cached is not None:
        return cached
    query_service = getattr(request.state, "acl_query_service", None)
    if query_service is None:
        return None
    visible = await query_service.get_visible_file_ids(session.user.sid)
    request.state.visible_file_ids_cache = visible
    return visible


__all__ = ["AclMiddleware", "ensure_visible_file_ids"]
