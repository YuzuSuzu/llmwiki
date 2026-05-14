"""認証 handler (T12 Phase 6) のユニットテスト。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from feature_locator.api.deps import AppContainer


def _create_user(container: AppContainer, *, username: str, password: str, is_admin: bool = False) -> int:
    """テスト用にユーザを作成する。"""
    result = container.user_admin_service.add_user(
        username,
        password=password,
        display_name=username,
        is_admin=is_admin,
        sid=f"S-1-5-21-FAKE-{username.upper()}",
    )
    return result.user_id


def test_health_returns_ok(api_client: TestClient) -> None:
    """/health は認証なしで 200。"""
    resp = api_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


def test_login_success_and_logout(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """非 admin の login → logout が成功する。"""
    _create_user(api_container, username="alice", password="StrongPw!23")

    resp = api_client.post(
        "/auth/login",
        json={"username": "alice", "password": "StrongPw!23"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["session"]["username"] == "alice"
    assert payload["token"]
    assert payload["csrf_token"]

    # Cookie に <session_id>.<token> が設定されたはず
    cookies = resp.cookies
    assert "fl_session" in cookies

    # logout (CSRF ヘッダ必須)
    csrf = payload["csrf_token"]
    logout_resp = api_client.post(
        "/auth/logout",
        headers={"X-CSRF-Token": csrf},
    )
    assert logout_resp.status_code == 200, logout_resp.text
    assert logout_resp.json()["ok"] is True


def test_login_failure_returns_401(api_client: TestClient, api_container: AppContainer) -> None:
    """不正なパスワードは 401。"""
    _create_user(api_container, username="bob", password="StrongPw!23")
    resp = api_client.post(
        "/auth/login",
        json={"username": "bob", "password": "wrong"},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"


def test_login_validation_error(api_client: TestClient) -> None:
    """空 body は 422 (Pydantic validation)。"""
    resp = api_client.post("/auth/login", json={})
    assert resp.status_code == 422


def test_protected_endpoint_requires_session(api_client: TestClient) -> None:
    """認証なしで保護リソースを叩くと 401。"""
    resp = api_client.get("/search-feature", params={"query": "x"})
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"
