"""AclSyncService / AclQueryService 単体テスト (T15 Phase 9b)。

検証項目:
- sync_on_scan: ACE 列挙 → file_acls 上書き + sync_state UPSERT
- detect_drift: SD hash 変化を検知
- process_invalidation_queue: queue drain で L1/L2 invalidate
- AclQueryService.get_visible_file_ids: 3 層越し
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.acl_service import (
    AclServices,
    FileForSync,
    build_acl_services,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.infrastructure.acl.fake_acl_provider import (
    FakeAclProvider,
    FakeSidReuseDetector,
)

from .conftest import FakeClock


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を tmp DB に適用する。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_file(engine, file_id: int, source_path: str) -> None:
    """ACL FK 用のダミー files 行を作る。"""
    from sqlalchemy import text

    with engine.begin() as conn:
        folder_path = str(Path(source_path).parent)
        conn.execute(
            text(
                "INSERT OR IGNORE INTO folders (folder_path, label) VALUES (:p, 'test')"
            ),
            {"p": folder_path},
        )
        folder_id = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path = :p"),
            {"p": folder_path},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO files (file_id, source_path, folder_id, file_name, extension, status) "
                "VALUES (:fid, :p, :folder, :name, :ext, 'active')"
            ),
            {
                "fid": file_id,
                "p": source_path,
                "folder": folder_id,
                "name": Path(source_path).name,
                "ext": Path(source_path).suffix.lstrip(".") or "",
            },
        )


@pytest.fixture
def services_pair(tmp_path: Path, project_root: Path, fake_clock: FakeClock):
    """準備された AclServices と FakeAclProvider。"""
    db_path = tmp_path / "test.db"
    _apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))

    paths = ["/data/a.txt", "/data/b.txt", "/data/c.txt"]
    for i, p in enumerate(paths, start=1):
        _insert_file(engine, i, p)

    provider = FakeAclProvider()
    detector = FakeSidReuseDetector()
    services: AclServices = build_acl_services(
        engine,
        provider=provider,
        clock=fake_clock,
        sid_reuse_detector=detector,
    )
    return services, provider, detector, paths


def test_sync_on_scan_inserts_acls(services_pair) -> None:
    """sync_on_scan は ACE を file_acls に push する。"""
    services, provider, _, paths = services_pair
    provider.grant(paths[0], "S-1-5-21-1")
    provider.grant(paths[0], "S-1-5-21-2")
    provider.deny(paths[1], "S-1-5-21-3")

    report = services.sync_service.sync_on_scan(
        [
            FileForSync(file_id=1, path=Path(paths[0])),
            FileForSync(file_id=2, path=Path(paths[1])),
        ]
    )
    assert report.files_synced == 2
    assert report.ace_inserted == 3
    assert report.errors == []

    # DB に反映されている
    allowed = services.gateway.get_file_acls_for_sid("S-1-5-21-1")
    assert allowed == [1]


def test_sync_on_scan_records_sync_state(services_pair) -> None:
    """sync_on_scan で acl_sync_state に SD hash が登録される。"""
    services, provider, _, paths = services_pair
    provider.grant(paths[0], "S-1-5-21-1")
    services.sync_service.sync_on_scan(
        [FileForSync(file_id=1, path=Path(paths[0]))]
    )
    # path のキーは ``str(Path(...))`` (Windows なら ``\`` 区切り) で保存される
    state = services.gateway.get_acl_sync_state(str(Path(paths[0])))
    assert state is not None
    assert state.drift_detected is False
    assert len(state.ntfs_sd_hash) == 64  # sha256 hex


def test_sync_on_scan_overwrites_existing_acls(services_pair) -> None:
    """同じ file_id に対する 2 回目の sync は既存 ACE を置換する。"""
    services, provider, _, paths = services_pair
    provider.grant(paths[0], "S-1-5-21-1")
    services.sync_service.sync_on_scan(
        [FileForSync(file_id=1, path=Path(paths[0]))]
    )
    # 2 回目: SID-1 を revoke、SID-2 を allow
    provider.revoke(paths[0], "S-1-5-21-1")
    provider.grant(paths[0], "S-1-5-21-2")
    services.sync_service.sync_on_scan(
        [FileForSync(file_id=1, path=Path(paths[0]))]
    )
    assert services.gateway.get_file_acls_for_sid("S-1-5-21-1") == []
    assert services.gateway.get_file_acls_for_sid("S-1-5-21-2") == [1]


def test_sync_on_scan_records_error_on_missing_path(services_pair) -> None:
    """存在しないパスはエラー扱いで継続する (record_and_skip 相当)。"""
    services, _, _, _ = services_pair
    report = services.sync_service.sync_on_scan(
        [FileForSync(file_id=999, path=Path("/no/such/path"))]
    )
    assert report.files_synced == 0
    assert len(report.errors) == 1


def test_detect_drift_picks_up_changes(services_pair) -> None:
    """sync 後に ACE を書き換えると detect_drift がパスを返す。"""
    services, provider, _, paths = services_pair
    provider.grant(paths[0], "S-1-5-21-1")
    services.sync_service.sync_on_scan(
        [FileForSync(file_id=1, path=Path(paths[0]))]
    )
    # NTFS 側で変更
    provider.grant(paths[0], "S-1-5-21-NEW")

    drift = services.sync_service.detect_drift(
        [FileForSync(file_id=1, path=Path(paths[0]))]
    )
    assert drift == [str(Path(paths[0]))]
    state = services.gateway.get_acl_sync_state(str(Path(paths[0])))
    assert state is not None and state.drift_detected is True


def test_process_invalidation_queue_drains(services_pair) -> None:
    """queue 投入 → drain → 全て processed_at が立つ。"""
    services, _, _, _ = services_pair
    services.gateway.enqueue_invalidation(
        sid="S-1-5-21-1", file_id=None, reason="test"
    )
    services.gateway.enqueue_invalidation(
        sid=None, file_id=1, reason="test"
    )
    assert services.gateway.count_pending_invalidations() == 2

    processed = services.sync_service.process_invalidation_queue(limit=10)
    assert processed == 2
    assert services.gateway.count_pending_invalidations() == 0


def test_process_invalidation_queue_invalidates_l1(services_pair) -> None:
    """queue drain で L1 cache が消える (NFR-S-22)。"""
    from pyroaring import BitMap

    services, _, _, _ = services_pair
    services.l1.put("S-PURGE", BitMap([1, 2, 3]))
    services.gateway.enqueue_invalidation(
        sid="S-PURGE", file_id=None, reason="sid_reuse"
    )
    services.sync_service.process_invalidation_queue()
    assert services.l1.get_visible_file_ids("S-PURGE") is None


@pytest.mark.asyncio
async def test_query_service_returns_visible_file_ids(services_pair) -> None:
    """AclQueryService.get_visible_file_ids は sync 後の DB を反映する。"""
    services, provider, _, paths = services_pair
    provider.grant(paths[0], "S-Q-1")
    provider.grant(paths[1], "S-Q-1")
    services.sync_service.sync_on_scan(
        [
            FileForSync(file_id=1, path=Path(paths[0])),
            FileForSync(file_id=2, path=Path(paths[1])),
        ]
    )
    visible = await services.query_service.get_visible_file_ids("S-Q-1")
    assert visible == {1, 2}


@pytest.mark.asyncio
async def test_query_service_check_file_access_false_for_empty(services_pair) -> None:
    """ACL 未設定 SID の file アクセスは False。"""
    services, _, _, _ = services_pair
    ok = await services.query_service.check_file_access("S-NONE", 1)
    assert ok is False


def test_query_service_empty_sid_raises(services_pair) -> None:
    """空 SID は ValueError。"""
    import asyncio

    services, _, _, _ = services_pair
    with pytest.raises(ValueError):
        asyncio.run(services.query_service.get_visible_file_ids(""))
