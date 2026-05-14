"""HTML response の共通セキュリティヘッダ検証 (R2-m-1 / NFR-S-04)。

``SecurityHeadersMiddleware`` は HTML response にのみ
CSP / X-Frame-Options / X-Content-Type-Options 等を ``setdefault`` で付与する。
JSON 等の API レスポンスでは付与せず、副作用最小であることも確認する。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.testclient import TestClient

from feature_locator.web.templating import (
    HTML_SECURITY_HEADERS,
    SecurityHeadersMiddleware,
)


def _build_app() -> FastAPI:
    """HTML と JSON を返す minimal app に SecurityHeadersMiddleware を組む。"""
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/html")
    async def _html() -> HTMLResponse:
        return HTMLResponse("<html><body><h1>ok</h1></body></html>")

    @app.get("/json")
    async def _json() -> JSONResponse:
        return JSONResponse({"ok": True})

    return app


class TestHtmlSecurityHeaders:
    """HTML response に必須ヘッダが付与されること。"""

    def test_html_response_has_csp(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/html")
            assert response.status_code == 200
            assert "content-security-policy" in {
                k.lower() for k in response.headers
            }

    def test_html_response_has_frame_options_deny(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/html")
            assert response.headers.get("x-frame-options") == "DENY"

    def test_html_response_has_nosniff(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/html")
            assert response.headers.get("x-content-type-options") == "nosniff"

    def test_html_response_has_referrer_policy(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/html")
            assert response.headers.get("referrer-policy") == "no-referrer"

    def test_csp_includes_frame_ancestors_none(self) -> None:
        """clickjacking 多層防御として ``frame-ancestors 'none'`` を明示。"""
        with TestClient(_build_app()) as client:
            response = client.get("/html")
            csp = response.headers.get("content-security-policy", "")
            assert "frame-ancestors 'none'" in csp


class TestJsonResponseSkipped:
    """JSON レスポンスには HTML 用ヘッダが付与されない (副作用最小)。"""

    def test_json_response_has_no_csp(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/json")
            assert "content-security-policy" not in {
                k.lower() for k in response.headers
            }

    def test_json_response_has_no_frame_options(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/json")
            assert response.headers.get("x-frame-options") is None


class TestSecurityHeadersConstants:
    """``HTML_SECURITY_HEADERS`` 定数の不変条件。"""

    def test_required_keys_present(self) -> None:
        for key in (
            "X-Frame-Options",
            "X-Content-Type-Options",
            "Referrer-Policy",
            "Content-Security-Policy",
        ):
            assert key in HTML_SECURITY_HEADERS

    def test_x_frame_options_is_deny(self) -> None:
        assert HTML_SECURITY_HEADERS["X-Frame-Options"] == "DENY"

    def test_x_content_type_options_is_nosniff(self) -> None:
        assert HTML_SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"
