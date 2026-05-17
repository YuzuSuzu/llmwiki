"""E2E テスト共通 fixture / helper (T18 Phase 9)。

責務:
    - Alembic upgrade 済の DB を tmp_path に用意
    - 軽量 Argon2 + FakeAclProvider で ``AppContainer`` を組み立てる
    - admin / general / restricted 3 ユーザの seed helper
    - FastAPI TestClient (follow_redirects=False) を yield
    - audit_log 検証 helper (record_event の hash chain 行を読み出す)

設計方針:
    - ``tests/integration/test_*_e2e.py`` の helper パターンを継承し、
      sibling conftest として ``tests/e2e/`` 配下にのみ適用される
      (兄弟ディレクトリへは伝播しない)。
    - 全テストに ``@pytest.mark.e2e`` を自動付与する ``pytestmark``
      モジュール変数を各テストファイルで宣言する。
    - 共通シーケンスは helper 関数として export し、テストごとの
      ボイラープレートを最小化する。

出典: doc/output/01_requirements.md v1.0 §10 受入条件 1〜46
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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

# Sentinel SID prefix (テスト固定)
_SID_PREFIX = "S-1-5-21-1111-2222-3333-"
SID_ADMIN = _SID_PREFIX + "1000"
SID_GENERAL = _SID_PREFIX + "2000"
SID_RESTRICTED = _SID_PREFIX + "3000"

# テスト共通パスワード (Argon2 fast 化済のため security 影響なし)
PASSWORD_PLAIN = "TestPassw0rd!"


# ---------------------------------------------------------------------------
# Migration / DB helper
# ---------------------------------------------------------------------------


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic upgrade head を適用 (既存 integration テストと同実装)。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location",
        str(project_root / "src/feature_locator/db/migrations"),
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


# ---------------------------------------------------------------------------
# Container builder
# ---------------------------------------------------------------------------


@dataclass
class E2EContext:
    """E2E テスト用 context (DB + Container + 既知ユーザ)。

    R1-N-4: ``_admin_totp_secret`` を公式フィールドとして定義する。
    旧実装は ``frozen=True`` + ``object.__setattr__`` で書き換えていたが、
    意図不明瞭かつ frozen の安全性保証を破るため通常 dataclass に変更。
    """

    db_path: Path
    container: AppContainer
    acl_provider: FakeAclProvider
    admin_totp_secret: str | None = None


def _build_container(
    db_path: Path, acl_provider: FakeAclProvider
) -> AppContainer:
    """軽量 Argon2 + FakeAclProvider で AppContainer を組み立てる。"""
    engine = create_app_engine(str(db_path))
    fast_hasher = Argon2PasswordHasher(
        time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
    )
    auth_services = build_auth_services(engine, password_hasher=fast_hasher)
    acl_services = build_acl_services(engine, provider=acl_provider)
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
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(db_path),
    )


# ---------------------------------------------------------------------------
# pytest fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def e2e_context(tmp_path: Path, project_root: Path) -> E2EContext:
    """マイグレーション済 DB + AppContainer + 3 ユーザを seed する。

    Notes:
        テストは ``ctx.container.user_admin_service.add_user`` 等を
        通じてユーザを追加すること。helper ``seed_users`` も提供。
    """
    db_path = tmp_path / "e2e.db"
    _apply_migrations(db_path, project_root)
    acl_provider = FakeAclProvider()
    container = _build_container(db_path, acl_provider)
    return E2EContext(
        db_path=db_path, container=container, acl_provider=acl_provider
    )


def seed_users(ctx: E2EContext) -> dict[str, str]:
    """admin / general / restricted の 3 ユーザを add_user する。

    Returns:
        ``{"admin": SID, "general": SID, "restricted": SID}``。

    Side effects:
        ``ctx`` に admin の TOTP secret を残し、``current_totp_code`` 経由で
        コード生成できるようにする。
    """
    ua = ctx.container.user_admin_service
    admin_result = ua.add_user(
        "admin",
        password=PASSWORD_PLAIN,
        is_admin=True,
        sid=SID_ADMIN,
        display_name="Admin User",
    )
    ua.add_user(
        "general",
        password=PASSWORD_PLAIN,
        is_admin=False,
        sid=SID_GENERAL,
        display_name="General User",
    )
    ua.add_user(
        "restricted",
        password=PASSWORD_PLAIN,
        is_admin=False,
        sid=SID_RESTRICTED,
        display_name="Restricted User",
    )
    # R1-N-4: 公式フィールドに代入 (frozen=False に変更済)
    ctx.admin_totp_secret = admin_result.totp_secret
    return {
        "admin": SID_ADMIN,
        "general": SID_GENERAL,
        "restricted": SID_RESTRICTED,
    }


def current_totp_code(ctx: E2EContext) -> str:
    """admin の現在 TOTP code を生成する (login + step-up 用)。

    Notes:
        T24-D 以降、本番 ``_UtcClock`` は **tz-aware UTC** を返す。
        ``TotpService`` は ``_utc_posix_seconds`` で aware/naive 双方を
        UTC として正規化するため、生成側は ``clock.now()`` を素直に渡せば
        外部 authenticator アプリ (Google Authenticator 等) と一致する。

    Raises:
        RuntimeError: ``seed_users`` 未呼出 / admin 未生成。
    """
    secret = ctx.admin_totp_secret
    if not secret:
        raise RuntimeError("seed_users(ctx) を先に呼んで admin を生成してください")
    totp = ctx.container.auth_services.totp_service
    # AuthServices._UtcClock (T24-D 以降は tz-aware UTC) と同じ瞬間で生成
    return totp.generate_code(secret, now=ctx.container.auth_services.clock.now())


@pytest.fixture
def e2e_client(e2e_context: E2EContext) -> Iterator[TestClient]:
    """``TestClient`` (follow_redirects=False, DummyDelay disabled)。"""
    app = create_app(container=e2e_context.container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app, follow_redirects=False) as client:
        yield client


@pytest.fixture
def logged_in_client(
    e2e_context: E2EContext, e2e_client: TestClient
) -> tuple[TestClient, E2EContext]:
    """general ユーザで login 済の TestClient を返す helper fixture。"""
    seed_users(e2e_context)
    r = e2e_client.post(
        "/login",
        data={
            "username": "general",
            "password": PASSWORD_PLAIN,
            "totp_code": "",
            "next": "/search",
        },
    )
    assert r.status_code == 302, r.text
    return e2e_client, e2e_context


# ---------------------------------------------------------------------------
# Audit log inspection helper
# ---------------------------------------------------------------------------


def fetch_audit_rows(
    db_path: Path, action: str | None = None
) -> list[dict[str, Any]]:
    """audit_log を直接 SQLite で読み、行を dict 列で返す。

    Args:
        db_path: index.db への path。
        action: 指定すれば action='...' で絞り込み。

    Returns:
        ``[{"audit_id":..., "action":..., "user_id":..., "allowed":...,
        "metadata": dict|None, "row_hash": ...}, ...]``。
    """
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        if action is None:
            cur.execute(
                "SELECT audit_id, action, user_id, allowed, metadata, row_hash, "
                "prev_hash, ts FROM audit_log ORDER BY audit_id ASC"
            )
        else:
            cur.execute(
                "SELECT audit_id, action, user_id, allowed, metadata, row_hash, "
                "prev_hash, ts FROM audit_log WHERE action=? ORDER BY audit_id ASC",
                (action,),
            )
        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            meta_raw = row[4]
            meta = json.loads(meta_raw) if meta_raw else None
            out.append(
                {
                    "audit_id": row[0],
                    "action": row[1],
                    "user_id": row[2],
                    "allowed": bool(row[3]),
                    "metadata": meta,
                    "row_hash": row[5],
                    "prev_hash": row[6],
                    "ts": row[7],
                }
            )
        return out
    finally:
        conn.close()


def seed_feature_with_acl(
    db_path: Path,
    *,
    feature_id: int,
    canonical_name: str,
    file_id: int,
    file_path: str,
    visible_sid: str,
    folder_path: str = "/tmp/e2e",
) -> None:
    """テスト用に 1 機能 + 1 ファイル + ACL を最小 seed する。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO folders (folder_id, folder_path, label) "
                "VALUES (1, :p, 'e2e-root')"
            ),
            {"p": folder_path},
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO files (file_id, folder_id, source_path, "
                "file_name, extension, size_bytes, modified_at, sha256, status, "
                "conversion_status) VALUES (:fid, 1, :p, :n, '.md', 100, "
                "'2026-01-01T00:00:00', :h, 'active', 'success')"
            ),
            {
                "fid": file_id,
                "p": file_path,
                "n": Path(file_path).name,
                "h": f"h{file_id}",
            },
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO features (feature_id, canonical_name) "
                "VALUES (:fid, :n)"
            ),
            {"fid": feature_id, "n": canonical_name},
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO feature_mentions (feature_id, "
                "file_id, alias, folder_path) VALUES (:fid, :file_id, :n, :fp)"
            ),
            {
                "fid": feature_id,
                "file_id": file_id,
                "n": canonical_name,
                "fp": folder_path,
            },
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO file_acls (file_id, sid, perm, source) "
                "VALUES (:fid, :sid, 'allow', 'test')"
            ),
            {"fid": file_id, "sid": visible_sid},
        )


__all__ = [
    "PASSWORD_PLAIN",
    "SID_ADMIN",
    "SID_GENERAL",
    "SID_RESTRICTED",
    "E2EContext",
    "current_totp_code",
    "fetch_audit_rows",
    "seed_feature_with_acl",
    "seed_users",
]
