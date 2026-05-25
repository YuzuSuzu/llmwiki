"""MetricsTimingMiddleware テスト (T24-BL / TR-DB-10)。

検証:
1. /health 等の通常パスでメトリクスが記録される
2. /metrics 自身は除外される (循環防止)
3. status_code がメトリクスに反映される
4. 例外発生時も 5xx として記録される
5. route テンプレート抽出が機能する
"""

from __future__ import annotations

import re

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from feature_locator.api.middleware.metrics_timing_middleware import (
    MetricsTimingMiddleware,
    _is_excluded,
)
from feature_locator.observability.metrics import REGISTRY, render_latest


def _build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(MetricsTimingMiddleware)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics() -> dict:
        return {"fake": "metrics"}

    @app.get("/users/{user_id}")
    def get_user(user_id: int) -> dict:
        return {"user_id": user_id}

    @app.get("/boom")
    def boom() -> None:
        raise HTTPException(status_code=500, detail="boom")

    return app


def _scrape() -> str:
    payload, _ = render_latest()
    return payload.decode("utf-8")


def test_health_request_records_metric() -> None:
    """/health リクエストで Histogram と Counter が記録される。"""
    client = TestClient(_build_app())
    resp = client.get("/health")
    assert resp.status_code == 200

    text = _scrape()
    # _count はリクエスト回数、_sum は累積時間
    assert 'fl_http_requests_total{method="GET",route="/health",status_class="2xx"}' in text


def test_metrics_path_is_excluded() -> None:
    """/metrics 自身は計測対象外 (循環防止)。"""
    client = TestClient(_build_app())
    # /metrics のリクエスト回数を before/after で比較
    text_before = _scrape()
    before_count = sum(
        1 for line in text_before.splitlines()
        if 'route="/metrics"' in line and "fl_http_requests_total" in line
    )

    client.get("/metrics")
    client.get("/metrics")

    text_after = _scrape()
    after_count = sum(
        1 for line in text_after.splitlines()
        if 'route="/metrics"' in line and "fl_http_requests_total" in line
    )

    assert before_count == after_count, "/metrics は計測されない"


def test_status_class_is_recorded() -> None:
    """5xx 例外時も status_class=5xx として記録される。"""
    client = TestClient(_build_app())
    resp = client.get("/boom")
    assert resp.status_code == 500

    text = _scrape()
    assert 'status_class="5xx"' in text


def test_route_template_used_not_raw_url() -> None:
    """/users/{user_id} の実 URL ではテンプレートが記録される (cardinality 制御)。"""
    client = TestClient(_build_app())
    client.get("/users/123")
    client.get("/users/456")

    text = _scrape()
    # route=/users/{user_id} が記録され、/users/123 や /users/456 は出現しない
    assert "/users/{user_id}" in text
    # 実 ID を含む URL がラベル値に出ていないこと
    assert not re.search(r'route="/users/123"', text)
    assert not re.search(r'route="/users/456"', text)


def test_is_excluded_helper() -> None:
    """_is_excluded ヘルパが /metrics 系を正しく弾く。"""
    assert _is_excluded("/metrics")
    assert _is_excluded("/metrics/foo")
    assert not _is_excluded("/health")
    assert not _is_excluded("/metricsx")  # 完全一致 + 直後 / でない場合は除外しない


def test_histogram_bucket_labels_present() -> None:
    """Histogram の bucket が exposition format に含まれる。"""
    client = TestClient(_build_app())
    client.get("/health")
    text = _scrape()
    # Histogram は _bucket / _count / _sum の 3 種類を export する
    assert "fl_http_request_duration_seconds_bucket" in text
    assert "fl_http_request_duration_seconds_count" in text
    assert "fl_http_request_duration_seconds_sum" in text
