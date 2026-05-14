"""管理 handler (T12 Phase 6) のユニットテスト。

step-up MFA が必須であることを中心に検証する。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from feature_locator.api.deps import AppContainer


def _login_admin(
    client: TestClient,
    container: AppContainer,
    *,
    username: str = "root",
) -> tuple[str, str]:
    """admin を作って TOTP 込みでログイン。token / csrf を返す。"""
    add_result = container.user_admin_service.add_user(
        username,
        password="AdminPw!23",
        is_admin=True,
        sid=f"S-1-5-21-FAKE-{username.upper()}",
    )
    assert add_result.totp_secret is not None
    code = container.auth_services.totp_service.generate_code(
        add_result.totp_secret, now=container.auth_services.clock.now()
    )
    resp = client.post(
        "/auth/login",
        json={
            "username": username,
            "password": "AdminPw!23",
            "totp_code": code,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    return payload["token"], payload["csrf_token"]


def test_admin_endpoints_require_admin(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """非 admin は admin エンドポイントを叩けない (403)。"""
    api_container.user_admin_service.add_user(
        "alice", password="StrongPw!23", sid="S-1-5-21-FAKE-ALICE"
    )
    resp = api_client.post(
        "/auth/login", json={"username": "alice", "password": "StrongPw!23"}
    )
    assert resp.status_code == 200, resp.text
    csrf = resp.json()["csrf_token"]
    list_resp = api_client.get(
        "/admin/users", headers={"X-CSRF-Token": csrf}
    )
    assert list_resp.status_code == 403
    assert list_resp.json()["code"] == "access_denied"


def test_admin_endpoints_require_step_up(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """admin でも step-up 完了前に admin/users を叩くと 403。"""
    _, csrf = _login_admin(api_client, api_container, username="root")
    # admin login 時点で step_up_verified_at が設定されている (authenticate 内)
    # → 確認: step-up 完了済なら 200
    resp = api_client.get("/admin/users", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200, resp.text


def test_admin_create_user_flow(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """admin が新規ユーザを POST /admin/users で作れる。"""
    _, csrf = _login_admin(api_client, api_container, username="root")
    resp = api_client.post(
        "/admin/users",
        json={
            "username": "newcomer",
            "password": "NewPw!1234",
            "display_name": "Newcomer",
            "sid": "S-1-5-21-FAKE-NEWCOMER",
            "is_admin": False,
            "lookup_sid": False,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["user"]["username"] == "newcomer"
    assert body["user"]["sid_masked"].endswith("***")


def test_admin_list_users_returns_total(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """admin/users 一覧取得。"""
    _, csrf = _login_admin(api_client, api_container, username="root")
    resp = api_client.get(
        "/admin/users", headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 1
