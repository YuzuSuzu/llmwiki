"""Audit anchor sync のユニットテスト (T16 Phase 9c、ADR-013)。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.db.connection import create_audit_engine
from feature_locator.infrastructure.audit.anchor_sync import (
    Anchor,
    AnchorPayload,
    AnchorSyncService,
    HttpAnchor,
    LocalFileAnchor,
)
from feature_locator.infrastructure.audit.hash_chain import HashChainAuditWriter


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture()
def audit_setup(
    tmp_path: Path, project_root: Path
) -> tuple[SqlAlchemyAuditGateway, HashChainAuditWriter]:
    db_path = tmp_path / "anchor.db"
    _apply_migrations(db_path, project_root)
    engine = create_audit_engine(str(db_path))
    gw = SqlAlchemyAuditGateway(engine)
    return gw, HashChainAuditWriter(gw)


class _CountingAnchor:
    """submit 呼出回数を数える Fake (リトライ確認用)。"""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.submit_count = 0
        self.last_payload: AnchorPayload | None = None
        self._fail_remaining = fail_times

    def submit(self, payload: AnchorPayload) -> None:
        self.submit_count += 1
        self.last_payload = payload
        if self._fail_remaining > 0:
            self._fail_remaining -= 1
            raise ConnectionError("simulated network failure")


class TestLocalFileAnchor:
    def test_writes_json_file(self, tmp_path: Path) -> None:
        anchor = LocalFileAnchor(anchor_dir=tmp_path / "out")
        payload = AnchorPayload(
            audit_id=42, row_hash="abcd" * 16, ts="2026-05-14T10:00:00"
        )
        anchor.submit(payload)
        files = list((tmp_path / "out").iterdir())
        assert len(files) == 1
        body = json.loads(files[0].read_text(encoding="utf-8"))
        assert body["audit_id"] == 42
        assert body["row_hash"] == "abcd" * 16


class TestAnchorSyncService:
    def test_empty_audit_log_returns_not_sent(
        self,
        audit_setup: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
        tmp_path: Path,
    ) -> None:
        gw, _ = audit_setup
        service = AnchorSyncService(
            gateway=gw, anchor=LocalFileAnchor(anchor_dir=tmp_path / "a")
        )
        report = service.sync_once()
        assert report.sent is False
        assert report.audit_id is None

    def test_sends_latest_row_hash(
        self,
        audit_setup: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
        tmp_path: Path,
    ) -> None:
        gw, writer = audit_setup
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        anchor = LocalFileAnchor(anchor_dir=tmp_path / "anchors")
        service = AnchorSyncService(gateway=gw, anchor=anchor)
        report = service.sync_once()
        assert report.sent is True
        assert report.audit_id is not None
        assert report.row_hash is not None

    def test_retries_on_failure(
        self,
        audit_setup: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
    ) -> None:
        gw, writer = audit_setup
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        anchor = _CountingAnchor(fail_times=2)  # 2 回失敗、3 回目で成功
        service = AnchorSyncService(
            gateway=gw, anchor=anchor, retry_max=3, backoff_sec=0.0
        )
        report = service.sync_once()
        assert report.sent is True
        assert anchor.submit_count == 3

    def test_exhausts_retries(
        self,
        audit_setup: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
    ) -> None:
        gw, writer = audit_setup
        writer.append(
            action="login", user_id=None, resource_type=None,
            resource_id=None, allowed=True,
        )
        anchor = _CountingAnchor(fail_times=99)
        service = AnchorSyncService(
            gateway=gw, anchor=anchor, retry_max=2, backoff_sec=0.0
        )
        report = service.sync_once()
        assert report.sent is False
        assert report.error is not None
        assert anchor.submit_count == 2


class TestHttpAnchorScaffold:
    def test_rejects_non_https_endpoint(self) -> None:
        with pytest.raises(ValueError, match="HTTPS"):
            HttpAnchor(endpoint="http://insecure.example.com/anchor")

    def test_submit_raises_not_implemented(self) -> None:
        anchor = HttpAnchor(endpoint="https://anchor.example.com/api")
        with pytest.raises(NotImplementedError):
            anchor.submit(
                AnchorPayload(audit_id=1, row_hash="0" * 64, ts="2026-05-14T00:00:00")
            )
