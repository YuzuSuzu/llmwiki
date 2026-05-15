"""/ask 統合 E2E (T14 Phase 8 / AC-05b)。

シナリオ:
    1. Alembic upgrade → user-add → login。
    2. embedded モードで FakeLlmAdapter を注入 → POST /ask 成功。
    3. Post 違反 (回答に未開示機能名混入) → 422 を確認。
    4. external モード → POST /ask は 503。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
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
from feature_locator.application.llm.ask_service import (
    AskServiceConfig,
    build_ask_services,
)
from feature_locator.application.search.search_service import (
    search_service_from_db_path,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider

pytestmark = pytest.mark.integration


@dataclass
class _FakeLlmAdapter:
    """テスト注入用 LLM adapter (固定応答)。"""

    answer: str = "在庫管理機能の概要を回答します。"
    mode_value: LlmMode = LlmMode.EMBEDDED

    @property
    def mode(self) -> LlmMode:
        return self.mode_value

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        return LlmResponse(
            answer=self.answer, model="fake-model", latency_ms=5, token_count=8
        )


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _seed_features(db_path: str, sid: str) -> None:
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
                "conversion_status) VALUES (1, 1, '/tmp/e2e/spec.md', 'spec.md', "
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


def _build_container(
    db_path: str, *, llm_answer: str, llm_mode: LlmMode = LlmMode.EMBEDDED
) -> AppContainer:
    """テスト用 container (FakeLlmAdapter 注入)。"""
    engine = create_app_engine(db_path)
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
        db_path, acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(db_path)
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    fake_llm = _FakeLlmAdapter(answer=llm_answer, mode_value=llm_mode)
    ask_services = build_ask_services(
        llm_adapter=fake_llm,
        search_service=search,
        acl_query_service=acl_services.query_service,
        audit_service=audit_services.audit_service,
        config=AskServiceConfig(timeout_sec=2, max_search_context=10),
    )
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=db_path,
        ask_services=ask_services,
    )


def _login(client: TestClient, container: AppContainer) -> dict[str, str]:
    """admin を生成し alice (一般) で login → csrf を返す。"""
    container.user_admin_service.add_user(
        "root",
        password="AdminPw!23",
        is_admin=True,
        sid="S-1-5-21-FAKE-ROOT",
    )
    container.user_admin_service.add_user(
        "alice", password="AlicePw!23", sid="S-1-5-21-FAKE-ALICE"
    )
    _seed_features(container.db_path, "S-1-5-21-FAKE-ALICE")
    container.acl_services.l1.invalidate_all()
    res = client.post(
        "/auth/login",
        json={"username": "alice", "password": "AlicePw!23"},
    )
    assert res.status_code == 200, res.text
    return {"X-CSRF-Token": res.json()["csrf_token"]}


@pytest.fixture
def embedded_client(
    tmp_path: Path, project_root: Path
) -> Iterator[tuple[TestClient, AppContainer]]:
    db_path = tmp_path / "ask_e2e.db"
    _apply_migrations(db_path, project_root)
    container = _build_container(
        str(db_path), llm_answer="在庫管理機能の概要を回答します。"
    )
    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        yield client, container


def test_ask_ok(
    embedded_client: tuple[TestClient, AppContainer],
) -> None:
    """embedded モード + 安全な回答 → 200 ok。"""
    client, container = embedded_client
    headers = _login(client, container)
    resp = client.post("/api/v1/ask", json={"question": "在庫管理"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "在庫管理" in body["answer"]


def test_ask_post_violation_returns_422(
    tmp_path: Path,
    project_root: Path,
) -> None:
    """LLM が未開示機能名を出力 → Post 違反で 422 + 汎用文言。"""
    db_path = tmp_path / "ask_violation.db"
    _apply_migrations(db_path, project_root)
    container = _build_container(
        str(db_path),
        llm_answer="売上管理機能と請求書発行機能を組み合わせてください。",
    )
    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        headers = _login(client, container)
        resp = client.post(
            "/api/v1/ask",
            json={"question": "在庫管理"},
            headers=headers,
        )
        assert resp.status_code == 422, resp.text
        body = resp.json()
        # 詳細隠蔽: 違反キーは API レスポンスに出さない
        assert "violated" not in body.get("detail", {}) if body.get("detail") else True


def test_ask_external_mode_returns_503(
    tmp_path: Path,
    project_root: Path,
) -> None:
    """external モード → /ask は 503 not_available。"""
    db_path = tmp_path / "ask_external.db"
    _apply_migrations(db_path, project_root)
    container = _build_container(
        str(db_path),
        llm_answer="unused",
        llm_mode=LlmMode.EXTERNAL,
    )
    app = create_app(container=container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        headers = _login(client, container)
        resp = client.post(
            "/api/v1/ask",
            json={"question": "在庫管理"},
            headers=headers,
        )
        assert resp.status_code == 503
        body = resp.json()
        assert body["code"] == "service_unavailable"


def test_ask_unauthenticated_returns_401(
    embedded_client: tuple[TestClient, AppContainer],
) -> None:
    """認証なしの POST /ask は 401。"""
    client, _ = embedded_client
    resp = client.post("/api/v1/ask", json={"question": "x"})
    assert resp.status_code == 401
