"""``feature-locator audit-purge`` CLI integration テスト (AUD-C-3)。

CLI dry-run と --apply の挙動を確認する。Typer CliRunner を直接呼ぶ。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from typer.testing import CliRunner

from feature_locator.application.audit_service import audit_services_from_db_path
from feature_locator.cli import app


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を適用。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def runner() -> CliRunner:
    """Typer CliRunner。"""
    return CliRunner()


@pytest.fixture
def db_with_old_events(tmp_path: Path, project_root: Path) -> Path:
    """期限超過 + 期限内の監査イベントを持つ DB を用意。"""
    db_path = tmp_path / "audit_cli.db"
    _apply_migrations(db_path, project_root)
    services = audit_services_from_db_path(db_path)
    now = datetime.now(UTC).replace(tzinfo=None)
    old_ts = now - timedelta(days=200)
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
        ts=now - timedelta(days=5),
    )
    return db_path


def test_cli_dry_run_reports_targets_without_changes(
    runner: CliRunner, db_with_old_events: Path, tmp_path: Path
) -> None:
    """--dry-run (既定) で対象件数のみ報告、DB は変わらない。"""
    archive = tmp_path / "archive"
    result = runner.invoke(
        app,
        [
            "audit-purge",
            "--days",
            "90",
            "--db",
            str(db_with_old_events),
            "--archive-dir",
            str(archive),
        ],
    )
    assert result.exit_code == 0, result.output
    parsed = json.loads(result.stdout.strip().splitlines()[-1])
    assert parsed["dry_run"] is True
    assert parsed["deleted_count"] == 0
    assert parsed["archived_count"] == 1


def test_cli_apply_executes_purge(
    runner: CliRunner, db_with_old_events: Path, tmp_path: Path
) -> None:
    """--apply で実際にアーカイブ + 削除される。"""
    archive = tmp_path / "archive"
    result = runner.invoke(
        app,
        [
            "audit-purge",
            "--days",
            "90",
            "--apply",
            "--db",
            str(db_with_old_events),
            "--archive-dir",
            str(archive),
        ],
    )
    assert result.exit_code == 0, result.output
    parsed = json.loads(result.stdout.strip().splitlines()[-1])
    assert parsed["dry_run"] is False
    assert parsed["deleted_count"] == 1
    assert parsed["archived_count"] == 1
    # DB に残るのは 1 件
    conn = sqlite3.connect(str(db_with_old_events))
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        conn.close()
    assert n == 1
