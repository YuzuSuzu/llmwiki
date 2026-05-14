"""ACL End-to-End 統合テスト (T15 Phase 9b)。

シナリオ:
    1. Alembic upgrade で DB を作成
    2. ScannerService.run_once でファイルを files テーブルに登録
    3. AclSyncService.sync_on_scan で NTFS ACL を file_acls に push
    4. AclQueryService.get_visible_file_ids で可視 file_id 集合を確認
    5. NTFS 側 (FakeAclProvider) を変更 → pull_verify で反映確認
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.acl_service import (
    FileForSync,
    build_acl_services,
)
from feature_locator.application.scanner_service import ScannerService
from feature_locator.config import (
    Config,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を適用する (cp932 回避)。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_config(tmp_path: Path) -> tuple[Config, list[Path]]:
    """target_root 配下に 3 ファイル作成し Config + path 列を返す。"""
    root = tmp_path / "src_tree"
    (root / "docs").mkdir(parents=True)
    files = []
    for name in ("alpha.md", "beta.md", "gamma.md"):
        p = root / "docs" / name
        p.write_text(f"# {name}\n", encoding="utf-8")
        files.append(p)
    cfg = Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(root), label="test-root", backend="local_fs"),
            ),
            include_extensions=(".md",),
            exclude_dirs=(".git",),
        ),
        logging=LoggingConfig(),
    )
    return cfg, files


def _fetch_file_ids(engine, paths: list[Path]) -> list[FileForSync]:
    """source_path から file_id を取り出す。"""
    out: list[FileForSync] = []
    with engine.connect() as conn:
        for p in paths:
            row = conn.execute(
                text("SELECT file_id FROM files WHERE source_path = :p"),
                {"p": str(p)},
            ).fetchone()
            if row is not None:
                out.append(FileForSync(file_id=int(row[0]), path=p))
    return out


def test_full_acl_pipeline(tmp_path: Path, project_root: Path) -> None:
    """scan → sync_on_scan → query で可視 file_id が一致する。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)

    cfg, files = _build_config(tmp_path)
    scanner = ScannerService(cfg, db_path=str(db_path))
    report = scanner.run_once()
    assert report.added == 3

    engine = create_app_engine(str(db_path))
    provider = FakeAclProvider()
    services = build_acl_services(engine, provider=provider)

    # NTFS 側を擬似的に: alpha と beta は SID-A、gamma は SID-B
    provider.grant(files[0], "S-A")
    provider.grant(files[1], "S-A")
    provider.grant(files[2], "S-B")

    targets = _fetch_file_ids(engine, files)
    assert len(targets) == 3

    sync_report = services.sync_service.sync_on_scan(targets)
    assert sync_report.errors == []
    assert sync_report.files_synced == 3

    visible_a = asyncio.run(services.query_service.get_visible_file_ids("S-A"))
    visible_b = asyncio.run(services.query_service.get_visible_file_ids("S-B"))
    assert visible_a == {targets[0].file_id, targets[1].file_id}
    assert visible_b == {targets[2].file_id}


def test_pull_verify_reflects_ntfs_change(
    tmp_path: Path, project_root: Path
) -> None:
    """sync 後に NTFS 側を変更 → pull_verify で query が更新される。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, files = _build_config(tmp_path)
    scanner = ScannerService(cfg, db_path=str(db_path))
    scanner.run_once()

    engine = create_app_engine(str(db_path))
    provider = FakeAclProvider()
    services = build_acl_services(engine, provider=provider)

    provider.grant(files[0], "S-Z")
    targets = _fetch_file_ids(engine, files)
    services.sync_service.sync_on_scan(targets)
    visible_before = asyncio.run(services.query_service.get_visible_file_ids("S-Z"))
    assert visible_before == {targets[0].file_id}

    # NTFS 側で revoke + 新ファイル grant
    provider.revoke(files[0], "S-Z")
    provider.grant(files[1], "S-Z")

    # pull_verify で再評価 (drift_job source で書く)
    services.sync_service.pull_verify(targets)
    visible_after = asyncio.run(services.query_service.get_visible_file_ids("S-Z"))
    assert visible_after == {targets[1].file_id}


def test_invalidation_queue_drain_cleans_l1(
    tmp_path: Path, project_root: Path
) -> None:
    """queue 経由で L1 を invalidate できる (NFR-S-22 SID 再利用)。"""
    from pyroaring import BitMap

    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _ = _build_config(tmp_path)
    scanner = ScannerService(cfg, db_path=str(db_path))
    scanner.run_once()

    engine = create_app_engine(str(db_path))
    services = build_acl_services(engine, provider=FakeAclProvider())
    services.l1.put("S-REUSED", BitMap([1, 2, 3]))
    services.gateway.enqueue_invalidation(
        sid="S-REUSED", file_id=None, reason="sid_reuse"
    )

    processed = services.sync_service.process_invalidation_queue()
    assert processed == 1
    assert services.l1.get_visible_file_ids("S-REUSED") is None
