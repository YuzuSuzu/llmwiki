"""HTTP リクエスト所要時間を Prometheus Histogram に記録する middleware (T24-BL / TR-DB-10)。

各 API ハンドラのレイテンシ (p50/p95/p99) を ``fl_http_request_duration_seconds``
として観測可能にする。SLO 監視 (例: /search の p95 < 500ms) のデータ源。

設計判断:

- **route テンプレートを label に使う** (実 URL 直書き禁止)。
  cardinality 爆発回避のため、``/search`` `/health` のような **path テンプレート**
  をラベル値に使う。``/users/123`` `/users/456` を分けると label 値が爆発する。
  FastAPI は ``request.scope["route"].path`` で route テンプレートを取得できる。
- **status_class** (``2xx``/``4xx``/``5xx``) でクラス化、status_code 直値は使わない。
- **/metrics 自体は除外**: Prometheus が自分自身を scrape するときに循環するため。
- **TimeoutError / 例外時** も記録 (``5xx`` 扱い)、観測の漏れを防ぐ。

参照:
- ``src/feature_locator/observability/metrics.py`` (Histogram 定義)
- ``doc/runbooks/observability_dashboard.md`` (TR-DB-10)
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from feature_locator.observability.metrics import observe_http_request

logger = logging.getLogger(__name__)


#: メトリクス対象から除外するパス (前方一致)。
#: ``/metrics`` 自身を計測すると循環するため除外。
_EXCLUDED_PATHS: tuple[str, ...] = ("/metrics",)


def _is_excluded(path: str) -> bool:
    """計測対象外パスかを判定 (前方一致)。"""
    return any(path == p or path.startswith(p + "/") for p in _EXCLUDED_PATHS)


def _route_template(request: Request) -> str:
    """FastAPI から route テンプレートを取得、無ければ実 path にフォールバック。

    fallback 時は cardinality 爆発を避けるため ``<unmatched>`` を返す方が安全だが、
    開発時の追跡性を優先して path 末尾の動的部分のみ ``{...}`` で簡略化する。
    """
    route = request.scope.get("route")
    if route is not None and hasattr(route, "path"):
        return str(route.path)
    # ルーティング解決前 (404 等) は実 path を返すが、cardinality 制御として
    # 数字を含む部分は :id_like に置換する簡易正規化
    import re
    path = request.url.path
    return re.sub(r"/\d+", "/{id}", path)


class MetricsTimingMiddleware(BaseHTTPMiddleware):
    """HTTP リクエストのレイテンシと回数を記録する middleware。

    middleware スタックの **最外側に近い位置** に配置する想定 (他の middleware の
    所要時間も含めて計測したいため)。観測自体は best-effort で、例外時もメトリクス
    記録は完遂してから re-raise する。
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if _is_excluded(request.url.path):
            return await call_next(request)

        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        except Exception:
            # 例外時も 5xx として記録してから re-raise
            status_code = 500
            raise
        finally:
            duration = time.perf_counter() - start
            try:
                observe_http_request(
                    route=_route_template(request),
                    method=request.method,
                    status_code=status_code,
                    duration_sec=duration,
                )
            except Exception:
                # メトリクス記録失敗で本体応答は壊さない
                logger.exception(
                    "metrics_timing: observe failed",
                    extra={"event": "metrics_timing.observe_failed"},
                )


__all__ = ["MetricsTimingMiddleware", "_route_template", "_is_excluded"]
