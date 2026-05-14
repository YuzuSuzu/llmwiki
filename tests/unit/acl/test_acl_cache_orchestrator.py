"""AclCacheOrchestrator 単体テスト (T15 Phase 9b)。

検証項目:
- 3 層整合: L1 hit → L2 hit → DB fallback の順序
- Fail Closed: DB エラー時 AclResolutionError + queue 投入
- invalidate_sid で L1/L2 両方クリア
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.acl.db_gateways import SqlAlchemyAclGateway
from feature_locator.db.connection import create_app_engine
from feature_locator.db.raw.acl_repo import (
    AclCacheEntry,
    FileAclInsert,
)
from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
    AclCacheOrchestrator,
    AclResolutionError,
)
from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache
from feature_locator.infrastructure.cache.l2_acl_cache import L2AclCache

from .conftest import FakeClock


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を tmp DB に適用する。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_files(engine, count: int = 3) -> list[int]:
    """テスト用 files を ``count`` 件挿入し file_id 列を返す。"""
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO folders (folder_path, label) VALUES ('/tmp', 'test')")
        )
        folder_id = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path = '/tmp'")
        ).scalar_one()
        ids = []
        insert_sql = text(
            "INSERT INTO files "
            "(file_id, source_path, folder_id, file_name, extension, status) "
            "VALUES (:fid, :p, :folder, :name, 'txt', 'active')"
        )
        for i in range(1, count + 1):
            conn.execute(
                insert_sql,
                {
                    "fid": i,
                    "p": f"/tmp/f{i}.txt",
                    "folder": folder_id,
                    "name": f"f{i}.txt",
                },
            )
            ids.append(i)
    return ids


@pytest.fixture
def orchestrator_setup(tmp_path: Path, project_root: Path, fake_clock: FakeClock):
    """準備された orchestrator + L1 + L2 + gateway + engine。

    L2/L1 テストでは file_id を file_acls / acl_cache FK のために実在させる。
    """
    db_path = tmp_path / "test.db"
    _apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))
    # 1〜30 まで files を作っておく (各テストが使う file_id を網羅)
    file_ids = _insert_files(engine, count=30)

    gw = SqlAlchemyAclGateway(engine)
    l1 = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    l2 = L2AclCache(gw, clock=fake_clock, ttl_seconds=900)
    orch = AclCacheOrchestrator(l1=l1, l2=l2, gateway=gw)
    return orch, l1, l2, gw, file_ids


@pytest.mark.asyncio
async def test_resolve_uses_db_on_cold_start(orchestrator_setup) -> None:
    """L1/L2 cold start でも DB (file_acls) から BitMap を構築できる。"""
    orch, l1, _l2, gw, _file_ids = orchestrator_setup
    # file 1, 2 を allow、3 を deny にして DB へ
    gw.bulk_insert_file_acls(
        [
            FileAclInsert(file_id=1, sid="S-1", perm="allow"),
            FileAclInsert(file_id=2, sid="S-1", perm="allow"),
            FileAclInsert(file_id=3, sid="S-1", perm="deny"),
        ]
    )
    bm = await orch.resolve_visible_file_ids("S-1")
    assert set(bm) == {1, 2}
    # L1 にキャッシュされている
    assert l1.get_visible_file_ids("S-1") is not None


@pytest.mark.asyncio
async def test_resolve_uses_l2_when_warm(orchestrator_setup) -> None:
    """L2 にあれば DB を読まずにそこから BitMap 構築。"""
    orch, _l1, l2, _gw, _ = orchestrator_setup
    l2.put_many(
        [
            AclCacheEntry(sid="S-2", file_id=10, can_read=True),
            AclCacheEntry(sid="S-2", file_id=20, can_read=True),
            AclCacheEntry(sid="S-2", file_id=30, can_read=False),
        ]
    )
    bm = await orch.resolve_visible_file_ids("S-2")
    assert set(bm) == {10, 20}


@pytest.mark.asyncio
async def test_resolve_l1_hit_short_circuits(orchestrator_setup) -> None:
    """L1 ヒット時は build_fn を呼ばずに即返却。"""
    from pyroaring import BitMap

    orch, l1, _, _, _ = orchestrator_setup
    l1.put("S-3", BitMap([7]))
    bm = await orch.resolve_visible_file_ids("S-3")
    assert set(bm) == {7}


@pytest.mark.asyncio
async def test_resolve_returns_empty_when_no_acl(orchestrator_setup) -> None:
    """ACL が 1 件も無い SID は空 BitMap。"""
    orch, _, _, _, _ = orchestrator_setup
    bm = await orch.resolve_visible_file_ids("S-NEW")
    assert set(bm) == set()


@pytest.mark.asyncio
async def test_resolve_fail_closed_on_db_error(orchestrator_setup, monkeypatch) -> None:
    """DB 例外時は AclResolutionError + invalidation queue 投入。"""
    orch, _, _, gw, _ = orchestrator_setup

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(gw, "get_file_acls_for_sid", _boom)

    with pytest.raises(AclResolutionError):
        await orch.resolve_visible_file_ids("S-FAIL")

    pending = gw.count_pending_invalidations()
    assert pending >= 1


def test_invalidate_sid_clears_l1_and_l2(orchestrator_setup) -> None:
    """invalidate_sid は L1/L2 両方を即時クリア。"""
    from pyroaring import BitMap

    orch, l1, l2, _, _ = orchestrator_setup
    l1.put("S-1", BitMap([1]))
    l2.put_many([AclCacheEntry(sid="S-1", file_id=1, can_read=True)])

    orch.invalidate_sid("S-1")
    assert l1.get_visible_file_ids("S-1") is None
    assert l2.lookup("S-1", 1) is None


def test_invalidate_files_clears_l2_and_l1_all(orchestrator_setup) -> None:
    """invalidate_files は L2 を file_id 粒度で消し、L1 は全消し。"""
    from pyroaring import BitMap

    orch, l1, l2, _, _ = orchestrator_setup
    l1.put("S-1", BitMap([1, 2]))
    l1.put("S-2", BitMap([1]))
    l2.put_many(
        [
            AclCacheEntry(sid="S-1", file_id=1, can_read=True),
            AclCacheEntry(sid="S-2", file_id=1, can_read=True),
            AclCacheEntry(sid="S-1", file_id=2, can_read=True),
        ]
    )
    orch.invalidate_files([1])
    assert l1.size() == 0  # 全 SID 影響と見なし
    assert l2.lookup("S-1", 1) is None
    assert l2.lookup("S-1", 2) is True
