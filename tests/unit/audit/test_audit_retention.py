"""AuditRetentionService 単体テスト (AUD-C-3, AC-30 / NFR-S-13)。

検証内容:
    1. ``purge_older_than(dry_run=True)`` は DB を変更せず対象件数のみ報告。
    2. ``--apply`` 相当で期限超過行がアーカイブ DB に移送される。
    3. アーカイブ最終行の ``row_hash`` が ``new_genesis_hash`` として
       返り、anchor JSON ファイルに書き出される (chain split)。
    4. 期限内の行は残る。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.admin.audit_retention_service import (
    AuditRetentionService,
    build_audit_retention_service,
)
from feature_locator.application.audit_service import audit_services_from_db_path


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を一時 DB に適用。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def service(
    tmp_path: Path, project_root: Path
) -> tuple[AuditRetentionService, Path, Path]:
    """retention service + DB path + archive_dir。"""
    db_path = tmp_path / "audit.db"
    _apply_migrations(db_path, project_root)
    # 古い + 新しい監査イベントを書き込む
    services = audit_services_from_db_path(db_path)
    now = datetime.now(UTC).replace(tzinfo=None)
    old_ts = now - timedelta(days=120)
    recent_ts = now - timedelta(days=10)
    services.audit_service.record_event(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
        ts=old_ts,
    )
    services.audit_service.record_event(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
        ts=old_ts + timedelta(seconds=1),
    )
    services.audit_service.record_event(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
        ts=recent_ts,
    )
    archive_dir = tmp_path / "archive"
    retention = build_audit_retention_service(
        db_path=db_path, archive_dir=archive_dir
    )
    return retention, db_path, archive_dir


def test_dry_run_does_not_mutate_db(
    service: tuple[AuditRetentionService, Path, Path],
) -> None:
    """dry_run=True は DB を変更しない (deleted_count == 0)。"""
    retention, db_path, _ = service
    report = retention.purge_older_than(days=90, dry_run=True)
    assert report.dry_run is True
    assert report.deleted_count == 0
    assert report.archived_count == 2  # 古い 2 件が対象

    # DB の audit_log は 3 件のまま
    conn = sqlite3.connect(str(db_path))
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        conn.close()
    assert n == 3


def test_apply_archives_and_deletes_old_rows(
    service: tuple[AuditRetentionService, Path, Path],
) -> None:
    """dry_run=False で古い行が archive に移送されて本 DB から消える。"""
    retention, db_path, _archive_dir = service
    report = retention.purge_older_than(days=90, dry_run=False)
    assert report.dry_run is False
    assert report.deleted_count == 2
    assert report.archived_count == 2
    assert report.archive_path is not None
    assert report.new_genesis_hash is not None
    assert len(report.new_genesis_hash) == 64

    # 本 DB に残る行は 1 件
    conn = sqlite3.connect(str(db_path))
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        conn.close()
    assert n == 1

    # アーカイブ DB に 2 件
    arc = sqlite3.connect(report.archive_path)
    try:
        m = arc.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        arc.close()
    assert m == 2

    # anchor JSON が存在し chain split メタを保持している
    assert report.anchor_path is not None
    anchor = json.loads(Path(report.anchor_path).read_text(encoding="utf-8"))
    assert anchor["kind"] == "audit_chain_split_anchor"
    assert anchor["archived_count"] == 2
    assert anchor["last_row_hash"] == report.new_genesis_hash


def test_purge_with_no_old_rows(
    tmp_path: Path, project_root: Path
) -> None:
    """全て期限内の場合は deleted_count=0 / archive_path=None。"""
    db_path = tmp_path / "fresh.db"
    _apply_migrations(db_path, project_root)
    services = audit_services_from_db_path(db_path)
    services.audit_service.record_event(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
    )
    retention = build_audit_retention_service(
        db_path=db_path, archive_dir=tmp_path / "archive"
    )
    report = retention.purge_older_than(days=90, dry_run=False)
    assert report.deleted_count == 0
    assert report.archived_count == 0
    assert report.archive_path is None


def test_purge_rejects_non_positive_days(
    service: tuple[AuditRetentionService, Path, Path],
) -> None:
    """``days <= 0`` で ``ValueError``。"""
    retention, _, _ = service
    with pytest.raises(ValueError):
        retention.purge_older_than(days=0)
    with pytest.raises(ValueError):
        retention.purge_older_than(days=-1)
