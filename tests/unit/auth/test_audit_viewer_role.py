"""audit_viewer ロール (T22-B / R2-N-3) の単体テスト。

責務:
- ``UserRole`` Enum + ``User.can_view_audit`` プロパティ。
- ``UserAdminService.add_user`` の ``role`` パラメータ整合性。
- ``require_audit_role`` / ``require_step_up_for_audit`` の認可。
- Web UI (`/ui/admin/audit-log`) の admin / audit_viewer / general 振り分け。
- 管理 API (`POST /admin/users`) は audit_viewer で 403。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from feature_locator.api.app import create_app
from feature_locator.api.constants import SESSION_COOKIE_NAME
from feature_locator.api.deps import AppContainer
from feature_locator.api.rate_limit import RateLimiter
from feature_locator.application.acl_service import build_acl_services
from feature_locator.application.admin.auth_services import build_auth_services
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.application.audit_service import build_audit_services
from feature_locator.application.impact_service import impact_service_from_db_path
from feature_locator.application.search.search_service import (
    search_service_from_db_path,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.models.auth import UserRole
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider

# ----------------------------------------------------------------------
# Fixtures (api / web 両方で使える単一 TestClient)
# ----------------------------------------------------------------------


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """テスト用 DB に Alembic upgrade を適用。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def container(tmp_path: Path, project_root: Path) -> AppContainer:
    """T22-B テスト用 AppContainer。"""
    db = tmp_path / "audit_viewer_role.db"
    _apply_migrations(db, project_root)
    engine = create_app_engine(str(db))
    fast = Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)
    auth_services = build_auth_services(engine, password_hasher=fast)
    acl_services = build_acl_services(engine, provider=FakeAclProvider())
    audit_services = build_audit_services(engine)
    user_admin = UserAdminService(
        engine=engine,
        password_hasher=fast,
        totp_service=auth_services.totp_service,
        sid_resolver=None,
    )
    impact = impact_service_from_db_path(
        str(db), acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(str(db))
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(db),
    )


@pytest.fixture
def client(container: AppContainer) -> Iterator[TestClient]:
    """``TestClient`` (follow_redirects=False で 302 観測可能)。"""
    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app, follow_redirects=False) as c:
        yield c


def _seed_users(container: AppContainer) -> None:
    """admin / audit_viewer / general 各 1 名作成。"""
    container.user_admin_service.add_user(
        "root",
        password="AdminPw!23",
        is_admin=True,
        sid="S-1-5-21-FAKE-ROOT",
    )
    container.user_admin_service.add_user(
        "ciso",
        password="AuditPw!23",
        is_admin=False,
        sid="S-1-5-21-FAKE-CISO",
        role=UserRole.AUDIT_VIEWER,
    )
    container.user_admin_service.add_user(
        "alice",
        password="GeneralPw!23",
        is_admin=False,
        sid="S-1-5-21-FAKE-ALICE",
    )


def _web_login(
    client: TestClient,
    container: AppContainer,
    *,
    username: str,
    password: str,
    totp_code: str = "",
) -> None:
    """Web フォーム経由でログインし、TestClient に Cookie を保存する。"""
    code = totp_code
    if username == "root" and not code:
        # admin は TOTP 必須。secret を再取得できないため
        # add_user 時に返却された secret を使うか、TOTP service から計算する。
        # ここでは container 経由で users.role を確認しつつ、root の TOTP は別経路で発行する。
        raise RuntimeError("admin login requires explicit totp_code")
    resp = client.post(
        "/login",
        data={
            "username": username,
            "password": password,
            "totp_code": code,
            "next": "/search",
        },
    )
    assert resp.status_code == 302, resp.text
    assert SESSION_COOKIE_NAME in {c.name for c in client.cookies.jar}


# ----------------------------------------------------------------------
# Domain unit: UserRole / can_view_audit
# ----------------------------------------------------------------------


def test_user_role_enum_values_match_migration() -> None:
    """``UserRole`` の値が migration 0003 CHECK 制約と一致する。"""
    assert {r.value for r in UserRole} == {"admin", "audit_viewer", "general"}


def test_can_view_audit_property_for_each_role(
    container: AppContainer,
) -> None:
    """can_view_audit は admin と audit_viewer で True、general は False。"""
    _seed_users(container)
    by_name = {u.username: u for u in container.user_admin_service.list_users()}
    admin = by_name["root"]
    audit_viewer = by_name["ciso"]
    general = by_name["alice"]
    assert admin.can_view_audit is True
    assert audit_viewer.can_view_audit is True
    assert audit_viewer.role == UserRole.AUDIT_VIEWER
    assert audit_viewer.is_admin is False
    assert general.can_view_audit is False
    assert general.role == UserRole.GENERAL


# ----------------------------------------------------------------------
# Service: add_user の role 整合性
# ----------------------------------------------------------------------


