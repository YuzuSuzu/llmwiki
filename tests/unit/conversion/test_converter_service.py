"""``application.converter_service`` ユニットテスト (T08 Phase 2)。

In-memory sqlite に手動で files / folders を投入して ConverterService を
動かす。Converter は ``_StubConverter`` に差し替え、成功 / 失敗 / too_large /
unsupported をシナリオで検証する。
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.application.converter_service import (
    BYTES_PER_MB,
    ConverterService,
)
from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
)
from feature_locator.scanner.staging import StagingArea

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _create_minimal_schema(engine: Engine) -> None:
    """テスト用の最小限の files / folders スキーマだけ流し込む。

    本番は Alembic で全 16 テーブル + FTS5 を作るが、ユニットテストでは
    依存最小の 2 テーブルだけ手動 DDL する。
    """
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE folders (
                    folder_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    folder_path TEXT NOT NULL UNIQUE,
                    label TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE files (
                    file_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_path TEXT NOT NULL UNIQUE,
                    converted_path TEXT,
                    folder_id INTEGER NOT NULL,
                    file_name TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    size_bytes INTEGER,
                    modified_at TEXT,
                    sha256 TEXT,
                    body TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    conversion_status TEXT NOT NULL DEFAULT 'pending',
                    conversion_error TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (folder_id) REFERENCES folders(folder_id)
                )
                """
            )
        )


def _insert_file(
    engine: Engine,
    *,
    source_path: str,
    folder_path: str = "C:\\test",
    extension: str = ".md",
    size: int = 100,
    conversion_status: str = "pending",
) -> int:
    """テスト用に 1 行投入し file_id を返す。"""
    with engine.begin() as conn:
        folder_row = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path = :p"),
            {"p": folder_path},
        ).fetchone()
        if folder_row is None:
            folder_id = conn.execute(
                text(
                    "INSERT INTO folders (folder_path, label) VALUES (:p, 'test') "
                    "RETURNING folder_id"
                ),
                {"p": folder_path},
            ).scalar_one()
        else:
            folder_id = folder_row[0]

        file_id = conn.execute(
            text(
                """
                INSERT INTO files (
                    source_path, folder_id, file_name, extension, size_bytes,
                    modified_at, sha256, status, conversion_status
                ) VALUES (
                    :sp, :fid, :name, :ext, :size, '2026-01-01T00:00:00',
                    'dummy_sha', 'active', :cs
                ) RETURNING file_id
                """
            ),
            {
                "sp": source_path,
                "fid": folder_id,
                "name": Path(source_path).name,
                "ext": extension,
                "size": size,
                "cs": conversion_status,
            },
        ).scalar_one()
    return int(file_id)


def _make_config(tmp_path: Path, *, max_file_mb: int = 100) -> Config:
    """単体テスト用の Config を生成する。"""
    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(tmp_path), label="t", backend="local_fs"),
            ),
            include_extensions=(".md",),
            exclude_dirs=(),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(
            use_markitdown=False,
            max_file_mb=max_file_mb,
            on_error="record_and_skip",
            output_root=str(tmp_path / "raw"),
        ),
    )


class _StubConverter:
    """成功/失敗を制御できるテスト用 Converter。"""

    def __init__(self, success: bool, error_kind: ConversionErrorKind | None = None) -> None:
        self._success = success
        self._error_kind = error_kind
        self.calls: list[Path] = []

    def supports(self, extension: str) -> bool:
        return True

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        self.calls.append(source_path)
        if self._success:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text("# md\n", encoding="utf-8")
            return ConversionResult(success=True, output_bytes=5)
        return ConversionResult(
            success=False,
            error_kind=self._error_kind or ConversionErrorKind.EXTRACTION_FAILED,
            error_message="stub failure",
        )


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    db_path = tmp_path / "unit.db"
    eng = create_app_engine(str(db_path))
    _create_minimal_schema(eng)
    return eng


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_run_once_no_pending_returns_empty(tmp_path: Path, engine: Engine) -> None:
    cfg = _make_config(tmp_path)
    service = ConverterService(
        cfg,
        db_path=str(engine.url.database),
        converter=_StubConverter(success=True),
        staging=StagingArea(tmp_path / "stage"),
    )
    report = service.run_once()
    assert report.converted == 0
    assert report.failed == 0
    assert report.skipped == 0


