"""ConverterService end-to-end 統合テスト (T08 Phase 2)。

Alembic マイグレーションを一時 DB に適用し、ScannerService → ConverterService
の連結が動くことを検証する。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.converter_service import ConverterService
from feature_locator.application.scanner_service import ScannerService
from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine

pytestmark = pytest.mark.integration

_MARKITDOWN_AVAILABLE = importlib.util.find_spec("markitdown") is not None
_OPENPYXL_AVAILABLE = importlib.util.find_spec("openpyxl") is not None
_DOCX_AVAILABLE = importlib.util.find_spec("docx") is not None


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic migration を一時 DB に適用する。"""
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(alembic_cfg, "head")


def _build_config(tmp_path: Path) -> Config:
    """tmp ディレクトリを root にした 5 ファイル混在 Config を組み立てる。"""
    root = tmp_path / "src_tree"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "spec.md").write_text(
        "# spec\n機能仕様A\n", encoding="utf-8"
    )
    (root / "docs" / "notes.txt").write_bytes("メモ\n".encode("cp932"))
    (root / "docs" / "list.csv").write_text(
        "header1,header2\na,b\n", encoding="utf-8"
    )
    if _OPENPYXL_AVAILABLE:
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "feature"
        ws["A2"] = "明細登録"
        wb.save(root / "docs" / "data.xlsx")
    if _DOCX_AVAILABLE:
        import docx

        doc = docx.Document()
        doc.add_paragraph("design document content")
        doc.save(root / "docs" / "design.docx")

    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(root), label="test-root", backend="local_fs"),
            ),
            include_extensions=(".md", ".txt", ".csv", ".xlsx", ".docx"),
            exclude_dirs=(".git", "node_modules"),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(
            use_markitdown=True,
            max_file_mb=100,
            on_error="record_and_skip",
            output_root=str(tmp_path / "raw"),
        ),
    )


def test_scan_then_convert_e2e(tmp_path: Path, project_root: Path) -> None:
    """Scanner → Converter を順に流して files / converted_path を検証する。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_config(tmp_path)

    # Scanner
    scanner = ScannerService(cfg, db_path=str(db_path))
    scan_report = scanner.run_once()
    assert scan_report.errors == []
    assert scan_report.added >= 3  # 最低でも md/txt/csv は入る

    # Converter
    converter = ConverterService(cfg, db_path=str(db_path))
    conv_report = converter.run_once()

    # 少なくともテキスト系 3 ファイルは変換される
    assert conv_report.converted >= 3, conv_report.summary()
    # 出力ディレクトリに manifest が存在する
    manifest = Path(cfg.conversion.output_root) / "manifest.jsonl"
    assert manifest.exists()

    # DB 検証
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        success_count = conn.execute(
            text("SELECT COUNT(*) FROM files WHERE conversion_status = 'success'")
        ).scalar_one()
        pending_count = conn.execute(
            text("SELECT COUNT(*) FROM files WHERE conversion_status = 'pending'")
        ).scalar_one()
    assert success_count >= 3
    # pending は残らない (全部処理されている)
    assert pending_count == 0


def test_run_once_idempotent_no_double_convert(tmp_path: Path, project_root: Path) -> None:
    """2 回 run_once しても再変換されないこと (success は対象外)。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_config(tmp_path)

    ScannerService(cfg, db_path=str(db_path)).run_once()
    service = ConverterService(cfg, db_path=str(db_path))
    first = service.run_once()
    second = service.run_once()

    assert first.converted >= 1
    assert second.converted == 0
    assert second.failed == 0
    assert second.skipped == 0
