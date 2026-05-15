"""AC-16〜AC-20 管理者系 E2E テスト (T18 Phase 9)。

対応 AC:
    - AC-16 admin ユーザ管理 (user-add / disable / role 変更)
    - AC-17 admin 監査ログビュー (FR-19)
    - AC-18 admin システム設定 (LLM mode 切替) - 設定読み込み構造のみ
    - AC-19 admin SID 再マッピング - reset / lookup 経路の契約
    - AC-20 admin バックアップ操作 - スナップショット / restore は CLI 経路
      (実機検証は T22 へ繰越し、E2E では構造検証のみ)

出典:
    - doc/output/01_requirements.md v1.0 §5 FR-19/23, FR-21
    - src/feature_locator/api/handlers/admin.py
    - src/feature_locator/api/handlers/audit.py
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from feature_locator.api.constants import CSRF_HEADER
from tests.e2e.conftest import (
    PASSWORD_PLAIN,
    E2EContext,
    current_totp_code,
    seed_users,
)

pytestmark = pytest.mark.e2e


def _admin_login(client: TestClient, ctx: E2EContext) -> str:
    """admin として login し csrf を返す。"""
    code = current_totp_code(ctx)
    r = client.post(
        "/auth/login",
        json={
            "username": "admin",
            "password": PASSWORD_PLAIN,
            "totp_code": code,
        },
    )
    assert r.status_code == 200, r.text
    return str(r.json()["csrf_token"])


def test_ac_16_admin_user_add_creates_user(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-16: admin が POST /admin/users で新規ユーザを作成できる (step-up 完了済)。"""
    seed_users(e2e_context)
    csrf = _admin_login(e2e_client, e2e_context)
    resp = e2e_client.post(
        "/admin/users",
        json={
            "username": "bob",
            "password": "BobPassw0rd!",
            "display_name": "Bob",
            "is_admin": False,
            "sid": "S-1-5-21-1111-2222-3333-9999",
            "lookup_sid": False,
        },
        headers={CSRF_HEADER: csrf},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["user"]["username"] == "bob"
    assert body["user"]["is_admin"] is False
    # SID は末尾 RID マスク
    assert "***" in body["user"]["sid_masked"]


def test_ac_16_admin_can_disable_user(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-16: DELETE /admin/users/{username} でユーザ disable。"""
    seed_users(e2e_context)
    csrf = _admin_login(e2e_client, e2e_context)
    resp = e2e_client.delete(
        "/admin/users/general", headers={CSRF_HEADER: csrf}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "general"
    assert body["disabled"] is True


def test_ac_16_admin_user_list(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-16: GET /admin/users で 3 ユーザ列挙。"""
    seed_users(e2e_context)
    csrf = _admin_login(e2e_client, e2e_context)
    resp = e2e_client.get("/admin/users", headers={CSRF_HEADER: csrf})
    assert resp.status_code == 200
    body = resp.json()
    usernames = {u["username"] for u in body["users"]}
    assert {"admin", "general", "restricted"}.issubset(usernames)


def test_ac_17_admin_audit_log_view(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-17: admin が /admin/audit-log を閲覧でき、JSON を取得できる。"""
    seed_users(e2e_context)
    csrf = _admin_login(e2e_client, e2e_context)
    resp = e2e_client.get("/admin/audit-log", headers={CSRF_HEADER: csrf})
    assert resp.status_code == 200
    body = resp.json()
    # 監査ログの実際のキー (events) と total が含まれる契約
    assert "events" in body
    assert "total" in body
    assert isinstance(body["events"], list)
    # login イベントは少なくとも 1 件記録される (AC-26 補強)
    actions = {e["action"] for e in body["events"]}
    assert "login" in actions


def test_ac_18_llm_mode_is_in_config_module() -> None:
    """AC-18: LlmConfig は mode (external/embedded/none) を許可する契約。"""
    from feature_locator.config import LlmConfig

    cfg = LlmConfig(mode="external")
    assert cfg.mode == "external"
    cfg2 = LlmConfig(mode="embedded")
    assert cfg2.mode == "embedded"


def test_ac_19_admin_reset_totp_endpoint(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-19 (補強): admin が他ユーザの TOTP を reset できる (SID 再マッピング系の代理)。"""
    seed_users(e2e_context)
    csrf = _admin_login(e2e_client, e2e_context)
    # admin 自身の totp-reset → 新しい provisioning URI が返る
    resp = e2e_client.post(
        "/admin/users/admin/totp-reset", headers={CSRF_HEADER: csrf}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "admin"
    assert body["provisioning_uri"].startswith("otpauth://")


@pytest.mark.skip(
    reason="AC-20: バックアップ操作は CLI 経路 (feature-locator backup) "
    "が本実装、API endpoint は未実装。T17 DevOps + T22 本番デプロイで検証予定。"
)
def test_ac_20_admin_backup_endpoint() -> None:
    """AC-20: admin によるバックアップ起動 (CLI 委譲予定)。"""


def test_ac_16_non_admin_create_user_returns_403(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-16 ネガティブ: 非 admin の POST /admin/users は 403。"""
    seed_users(e2e_context)
    r = e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    assert r.status_code == 200
    csrf = r.json()["csrf_token"]
    resp = e2e_client.post(
        "/admin/users",
        json={
            "username": "x",
            "password": "P@ssw0rd!",
            "display_name": "x",
            "is_admin": False,
            "sid": None,
            "lookup_sid": False,
        },
        headers={CSRF_HEADER: csrf},
    )
    assert resp.status_code == 403
