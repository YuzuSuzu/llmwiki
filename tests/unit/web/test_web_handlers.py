"""Web handler 経由のエンドツーエンドテスト (TestClient、T13 Phase 7)。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from feature_locator.api.constants import SESSION_COOKIE_NAME


def test_root_redirects_to_login_when_anonymous(web_client: TestClient) -> None:
    """``/`` は未認証時に /login へ redirect する。"""
    resp = web_client.get("/")
    assert resp.status_code == 302
    assert resp.headers["location"] == "/login"


def test_login_get_returns_200_html(web_client: TestClient) -> None:
    """GET /login は 200 HTML を返す (a11y: lang=ja, h1)。"""
    resp = web_client.get("/login")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    body = resp.text
    assert 'lang="ja"' in body
    assert "<h1" in body
    assert "サインイン" in body or "Sign in" in body


def test_search_without_session_redirects_to_login(web_client: TestClient) -> None:
    """未認証の /search は /login へ redirect。"""
    resp = web_client.get("/search")
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login")


def test_login_post_with_invalid_creds_shows_error(web_client: TestClient) -> None:
    """誤った credentials で POST /login は 401 + フォーム再表示。"""
    resp = web_client.post(
        "/login",
        data={
            "username": "nobody",
            "password": "wrong",
            "totp_code": "",
            "next": "/search",
        },
    )
    assert resp.status_code == 401
    assert "text/html" in resp.headers.get("content-type", "")
    assert "正しくありません" in resp.text


def test_admin_users_anonymous_redirects(web_client: TestClient) -> None:
    """未認証で /ui/admin/users は /login へ redirect。"""
    resp = web_client.get("/ui/admin/users")
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login")


def test_static_css_is_served(web_client: TestClient) -> None:
    """``/static/css/app.css`` が StaticFiles 経由で配信される。"""
    resp = web_client.get("/static/css/app.css")
    assert resp.status_code == 200
    assert "text/css" in resp.headers.get("content-type", "").lower()


def test_static_js_is_served(web_client: TestClient) -> None:
    """``/static/js/app.js`` が StaticFiles 経由で配信される。"""
    resp = web_client.get("/static/js/app.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers.get("content-type", "").lower()


def test_error_403_page_renders(web_client: TestClient) -> None:
    """403 エラーページが render できる (プレビュー用エンドポイント経由)。

    T18: AuditMiddleware の CHECK 制約違反 (action enum 外) を修正後の
    リグレッション。テンプレート文言と HTTP ステータスの両方を検証する。
    """
    resp = web_client.get("/_errors/403")
    assert resp.status_code == 403
    body = resp.text
    # テンプレート (pages/errors/403.html.j2) と HTTP reason の両方を検証
    assert "403" in body
    assert "アクセス拒否" in body


def test_logout_clears_cookie(web_client: TestClient) -> None:
    """/logout は cookie を delete して /login へ redirect する (未認証時も安全に)。"""
    resp = web_client.get("/logout")
    assert resp.status_code == 302
    assert resp.headers["location"] == "/login"
    # Set-Cookie で削除指示が出る
    set_cookie = resp.headers.get("set-cookie", "")
    assert SESSION_COOKIE_NAME in set_cookie
