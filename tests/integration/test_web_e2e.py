"""Web UI E2E 統合テスト (T13 Phase 7)。

シナリオ:
    1. Alembic upgrade 済の DB に admin ユーザを add_user で作成
    2. POST /login (form) → cookie 取得 → 302 /search
    3. GET /search で結果ページが見える
    4. GET /ui/admin/users で step-up MFA 警告
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from feature_locator.api.app import create_app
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
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(project_root / "src/feature_locator/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def e2e_setup(tmp_path: Path, project_root: Path):
    """E2E 用の Container + 作成済 user (username + plain password) を返す。"""
    db = tmp_path / "web_e2e.db"
    _apply_migrations(db, project_root)

    engine = create_app_engine(str(db))
    fast_hasher = Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)
    auth_services = build_auth_services(engine, password_hasher=fast_hasher)
    acl_services = build_acl_services(engine, provider=FakeAclProvider())
    audit_services = build_audit_services(engine)
    user_admin = UserAdminService(
        engine=engine,
        password_hasher=fast_hasher,
        totp_service=auth_services.totp_service,
        sid_resolver=None,
    )

    # 非 admin の一般ユーザを作成 (TOTP 不要)
    plain_password = "TestPassw0rd!"
    user_admin.add_user(
        "alice",
        password=plain_password,
        display_name="Alice T",
        is_admin=False,
        sid="S-1-5-21-111-222-333-1001",
    )

    impact = impact_service_from_db_path(str(db), acl_query_service=acl_services.query_service)
    search = search_service_from_db_path(str(db))
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    container = AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(db),
    )
    return container, "alice", plain_password


@pytest.fixture
def e2e_client(e2e_setup) -> Iterator[TestClient]:
    container, _, _ = e2e_setup
    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app, follow_redirects=False) as client:
        yield client


def test_end_to_end_login_search_flow(e2e_setup, e2e_client: TestClient) -> None:
    """POST /login → 302 /search → GET /search 200 HTML。"""
    _, username, password = e2e_setup
    # 1. ログインフォーム表示
    r1 = e2e_client.get("/login")
    assert r1.status_code == 200

    # 2. POST /login (form encoded)
    r2 = e2e_client.post(
        "/login",
        data={
            "username": username,
            "password": password,
            "totp_code": "",
            "next": "/search",
        },
    )
    assert r2.status_code == 302
    assert r2.headers["location"] == "/search"
    set_cookie = r2.headers.get("set-cookie", "")
    assert "fl_session=" in set_cookie

    # 3. GET /search (cookie あり) → 200 HTML
    r3 = e2e_client.get("/search?q=test")
    assert r3.status_code == 200
    assert "text/html" in r3.headers.get("content-type", "")
    assert "<h1" in r3.text
    assert 'lang="ja"' in r3.text


def test_end_to_end_anonymous_search_redirects(e2e_client: TestClient) -> None:
    """未認証で /search に到達すると /login へ 302 redirect。"""
    resp = e2e_client.get("/search?q=anything")
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login")


def test_admin_users_non_admin_returns_403(e2e_setup, e2e_client: TestClient) -> None:
    """非 admin が /ui/admin/users にアクセスすると 403 を返す。"""
    _, username, password = e2e_setup
    # ログイン → cookie 取得
    r = e2e_client.post(
        "/login",
        data={
            "username": username,
            "password": password,
            "totp_code": "",
            "next": "/ui/admin/users",
        },
    )
    assert r.status_code == 302

    # 非 admin で /ui/admin/users
    r2 = e2e_client.get("/ui/admin/users")
    assert r2.status_code == 403
    assert "管理者ロール" in r2.text


def test_static_assets_are_public(e2e_client: TestClient) -> None:
    """``/static/*`` は認証なしで配信される。"""
    r = e2e_client.get("/static/js/app.js")
    assert r.status_code == 200
    assert "javascript" in r.headers.get("content-type", "").lower()
