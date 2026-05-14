"""Hash chain audit writer / verify_chain のユニットテスト (T16 Phase 9c)。"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.db.connection import create_audit_engine
from feature_locator.infrastructure.audit.hash_chain import (
    HASH_CHAIN_GENESIS,
    HashChainAuditWriter,
    compute_row_hash,
    verify_chain,
)


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture()
def audit_gateway(tmp_path: Path, project_root: Path) -> SqlAlchemyAuditGateway:
    db_path = tmp_path / "audit_chain.db"
    _apply_migrations(db_path, project_root)
    engine = create_audit_engine(str(db_path))
    return SqlAlchemyAuditGateway(engine)


class TestComputeRowHash:
    def test_deterministic(self) -> None:
        a = compute_row_hash(prev_hash="0" * 64, payload={"a": 1, "b": "x"})
        b = compute_row_hash(prev_hash="0" * 64, payload={"b": "x", "a": 1})
        assert a == b

    def test_changes_with_payload(self) -> None:
        a = compute_row_hash(prev_hash="0" * 64, payload={"a": 1})
        b = compute_row_hash(prev_hash="0" * 64, payload={"a": 2})
        assert a != b


class TestHashChainAuditWriter:
    def test_first_row_uses_genesis_prev_hash(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        audit_id = writer.append(
            action="login",
            user_id=None,
            resource_type=None,
            resource_id=None,
            allowed=True,
        )
        assert audit_id > 0
        last = audit_gateway.get_last_audit_row()
        assert last is not None
        assert last.prev_hash == HASH_CHAIN_GENESIS

    def test_second_row_chains_to_first(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        first = audit_gateway.get_last_audit_row()
        assert first is not None

        writer.append(
            action="logout", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        second = audit_gateway.get_last_audit_row()
        assert second is not None
        assert second.prev_hash == first.row_hash

    def test_verify_chain_passes_on_clean_log(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        for action in ["login", "search", "logout"]:
            writer.append(
                action=action, user_id=None, resource_type="file",
                resource_id=10, allowed=True,
            )
        result = verify_chain(audit_gateway)
        assert result.ok is True
        assert result.checked_rows == 3
        assert result.first_broken_audit_id is None


class TestTamperDetection:
    def test_tamper_action_is_detected(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        writer.append(
            action="search", user_id=None, resource_type="file",
            resource_id=5, allowed=True,
        )

        # 直接 UPDATE で改ざん (allowed=1 → 0 に書き換え、CHECK 制約回避)
        engine = audit_gateway._engine  # noqa: SLF001
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE audit_log SET allowed=0 WHERE audit_id=1")
            )

        result = verify_chain(audit_gateway)
        assert result.ok is False
        assert result.first_broken_audit_id == 1
        assert "row_hash mismatch" in (result.error_message or "")

    def test_tamper_prev_hash_is_detected(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        writer.append(
            action="logout", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )

        engine = audit_gateway._engine  # noqa: SLF001
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE audit_log SET prev_hash='" + "f" * 64
                    + "' WHERE audit_id=2"
                )
            )

        result = verify_chain(audit_gateway)
        assert result.ok is False
        assert result.first_broken_audit_id == 2


class TestAuditMetaChain:
    def test_audit_meta_chains_correctly(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        writer = HashChainAuditWriter(audit_gateway)
        meta_id_1 = writer.append_meta(
            actor_user_id=None, action="audit_log_view",
            target_range="2026-05-14",
        )
        meta_id_2 = writer.append_meta(
            actor_user_id=None, action="audit_log_view",
            target_range="2026-05-15",
        )
        assert meta_id_1 > 0
        assert meta_id_2 > meta_id_1
        last_hash = audit_gateway.get_last_audit_meta_hash()
        assert last_hash is not None
        assert len(last_hash) == 64
