"""ScannerService end-to-end 統合テスト (T06 Phase 1)。

Alembic マイグレーションを一時 DB に適用し、ScannerService.run_once が
files / folders / change_log を正しく更新できることを検証する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.scanner_service import ScannerService
from feature_locator.config import (
    Config,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を一時 DB に適用する。

    Notes:
        Windows の cp932 locale で UTF-8 コメントを含む ``alembic.ini`` を
        読み込めない問題があるため、``AlembicConfig`` を空でインスタンス化し
        ``set_main_option`` だけで構成する。
    """
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    alembic_cfg.set_main_option(
        "sqlalchemy.url", f"sqlite:///{db_path.as_posix()}"
    )
    command.upgrade(alembic_cfg, "head")


def _build_config(tmp_path: Path) -> Config:
    """tmp ディレクトリを target_root にした Config を組み立てる。"""
    root = tmp_path / "src_tree"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "Akari_kinou.md").write_text(
        "# Akari kinou\nshinsei touroku\n", encoding="utf-8"
    )
    (root / "docs" / "Botan_gamen.md").write_text(
        "# Botan gamen\nhyouji henkou\n", encoding="utf-8"
    )

    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(root), label="test-root", backend="local_fs"),
            ),
            include_extensions=(".md", ".txt"),
            exclude_dirs=(".git", "node_modules"),
        ),
        logging=LoggingConfig(),
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_run_once_inserts_added_files(tmp_path: Path, project_root: Path) -> None:
    """新規 2 ファイルを scan して files テーブルに 2 行入ること。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_config(tmp_path)

    service = ScannerService(cfg, db_path=str(db_path))
    report = service.run_once()

    assert report.added == 2, report.summary()
    assert report.modified == 0
    assert report.deleted == 0
    assert report.errors == []

    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        files_count = conn.execute(text("SELECT COUNT(*) FROM files")).scalar_one()
        folders_count = conn.execute(text("SELECT COUNT(*) FROM folders")).scalar_one()
        change_count = conn.execute(text("SELECT COUNT(*) FROM change_log")).scalar_one()
    assert files_count == 2
    assert folders_count >= 1
    assert change_count == 2


def test_run_once_detects_modifications(tmp_path: Path, project_root: Path) -> None:
    """同じ root に対して 2 回 scan、2 回目は modified が出る。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_config(tmp_path)
    service = ScannerService(cfg, db_path=str(db_path))

    # 1 回目: added
    first = service.run_once()
    assert first.added == 2

    # 内容変更 + mtime 更新
    target = Path(cfg.scan.target_roots[0].path) / "docs" / "Akari_kinou.md"
    target.write_text("# Akari kinou updated\nshinsei touroku\n", encoding="utf-8")

    # 2 回目: 1 件 modified + 1 件 unchanged
    second = service.run_once()
    assert second.modified == 1, second.summary()
    assert second.added == 0
    assert second.deleted == 0


def test_run_once_marks_deleted(tmp_path: Path, project_root: Path) -> None:
    """ファイルを削除すると 2 回目で deleted 分類されること。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_config(tmp_path)
    service = ScannerService(cfg, db_path=str(db_path))

    first = service.run_once()
    assert first.added == 2

    target = Path(cfg.scan.target_roots[0].path) / "docs" / "Botan_gamen.md"
    target.unlink()

    second = service.run_once()
    assert second.deleted == 1
    assert second.modified == 0
    assert second.added == 0

    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        deleted_count = conn.execute(
            text("SELECT COUNT(*) FROM files WHERE status = 'deleted'")
        ).scalar_one()
    assert deleted_count == 1


def test_run_once_loads_config_from_yaml(tmp_path: Path, project_root: Path) -> None:
    """YAML パス経由のファクトリが動作すること (CLI 経路を模擬)。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)

    # YAML を生成
    root = tmp_path / "yaml_tree"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "demo.md").write_text("# demo\n", encoding="utf-8")

    yaml_path = tmp_path / "dummy.yaml"
    yaml_path.write_text(
        f"""
scan:
  target_roots:
    - path: "{root.as_posix()}"
      label: "yaml-test"
      backend: "local_fs"
  include_extensions:
    - ".md"
  exclude_dirs:
    - ".git"
logging:
  level: "INFO"
""",
        encoding="utf-8",
    )

    service = ScannerService.from_config_path(yaml_path, db_path=str(db_path))
    report = service.run_once()
    assert report.added == 1
    assert report.roots_scanned == [root.as_posix()] or report.roots_scanned == [
        str(root)
    ]
