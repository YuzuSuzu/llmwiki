"""Jinja2 テンプレート設定と StaticFiles マウント (T13 Phase 7)。

責務:
    - ``Jinja2Templates`` の構築と app への登録 (``app.state.templates``)。
    - ``/static/*`` への ``StaticFiles`` マウント。
    - HTML mode 判定ユーティリティ (``Accept: text/html``)。

設計方針:
    - 既存 API ハンドラ (T12) と独立。``api.app.create_app`` から
      ``setup_web(app)`` を 1 回呼ぶだけで Web UI が有効化される。
    - DI コンテナ (``AppContainer``) は handlers 側で ``Depends(get_*)``
      経由で取得するため、ここでは触らない。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Final

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

logger = logging.getLogger(__name__)

#: HTML response に付与する共通セキュリティヘッダ (Major-T13-5)。
#:
#: H-7 (T17): Tailwind PostCSS build に切替えたため、CDN
#: (``cdn.tailwindcss.com`` / ``unpkg.com`` / ``fonts.googleapis.com``)
#: は CSP から完全に外す。``script-src 'self'`` を厳格化し、
#: ``style-src 'unsafe-inline'`` のみ a11y focus ring 等の最小限の
#: インラインスタイル対応で残置 (Tailwind 生成 CSS は外部ファイル)。
HTML_SECURITY_HEADERS: Final[dict[str, str]] = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self' data:; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    ),
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """HTML response に CSP / X-Frame-Options 等を付与する middleware。"""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """HTML response を判定し共通ヘッダを set する (副作用最小)。"""
        response = await call_next(request)
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type.lower():
            for name, value in HTML_SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
        return response


#: 静的ファイル URL prefix (マジックナンバー定数化)。
STATIC_URL_PREFIX: Final[str] = "/static"

#: テンプレキャッシュ TTL (秒)。Jinja2 内部の auto_reload 制御。
TEMPLATE_CACHE_TTL_SEC: Final[int] = 60

#: pagination 既定ページサイズ (NFR-P-04 と整合)。
DEFAULT_PAGE_SIZE: Final[int] = 20

#: テンプレディレクトリ (本パッケージ配下)。
_TEMPLATE_DIR: Final[Path] = Path(__file__).parent / "templates"

#: 静的アセットディレクトリ (本パッケージ配下)。
_STATIC_DIR: Final[Path] = Path(__file__).parent / "static"


def _build_templates() -> Jinja2Templates:
    """``Jinja2Templates`` を構築する。

    Returns:
        ``autoescape`` 既定 (XSS 防止)、HTML/XML/Jinja に対し有効。

    Notes:
        starlette の ``Jinja2Templates`` は内部で ``select_autoescape`` を
        ``["html", "htm", "xml"]`` で有効化する。``.j2`` 拡張子も
        ``autoescape`` 対象になる (file_extensions に依存しない)。
    """
    if not _TEMPLATE_DIR.exists():
        raise RuntimeError(f"templates directory is missing: {_TEMPLATE_DIR.as_posix()}")
    templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))
    templates.env.globals["STATIC_URL_PREFIX"] = STATIC_URL_PREFIX
    templates.env.globals["DEFAULT_PAGE_SIZE"] = DEFAULT_PAGE_SIZE
    return templates


def get_templates(request: Request) -> Jinja2Templates:
    """``request.app.state.templates`` から ``Jinja2Templates`` を取得。

    Raises:
        RuntimeError: ``setup_web`` が呼ばれていない場合。
    """
    templates = getattr(request.app.state, "templates", None)
    if templates is None:
        raise RuntimeError("Jinja2Templates is not initialized; call setup_web(app)")
    return templates


def setup_web(app: FastAPI) -> None:
    """FastAPI app に Web UI を組み込む。

    1. ``Jinja2Templates`` を構築し ``app.state.templates`` に格納。
    2. ``/static/*`` を ``StaticFiles`` でマウント。
    3. Web router (``feature_locator.api.handlers.web``) を登録。

    Args:
        app: 対象 FastAPI インスタンス。

    Notes:
        - 既存の API router 群と共存する。HTML を返す UI ルート (`/login`,
          `/search` 等) と JSON 返す API ルート (`/search-feature` 等) は
          パスが衝突しないように設計済。
        - StaticFiles マウントは一度だけ行う。冪等性は app 構築時に保証。
    """
    if getattr(app.state, "templates", None) is None:
        app.state.templates = _build_templates()
        logger.info(
            "templates initialized",
            extra={"directory": _TEMPLATE_DIR.as_posix()},
        )

    if _STATIC_DIR.exists():
        app.mount(
            STATIC_URL_PREFIX,
            StaticFiles(directory=str(_STATIC_DIR)),
            name="static",
        )
        logger.info(
            "static files mounted",
            extra={
                "prefix": STATIC_URL_PREFIX,
                "directory": _STATIC_DIR.as_posix(),
            },
        )
    else:
        logger.warning(
            "static directory is missing (skipping mount)",
            extra={"directory": _STATIC_DIR.as_posix()},
        )

    # 遅延 import で循環を避ける (handlers.web は templating に依存する)。
    from feature_locator.api.handlers import web as web_handler

    app.include_router(web_handler.router)

    # HTML response 用セキュリティヘッダを最外側 middleware として追加
    # (Major-T13-5 CSP / X-Frame-Options / X-Content-Type-Options)。
    # add_middleware は逆順で適用されるため、setup_web は create_app の
    # ``add_middleware`` 群より後に呼ばれること (これは現状の app.py で担保)。
    if not getattr(app.state, "_security_headers_added", False):
        app.add_middleware(SecurityHeadersMiddleware)
        app.state._security_headers_added = True


def wants_html(request: Request) -> bool:
    """リクエストが HTML を希望しているか判定する。

    ``Accept: text/html`` を含むかで判定。XHR / API 呼び出しでは
    ``application/json`` が優先される想定。
    """
    accept = request.headers.get("accept", "")
    return "text/html" in accept.lower()


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "STATIC_URL_PREFIX",
    "TEMPLATE_CACHE_TTL_SEC",
    "get_templates",
    "setup_web",
    "wants_html",
]
