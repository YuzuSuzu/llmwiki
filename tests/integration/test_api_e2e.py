"""API 統合 E2E テスト (T12 Phase 6)。

シナリオ:
    1. Alembic upgrade で DB を作成
    2. user-add (admin) → admin login (TOTP)
    3. user-add (alice) + ACL grant
    4. alice で login → search-feature 確認
    5. logout → 401 検証
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import text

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

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic upgrade を適用 (cp932 回避)。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def integration_client(
    tmp_path: Path, project_root: Path
) -> Iterator[tuple[TestClient, AppContainer]]:
    """E2E 用 TestClient + container を返す。"""
    db_path = tmp_path / "api_e2e.db"
    _apply_migrations(db_path, project_root)

    engine = create_app_engine(str(db_path))
    fast_hasher = Argon2PasswordHasher(
        time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
    )
    auth_services = build_auth_services(engine, password_hasher=fast_hasher)
    acl_services = build_acl_services(engine, provider=FakeAclProvider())
    audit_services = build_audit_services(engine)
    user_admin = UserAdminService(
        engine=engine,
        password_hasher=fast_hasher,
        totp_service=auth_services.totp_service,
        sid_resolver=None,
    )
    impact = impact_service_from_db_path(
        str(db_path), acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(str(db_path))
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    container = AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(db_path),
    )

    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        yield client, container


def _seed_features(db_path: str, sid: str) -> None:
    """integration 用に最小 features / files / ACL を挿入する。"""
    engine = create_app_engine(db_path)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO folders (folder_id, folder_path, label) "
                "VALUES (1, '/tmp/e2e', 'e2e-root')"
            )
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO files (file_id, folder_id, source_path, "
                "file_name, extension, size_bytes, modified_at, sha256, status, "
                "conversion_status) VALUES (1, 1, '/tmp/e2e/a.md', 'a.md', "
                "'.md', 100, '2026-01-01T00:00:00', 'h1', 'active', 'success')"
            )
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO features (feature_id, canonical_name) "
                "VALUES (100, '在庫管理')"
            )
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO feature_mentions (mention_id, feature_id, "
                "file_id, alias, folder_path) VALUES "
                "(1, 100, 1, '在庫管理', '/tmp/e2e')"
            )
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO file_acls (file_id, sid, perm, source) "
                f"VALUES (1, '{sid}', 'allow', 'test')"
            )
        )


def test_end_to_end_admin_create_login_search(
    integration_client: tuple[TestClient, AppContainer],
) -> None:
    """admin → user 作成 → login → search → logout の通し。"""
    client, container = integration_client

    # 1. admin を直接 user_admin_service で作成 (T07 統合確認)
    admin_result = container.user_admin_service.add_user(
        "root",
        password="AdminPw!23",
        is_admin=True,
        sid="S-1-5-21-FAKE-ROOT",
    )
    assert admin_result.totp_secret is not None
    code = container.auth_services.totp_service.generate_code(
        admin_result.totp_secret, now=container.auth_services.clock.now()
    )

    # 2. admin login
    admin_login = client.post(
        "/auth/login",
        json={"username": "root", "password": "AdminPw!23", "totp_code": code},
    )
    assert admin_login.status_code == 200, admin_login.text
    admin_csrf = admin_login.json()["csrf_token"]

    # 3. admin が alice を作成 (step-up は admin login 時点で済んでいる)
    create_alice = client.post(
        "/admin/users",
        json={
            "username": "alice",
            "password": "AlicePw!23",
            "sid": "S-1-5-21-FAKE-ALICE",
            "is_admin": False,
            "lookup_sid": False,
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert create_alice.status_code == 201, create_alice.text

    # 4. seed features & ACL for alice
    _seed_features(container.db_path, "S-1-5-21-FAKE-ALICE")

    # admin logout
    admin_logout = client.post(
        "/auth/logout", headers={"X-CSRF-Token": admin_csrf}
    )
    assert admin_logout.status_code == 200

    # 5. alice login + search
    alice_login = client.post(
        "/auth/login",
        json={"username": "alice", "password": "AlicePw!23"},
    )
    assert alice_login.status_code == 200, alice_login.text

    # acl cache クリア (テスト中の状態反映)
    container.acl_services.l1.invalidate_all()

    resp = client.get("/search-feature", params={"query": "在庫"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert any(h["canonical_name"] == "在庫管理" for h in body["hits"])

    alice_csrf = alice_login.json()["csrf_token"]
    logout = client.post("/auth/logout", headers={"X-CSRF-Token": alice_csrf})
    assert logout.status_code == 200

    # 6. logout 後は 401
    after_logout = client.get("/search-feature", params={"query": "在庫"})
    assert after_logout.status_code == 401


def test_unauthenticated_returns_401(
    integration_client: tuple[TestClient, AppContainer],
) -> None:
    """認証なしのアクセスは 401。"""
    client, _ = integration_client
    resp = client.get("/search-feature", params={"query": "anything"})
    assert resp.status_code == 401


def test_other_user_cannot_see_acl_protected(
    integration_client: tuple[TestClient, AppContainer],
) -> None:
    """別ユーザ (SID 違い) は ACL で弾かれ、結果に出ない。"""
    client, container = integration_client
    container.user_admin_service.add_user(
        "bob", password="BobPw!23456", sid="S-1-5-21-FAKE-BOB"
    )
    _seed_features(container.db_path, "S-1-5-21-FAKE-ALICE")  # alice 専用 ACL

    login = client.post(
        "/auth/login", json={"username": "bob", "password": "BobPw!23456"}
    )
    assert login.status_code == 200, login.text

    container.acl_services.l1.invalidate_all()
    resp = client.get("/search-feature", params={"query": "在庫"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # bob には ACL 無し → 在庫管理は file_count==0 でも結果除外、または含まれない
    names = [h["canonical_name"] for h in body["hits"]]
    assert "在庫管理" not in names
