"""Web UI レイヤ (T13 Phase 7)。

Jinja2 + HTMX による server-side rendered UI。

公開 API:
    - :func:`setup_web`: FastAPI app へ templates / static / web router を結線。
    - :data:`STATIC_URL_PREFIX`: ``/static`` 配信パス。
    - :data:`TEMPLATE_CACHE_TTL_SEC`: テンプレキャッシュ TTL (秒)。
    - :data:`DEFAULT_PAGE_SIZE`: pagination 既定ページサイズ。
"""

from __future__ import annotations

from feature_locator.web.templating import (
    DEFAULT_PAGE_SIZE,
    STATIC_URL_PREFIX,
    TEMPLATE_CACHE_TTL_SEC,
    get_templates,
    setup_web,
)

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "STATIC_URL_PREFIX",
    "TEMPLATE_CACHE_TTL_SEC",
    "get_templates",
    "setup_web",
]
