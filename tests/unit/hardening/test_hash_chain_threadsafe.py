"""``HashChainAuditWriter`` の thread-safe 並列書込テスト (R2-m-1 / NFR-S-13)。

``_chain_lock`` (``threading.RLock``) で ``get_last_audit_row`` →
``insert_audit_row`` を critical section として保護することにより、
並列 ``append`` 時の ``prev_hash`` 取得競合 (整合性違反偽陽性) が
発生しないことを担保する。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.db.connection import create_audit_engine
from feature_locator.infrastructure.audit.hash_chain import (
    HashChainAuditWriter,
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
    """マイグレーション済 audit DB と gateway を返す。"""
    db_path = tmp_path / "audit_threadsafe.db"
    _apply_migrations(db_path, project_root)
    engine = create_audit_engine(str(db_path))
    return SqlAlchemyAuditGateway(engine)


class TestHashChainAuditWriterThreadSafety:
    """``ThreadPoolExecutor`` でロック競合を再現し integrity を確認する。"""

    def test_concurrent_appends_preserve_chain_integrity(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        """20 並列 ×  5 append/worker でも verify_chain が pass する。"""
        writer = HashChainAuditWriter(audit_gateway)

        worker_count = 20
        per_worker = 5
        total = worker_count * per_worker

        def _append_batch(worker_id: int) -> int:
            count = 0
            for i in range(per_worker):
                # ``user_id=None`` で FK 制約を回避 (system 操作扱い)
                writer.append(
                    action="search",
                    user_id=None,
                    resource_type="file",
                    resource_id=i,
                    allowed=True,
                    query_hash=None,
                    metadata={"worker": worker_id, "seq": i},
                )
                count += 1
            return count

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = [pool.submit(_append_batch, w) for w in range(worker_count)]
            results = [f.result() for f in as_completed(futures)]

        assert sum(results) == total

        # verify_chain は全件検証で pass する (NFR-S-13)。
        result = verify_chain(audit_gateway)
        assert result.ok is True, result.error_message
        assert result.checked_rows == total
        assert result.first_broken_audit_id is None

    def test_concurrent_appends_produce_unique_row_hashes(
        self, audit_gateway: SqlAlchemyAuditGateway
    ) -> None:
        """並列書込でも ``row_hash`` が一意 (prev_hash 競合偽陽性なし)。"""
        writer = HashChainAuditWriter(audit_gateway)

        worker_count = 10
        per_worker = 4

        def _append_batch(worker_id: int) -> None:
            for i in range(per_worker):
                writer.append(
                    action="login",
                    user_id=None,
                    resource_type=None,
                    resource_id=None,
                    allowed=True,
                    metadata={"worker": worker_id, "i": i},
                )

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(_append_batch, range(worker_count)))

        rows = list(audit_gateway.iter_audit_rows())
        hashes = {row.row_hash for row in rows}
        assert len(hashes) == worker_count * per_worker
