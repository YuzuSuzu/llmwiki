"""API ユニットテスト用 fixture (T12 Phase 6)。

軽量化のために Argon2 を低 cost に設定し、TestClient を作る。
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
    """テスト用 DB に Alembic upgrade を適用。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def api_db(tmp_path: Path, project_root: Path) -> Path:
    """空のマイグレーション済 DB を準備する。"""
    db = tmp_path / "api_unit.db"
    _apply_migrations(db, project_root)
    return db


@pytest.fixture
def api_container(api_db: Path) -> AppContainer:
    """単体テスト用 ``AppContainer`` を組み立てる。"""
    engine = create_app_engine(str(api_db))
    fast_hasher = Argon2PasswordHasher(
        time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
    )
    auth_services = build_auth_services(engine, password_hasher=fast_hasher)
    # Windows 非依存テストでは FakeAclProvider を使う
    acl_services = build_acl_services(engine, provider=FakeAclProvider())
    audit_services = build_audit_services(engine)
    user_admin = UserAdminService(
        engine=engine,
        password_hasher=fast_hasher,
        totp_service=auth_services.totp_service,
        sid_resolver=None,
    )
    impact = impact_service_from_db_path(
        str(api_db), acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(str(api_db))
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(api_db),
    )


@pytest.fixture
def api_client(api_container: AppContainer) -> Iterator[TestClient]:
    """``TestClient`` を返す (DummyDelay 無効化のため min_delay を 0 に上書き)。"""
    app = create_app(container=api_container)
    # NFR-S-17 ダミー遅延はテスト時 0 に
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        yield client
