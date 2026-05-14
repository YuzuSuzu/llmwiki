"""L2AclCache 単体テスト (T15 Phase 9b、SQLite in-tmp で実行)。"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.acl.db_gateways import SqlAlchemyAclGateway
from feature_locator.db.connection import create_app_engine
from feature_locator.db.raw.acl_repo import AclCacheEntry
from feature_locator.infrastructure.cache.l2_acl_cache import L2AclCache

from .conftest import FakeClock


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を tmp DB に適用する (cp932 回避)。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_file(engine, file_id: int = 1, path: str = "/tmp/a.txt") -> int:
    """``files`` テーブルに 1 行入れる (ACL FK 用)。"""
    from sqlalchemy import text

    parent = str(Path(path).parent)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO folders (folder_path, label) "
                "VALUES (:p, 'test')"
            ),
            {"p": parent},
        )
        folder_id = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path = :p"),
            {"p": parent},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO files (file_id, source_path, folder_id, file_name, extension, status) "
                "VALUES (:fid, :p, :folder, :name, :ext, 'active')"
            ),
            {
                "fid": file_id,
                "p": path,
                "folder": folder_id,
                "name": Path(path).name,
                "ext": Path(path).suffix.lstrip("."),
            },
        )
    return file_id


@pytest.fixture
def l2_cache(
    tmp_path: Path,
    project_root: Path,
    fake_clock: FakeClock,
) -> tuple[L2AclCache, SqlAlchemyAclGateway]:
    """準備された L2 + Gateway。"""
    db_path = tmp_path / "test.db"
    _apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))
    _insert_file(engine, 1, "/tmp/a.txt")
    _insert_file(engine, 2, "/tmp/b.txt")
    gw = SqlAlchemyAclGateway(engine)
    cache = L2AclCache(gw, clock=fake_clock, ttl_seconds=900)
    return cache, gw


def test_lookup_miss_returns_none(l2_cache) -> None:
    """未登録の (sid, file_id) は None。"""
    cache, _ = l2_cache
    assert cache.lookup("S-1", 1) is None


def test_put_then_lookup(l2_cache) -> None:
    """put_many 後の lookup は can_read を返す。"""
    cache, _ = l2_cache
    cache.put_many([AclCacheEntry(sid="S-1", file_id=1, can_read=True)])
    assert cache.lookup("S-1", 1) is True


def test_lookup_many_bulk(l2_cache) -> None:
    """lookup_many は dict 形式で返す。"""
    cache, _ = l2_cache
    cache.put_many(
        [
            AclCacheEntry(sid="S-1", file_id=1, can_read=True),
            AclCacheEntry(sid="S-1", file_id=2, can_read=False),
        ]
    )
    hits = cache.lookup_many("S-1", [1, 2, 3])
    assert hits == {1: True, 2: False}


def test_ttl_expiry_drops_entries(tmp_path: Path, project_root: Path) -> None:
    """TTL を超えると lookup は None を返す (Clock 進行)。"""
    db_path = tmp_path / "test.db"
    _apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))
    _insert_file(engine, 1, "/tmp/a.txt")
    clock = FakeClock()
    cache = L2AclCache(SqlAlchemyAclGateway(engine), clock=clock, ttl_seconds=60)

    cache.put_many([AclCacheEntry(sid="S-1", file_id=1, can_read=True)])
    # SQLite の CURRENT_TIMESTAMP は real time、FakeClock は now() のみ進める
    # → FakeClock を put 後の DB 時刻より大きく進めれば TTL 切れと判定される
    import datetime as _dt

    clock._now = _dt.datetime.utcnow() + _dt.timedelta(seconds=120)
    assert cache.lookup("S-1", 1) is None


def test_lookup_visible_file_ids_filters_deny(l2_cache) -> None:
    """can_read=False は visible に含まれない。"""
    cache, _ = l2_cache
    cache.put_many(
        [
            AclCacheEntry(sid="S-1", file_id=1, can_read=True),
            AclCacheEntry(sid="S-1", file_id=2, can_read=False),
        ]
    )
    visible = cache.lookup_visible_file_ids("S-1")
    assert visible == [1]


def test_invalidate_sid_removes_all(l2_cache) -> None:
    """invalidate_sid で当該 SID の行は全削除。"""
    cache, _ = l2_cache
    cache.put_many(
        [
            AclCacheEntry(sid="S-1", file_id=1, can_read=True),
            AclCacheEntry(sid="S-1", file_id=2, can_read=True),
        ]
    )
    removed = cache.invalidate_sid("S-1")
    assert removed == 2
    assert cache.lookup("S-1", 1) is None


def test_invalidate_files_removes_target(l2_cache) -> None:
    """invalidate_files は file_id に紐づく行を削除。"""
    cache, _ = l2_cache
    cache.put_many(
        [
            AclCacheEntry(sid="S-1", file_id=1, can_read=True),
            AclCacheEntry(sid="S-2", file_id=1, can_read=True),
            AclCacheEntry(sid="S-1", file_id=2, can_read=True),
        ]
    )
    removed = cache.invalidate_files([1])
    assert removed == 2
    assert cache.lookup("S-1", 2) is True


def test_invalid_ttl_raises(tmp_path: Path, project_root: Path) -> None:
    """ttl_seconds<=0 は ValueError。"""
    db_path = tmp_path / "test.db"
    _apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))
    gw = SqlAlchemyAclGateway(engine)
    with pytest.raises(ValueError):
        L2AclCache(gw, clock=FakeClock(), ttl_seconds=0)
