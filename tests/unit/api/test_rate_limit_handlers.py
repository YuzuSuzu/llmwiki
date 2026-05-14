"""``RateLimitMiddleware`` の handler / skip path テスト (R2-M-6 / NFR-O-05)。

``/health`` と ``/static/*`` は監視 / 静的アセットの高頻度アクセスに耐えるため、
rate limit middleware で early-return される仕様を担保する。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from feature_locator.api.middleware.rate_limit_middleware import (
    _RATE_LIMIT_SKIP_PATHS,
    RateLimitMiddleware,
    _should_skip,
)
from feature_locator.api.rate_limit import RateLimiter


class TestShouldSkip:
    """``_should_skip`` のパス判定ロジック単体テスト。"""

    def test_exact_match_skipped(self) -> None:
        assert _should_skip("/health") is True

    def test_prefix_match_skipped(self) -> None:
        assert _should_skip("/static/app.css") is True

    def test_normal_path_not_skipped(self) -> None:
        assert _should_skip("/search-feature") is False

    def test_partial_prefix_not_skipped(self) -> None:
        """``/healthy`` のような前方部分一致は skip しない。"""
        assert _should_skip("/healthy") is False
        assert _should_skip("/statichouse") is False

    def test_skip_paths_contains_health_and_static(self) -> None:
        """設定値の不変条件を担保 (リファクタ防止)。"""
        assert "/health" in _RATE_LIMIT_SKIP_PATHS
        assert "/static" in _RATE_LIMIT_SKIP_PATHS


def _build_zero_burst_app() -> FastAPI:
    """``burst=0`` で全リクエストが 429 になる minimal app を組む。"""
    app = FastAPI()

    class _Container:
        rate_limiter = RateLimiter(burst=0, refill_per_sec=0.0)

    app.state.container = _Container()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/health")
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/search-feature")
    async def _search() -> dict[str, str]:
        return {"hit": "fake"}

    return app


class TestRateLimitMiddlewareSkip:
    """middleware を経由した実 dispatch 観点。"""

    def test_health_is_not_rate_limited(self) -> None:
        """burst=0 でも ``/health`` は 200 が返る (skip 経路)。"""
        with TestClient(_build_zero_burst_app()) as client:
            for _ in range(5):
                response = client.get("/health")
                assert response.status_code == 200

    def test_non_skipped_path_is_rate_limited(self) -> None:
        """skip 対象外のパスは burst=0 で 429 になる (制御群)。"""
        with TestClient(_build_zero_burst_app()) as client:
            response = client.get("/search-feature")
            assert response.status_code == 429