def test_add_user_rejects_audit_viewer_with_admin(
    container: AppContainer,
) -> None:
    """is_admin=True + role=audit_viewer は ValueError。"""
    with pytest.raises(ValueError, match="audit_viewer cannot be admin"):
        container.user_admin_service.add_user(
            "bad1",
            password="Pw!23pass",
            is_admin=True,
            role=UserRole.AUDIT_VIEWER,
            sid="S-1-5-21-FAKE-BAD1",
        )


def test_add_user_rejects_admin_role_without_is_admin(
    container: AppContainer,
) -> None:
    """role='admin' + is_admin=False は ValueError (TOTP 必須整合)。"""
    with pytest.raises(ValueError, match="TOTP"):
        container.user_admin_service.add_user(
            "bad2",
            password="Pw!23pass",
            is_admin=False,
            role="admin",
            sid="S-1-5-21-FAKE-BAD2",
        )


def test_add_user_accepts_audit_viewer_without_admin(
    container: AppContainer,
) -> None:
    """role=audit_viewer + is_admin=False は許容 (TOTP は任意)。"""
    result = container.user_admin_service.add_user(
        "audit1",
        password="Pw!23pass",
        is_admin=False,
        role=UserRole.AUDIT_VIEWER,
        sid="S-1-5-21-FAKE-AUDIT1",
    )
    assert result.user.role == UserRole.AUDIT_VIEWER
    assert result.user.is_admin is False
    # audit_viewer は TOTP secret なし
    assert result.totp_secret is None


# ----------------------------------------------------------------------
# Web UI: GET /ui/admin/audit-log
# ----------------------------------------------------------------------


def test_audit_viewer_can_access_admin_audit_log_page(
    client: TestClient, container: AppContainer
) -> None:
    """audit_viewer は GET /ui/admin/audit-log で 200 OK を取得できる (T22-B)。"""
    _seed_users(container)
    _web_login(client, container, username="ciso", password="AuditPw!23")

    resp = client.get("/ui/admin/audit-log")
    assert resp.status_code == 200, resp.text
    body = resp.text
    # h1 (監査ログ) が描画されていること
    assert "監査ログ" in body or "audit" in body.lower()


def test_audit_viewer_is_forbidden_for_admin_users_page(
    client: TestClient, container: AppContainer
) -> None:
    """audit_viewer は GET /ui/admin/users で 403 Forbidden (書込権限なし)。"""
    _seed_users(container)
    _web_login(client, container, username="ciso", password="AuditPw!23")

    resp = client.get("/ui/admin/users")
    assert resp.status_code == 403, resp.text
    # 既存メッセージ「管理者ロール...」が表示される
    assert "管理者" in resp.text or "admin" in resp.text.lower()


def test_general_user_cannot_access_admin_audit_log_page(
    client: TestClient, container: AppContainer
) -> None:
    """general ロールは GET /ui/admin/audit-log で 403 Forbidden。"""
    _seed_users(container)
    _web_login(client, container, username="alice", password="GeneralPw!23")

    resp = client.get("/ui/admin/audit-log")
    assert resp.status_code == 403, resp.text


# ----------------------------------------------------------------------
# API: POST /admin/users (audit_viewer は禁止)
# ----------------------------------------------------------------------


def test_audit_viewer_cannot_post_admin_users(
    client: TestClient, container: AppContainer
) -> None:
    """audit_viewer は POST /admin/users で 403 Forbidden (書込禁止)。"""
    _seed_users(container)
    # audit_viewer は通常ログイン (TOTP 不要)
    resp = client.post(
        "/auth/login",
        json={"username": "ciso", "password": "AuditPw!23"},
    )
    assert resp.status_code == 200, resp.text
    csrf = resp.json()["csrf_token"]

    # POST /admin/users は require_step_up (admin 必須) のため audit_viewer は 403
    create_resp = client.post(
        "/admin/users",
        json={
            "username": "ghost",
            "password": "Pw!23pass",
            "display_name": "Ghost",
            "sid": "S-1-5-21-FAKE-GHOST",
            "is_admin": False,
            "lookup_sid": False,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert create_resp.status_code == 403, create_resp.text
    body = create_resp.json()
    assert body["code"] == "access_denied"


# ----------------------------------------------------------------------
# Sidenav: audit_viewer は admin メニューを「Audit log のみ」表示
# ----------------------------------------------------------------------


def test_sidenav_for_audit_viewer_shows_only_audit_log_link(
    client: TestClient, container: AppContainer
) -> None:
    """audit_viewer の sidenav は Audit log リンクのみ (ユーザ管理は非表示)。"""
    _seed_users(container)
    _web_login(client, container, username="ciso", password="AuditPw!23")

    # /search は audit_viewer も閲覧可。sidenav は全画面共通テンプレ。
    resp = client.get("/search")
    assert resp.status_code == 200, resp.text
    body = resp.text
    # audit_viewer 専用リンクが存在
    assert "/ui/admin/audit-log" in body, body
    # ユーザ管理リンクは出ない (sidenav 上)
    # (audit_viewer は /ui/admin/users を sidenav に持たない)
    assert "/ui/admin/users" not in body
