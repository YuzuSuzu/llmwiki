"""サイドチャネル対策ヘルパ (T12 Phase 6 / NFR-S-17)。

応答時間を一定下限に揃えるためのダミー遅延 middleware。
本番では ``DUMMY_DELAY_MS`` を環境変数で調整できるようにする。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from feature_locator.api.constants import DUMMY_DELAY_MS

logger = logging.getLogger(__name__)


class DummyDelayMiddleware(BaseHTTPMiddleware):
    """応答時間を ``DUMMY_DELAY_MS`` 以上に揃える middleware。

    ``handler`` 実行時間が下限未満なら ``asyncio.sleep`` で延長する。
    上限は設けない (NFR-S-17 はタイミング情報の漏洩抑止が目的のため)。
    """

    def __init__(
        self, app: Any, *, min_delay_ms: int = DUMMY_DELAY_MS
    ) -> None:
        """初期化。"""
        super().__init__(app)
        if min_delay_ms < 0:
            raise ValueError("min_delay_ms must be >= 0")
        self._min_delay_sec = float(min_delay_ms) / 1000.0

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """応答時間に下限を設ける。"""
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        remaining = self._min_delay_sec - elapsed
        if remaining > 0:
            await asyncio.sleep(remaining)
        return response


__all__ = ["DummyDelayMiddleware"]
