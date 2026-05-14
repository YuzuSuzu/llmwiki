"""ExtractorService の unit tests (T09 Phase 3)。

In-memory に近い動作確認のため一時 DB に Alembic を適用し、
``ScannerService`` → 手動 conversion_status='success' 反映 →
``ExtractorService.run_once`` の経路をテストする。

NFR-R-01: 1 ファイル失敗で全体停止しないことを ``read_body`` をパッチして検証。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.extractor_service import ExtractorService
from feature_locator.application.scanner_service import ScannerService
from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic upgrade。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_config(tmp_path: Path, *, with_files: bool = True) -> tuple[Config, Path]:
    """tmp_path に 2 ファイル作って Config を返す。"""
    root = tmp_path / "src_tree"
    if with_files:
        (root / "docs" / "requirements").mkdir(parents=True)
        (root / "docs" / "requirements" / "spec.md").write_text(
            "# spec\n発注機能の要件。", encoding="utf-8"
        )
        (root / "docs" / "design").mkdir(parents=True)
        (root / "docs" / "design" / "api.md").write_text(
            "# api\n在庫管理画面を提供する。", encoding="utf-8"
        )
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
        conversion=ConversionConfig(
            output_root=str(tmp_path / "raw"),
        ),
    )
    return cfg, root


def _mark_converted(db_path: Path, converted_files: dict[int, Path]) -> None:
    """各 file_id について converted_path / status='success' に強制更新する。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        for file_id, src in converted_files.items():
            # converted_path には src と同じ Markdown を書く (テスト目的)
            conn.execute(
                text(
                    "UPDATE files SET conversion_status='success', "
                    "converted_path=:cp WHERE file_id=:fid"
                ),
                {"cp": str(src), "fid": file_id},
            )


def _get_file_ids(db_path: Path) -> list[int]:
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT file_id FROM files ORDER BY file_id")).fetchall()
    return [int(r[0]) for r in rows]


def _get_file_id_path_map(db_path: Path) -> dict[int, Path]:
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT file_id, source_path FROM files ORDER BY file_id")
        ).fetchall()
    return {int(r[0]): Path(str(r[1])) for r in rows}


@pytest.fixture()
def prepared_db(tmp_path: Path, project_root: Path):
    """scan 済 + conversion_status='success' に手動更新済の DB を返す。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _root = _build_config(tmp_path)
    ScannerService(cfg, db_path=str(db_path)).run_once()
    fid_map = _get_file_id_path_map(db_path)
    _mark_converted(db_path, fid_map)
    return db_path, cfg, fid_map


def test_run_once_extracts_features(prepared_db, project_root: Path) -> None:
    """run_once で features / mentions が増えること。"""
    db_path, cfg, _fid_map = prepared_db
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    report = service.run_once()
    assert report.files_processed >= 2
    assert report.features_added >= 2
    assert report.mentions_added >= 2
    assert report.errors == []


def test_run_once_writes_body_to_files(prepared_db, project_root: Path) -> None:
    """run_once で files.body が反映され、raw_fts もトリガ同期される。"""
    db_path, cfg, _fid_map = prepared_db
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    service.run_once()
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        body_count = conn.execute(
            text("SELECT COUNT(*) FROM files WHERE body IS NOT NULL AND body != ''")
        ).scalar_one()
        fts_count = conn.execute(
            text("SELECT COUNT(*) FROM raw_fts WHERE content != ''")
        ).scalar_one()
    assert body_count >= 2
    # FTS5 トリガで raw_fts も同期される (delta=0)
    assert body_count == fts_count


def test_run_once_idempotent(prepared_db, project_root: Path) -> None:
    """2 回目の run_once では body NULL のファイルが無いので 0 件。"""
    db_path, cfg, _fid_map = prepared_db
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    first = service.run_once()
    second = service.run_once()
    assert first.files_processed >= 2
    assert second.files_processed == 0


def test_run_once_per_file_failure_does_not_abort(
    prepared_db, project_root: Path, monkeypatch
) -> None:
    """1 ファイル分類で例外 → 全体は止まらない (NFR-R-01)。"""
    db_path, cfg, _fid_map = prepared_db

    from feature_locator.application import extractor_service as svc_mod

    real_read = svc_mod._read_body
    call_count = {"n": 0}

    def flaky_read(path):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("simulated read failure")
        return real_read(path)

    monkeypatch.setattr(svc_mod, "_read_body", flaky_read)

    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    report = service.run_once()
    # 1 件失敗、もう 1 件以上は処理される
    assert len(report.errors) >= 1
    assert report.files_processed >= 1


def test_verify_fts_consistency(prepared_db, project_root: Path) -> None:
    """整合性チェック: extract 後 raw_fts と files.body の delta は 0。"""
    db_path, cfg, _fid_map = prepared_db
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    service.run_once()
    stats = service.verify_fts_consistency()
    assert stats["delta"] == 0
    assert stats["files_with_body"] >= 2


def test_run_once_no_pending_short_circuit(
    tmp_path: Path, project_root: Path
) -> None:
    """body が無く success ファイルも無い場合は即 return。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _ = _build_config(tmp_path, with_files=False)
    # ファイル無しなので scan しても 0 件
    ScannerService(cfg, db_path=str(db_path)).run_once()

    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    report = service.run_once()
    assert report.files_processed == 0
    assert report.features_added == 0
    assert report.mentions_added == 0