def test_run_once_success_path(tmp_path: Path, engine: Engine) -> None:
    src = tmp_path / "real.md"
    src.write_text("# hello\n", encoding="utf-8")
    _insert_file(engine, source_path=str(src), extension=".md", size=src.stat().st_size)

    cfg = _make_config(tmp_path)
    stub = _StubConverter(success=True)
    service = ConverterService(
        cfg,
        db_path=str(engine.url.database),
        converter=stub,
        staging=StagingArea(tmp_path / "stage"),
    )
    report = service.run_once()

    assert report.converted == 1, report.summary()
    assert report.failed == 0
    assert len(stub.calls) == 1

    # DB 確認: conversion_status=success / converted_path 設定済
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT conversion_status, converted_path FROM files")
        ).fetchone()
    assert row is not None
    assert row[0] == "success"
    assert row[1] is not None
    assert row[1].endswith(".md")

    # manifest 出力検証
    manifest = Path(cfg.conversion.output_root) / "manifest.jsonl"
    assert manifest.exists()
    line = manifest.read_text(encoding="utf-8").strip()
    payload = json.loads(line)
    assert payload["status"] == "success"
    assert payload["run_id"].startswith("conv-")


def test_run_once_failed_path_recorded(tmp_path: Path, engine: Engine) -> None:
    src = tmp_path / "broken.md"
    src.write_text("dummy", encoding="utf-8")
    _insert_file(engine, source_path=str(src), extension=".md", size=5)

    cfg = _make_config(tmp_path)
    stub = _StubConverter(success=False, error_kind=ConversionErrorKind.EXTRACTION_FAILED)
    service = ConverterService(
        cfg,
        db_path=str(engine.url.database),
        converter=stub,
        staging=StagingArea(tmp_path / "stage"),
    )
    report = service.run_once()

    assert report.converted == 0
    assert report.failed == 1
    assert report.errors[0]["error_kind"] == ConversionErrorKind.EXTRACTION_FAILED.value

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT conversion_status, conversion_error, converted_path FROM files")
        ).fetchone()
    assert row is not None
    assert row[0] == "failed"
    assert row[1] == ConversionErrorKind.EXTRACTION_FAILED.value
    assert row[2] is None


def test_run_once_too_large_skipped(tmp_path: Path, engine: Engine) -> None:
    # 物理サイズ > 1 MB のファイルを用意し、max_file_mb=1 で skip させる
    src = tmp_path / "big.md"
    src.write_bytes(b"x" * (2 * BYTES_PER_MB))
    _insert_file(
        engine,
        source_path=str(src),
        extension=".md",
        size=src.stat().st_size,
    )

    cfg = _make_config(tmp_path, max_file_mb=1)
    stub = _StubConverter(success=True)
    service = ConverterService(
        cfg,
        db_path=str(engine.url.database),
        converter=stub,
        staging=StagingArea(tmp_path / "stage"),
    )
    report = service.run_once()

    assert report.converted == 0
    assert report.skipped == 1
    # too_large は converter を呼ばない
    assert stub.calls == []

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT conversion_status FROM files")
        ).fetchone()
    assert row is not None
    assert row[0] == "too_large"


def test_run_once_retryable_status_is_picked_up(tmp_path: Path, engine: Engine) -> None:
    src = tmp_path / "retry.md"
    src.write_text("retry me", encoding="utf-8")
    _insert_file(
        engine,
        source_path=str(src),
        extension=".md",
        size=8,
        conversion_status="failed_retryable",
    )

    cfg = _make_config(tmp_path)
    stub = _StubConverter(success=True)
    service = ConverterService(
        cfg,
        db_path=str(engine.url.database),
        converter=stub,
        staging=StagingArea(tmp_path / "stage"),
    )
    report = service.run_once()
    assert report.converted == 1


def test_config_default_conversion_output_root(tmp_path: Path) -> None:
    """``ConversionConfig`` の既定値が想定通り。"""
    cfg = _make_config(tmp_path)
    assert cfg.conversion.use_markitdown is False  # この fixture では明示 False
    # 別途 default も確認
    default = replace(cfg, conversion=ConversionConfig())
    assert default.conversion.max_file_mb == 100
    assert default.conversion.on_error == "record_and_skip"
    assert default.conversion.output_root == "state/raw/converted"


def test_coerce_conversion_rejects_non_positive_max_file_mb() -> None:
    """Major-5: ``max_file_mb`` が 0 / 負値の YAML は ValueError で fail-fast。"""
    from feature_locator.config import _coerce_conversion

    with pytest.raises(ValueError, match="max_file_mb must be > 0"):
        _coerce_conversion({"max_file_mb": 0})
    with pytest.raises(ValueError, match="max_file_mb must be > 0"):
        _coerce_conversion({"max_file_mb": -1})
    # 正の値は通る
    cfg = _coerce_conversion({"max_file_mb": 50})
    assert cfg.max_file_mb == 50
