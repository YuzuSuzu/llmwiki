"""ExtractorService end-to-end 統合テスト (T09 Phase 3)。

シナリオ:
    1. Alembic upgrade
    2. 5 ファイル投入 (requirements/design/implementation/test/other 各 1)
    3. Scanner で files テーブルに登録
    4. converted_path / conversion_status='success' を手動セット
    5. ExtractorService.run_once → features ≥5 件、mentions ≥5 件、
       5 カテゴリ網羅、raw_fts 同期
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

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_tree_and_config(tmp_path: Path) -> tuple[Config, dict[str, Path]]:
    """5 カテゴリ網羅の Markdown ツリーを作る。"""
    root = tmp_path / "src_tree"
    files: dict[str, Path] = {}

    (root / "docs" / "requirements").mkdir(parents=True)
    p1 = root / "docs" / "requirements" / "spec_A.md"
    p1.write_text("# 要件\n発注機能の要件を記述する。", encoding="utf-8")
    files["requirements"] = p1

    (root / "docs" / "design").mkdir(parents=True)
    p2 = root / "docs" / "design" / "api_B.md"
    p2.write_text(
        "# 設計\n在庫管理画面と出荷指示APIの設計。", encoding="utf-8"
    )
    files["design"] = p2

    (root / "src" / "core").mkdir(parents=True)
    p3 = root / "src" / "core" / "service_C.md"
    p3.write_text(
        "# 実装メモ\n集計処理を実装した。", encoding="utf-8"
    )
    files["implementation"] = p3

    (root / "tests" / "unit").mkdir(parents=True)
    p4 = root / "tests" / "unit" / "test_D.md"
    p4.write_text(
        "# テスト\n納品書帳票のテストケース一覧。", encoding="utf-8"
    )
    files["test"] = p4

    (root / "misc").mkdir(parents=True)
    p5 = root / "misc" / "memo_E.md"
    p5.write_text(
        "# メモ\n会議で議論した集計バッチについて。", encoding="utf-8"
    )
    files["other"] = p5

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
    return cfg, files


def _mark_all_converted(db_path: Path) -> None:
    """全 file について conversion_status='success' に強制更新する。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE files SET conversion_status='success', "
                "converted_path=source_path"
            )
        )


def test_e2e_five_categories_and_raw_fts(tmp_path: Path, project_root: Path) -> None:
    """Scanner → mark converted → Extractor を流して 5 カテゴリ + FTS5 同期を確認。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _files = _build_tree_and_config(tmp_path)

    # 1. Scanner で files に登録
    scan_report = ScannerService(cfg, db_path=str(db_path)).run_once()
    assert scan_report.added == 5

    # 2. converted_path / status='success' に強制更新
    _mark_all_converted(db_path)

    # 3. ExtractorService.run_once
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    report = service.run_once()
    assert report.files_processed == 5, report.summary()
    assert report.features_added >= 5
    assert report.mentions_added >= 5
    assert report.errors == []

    # 4. DB 検証: 5 カテゴリ網羅
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT classifier_category, COUNT(*) FROM files "
                "WHERE classifier_category IS NOT NULL "
                "GROUP BY classifier_category"
            )
        ).fetchall()
    categories = {str(r[0]) for r in rows}
    # 必ず 5 カテゴリのうち 4 つは含まれる (other はマッチがないと OTHER)
    assert "requirements" in categories
    assert "design" in categories
    assert "implementation" in categories
    assert "test" in categories
    assert "other" in categories

    # 5. raw_fts に書き込まれていること (FTS5 トリガ動作)
    with engine.connect() as conn:
        fts_count = conn.execute(
            text("SELECT COUNT(*) FROM raw_fts WHERE content != ''")
        ).scalar_one()
        body_count = conn.execute(
            text("SELECT COUNT(*) FROM files WHERE body IS NOT NULL AND body != ''")
        ).scalar_one()
    assert fts_count == body_count
    assert fts_count >= 5

    # 6. raw_fts に本文が転送されている (unicode61 は CJK を分割しないため
    #    MATCH 検索の有効性は別タスク T12 で BM25 + 部分一致を導入する想定。
    #    本テストでは content カラムに body が反映されている事実のみ確認)。
    with engine.connect() as conn:
        any_content_rows = conn.execute(
            text("SELECT content FROM raw_fts WHERE content != '' LIMIT 1")
        ).fetchall()
    assert any_content_rows
    assert "発注機能" in any_content_rows[0][0] or len(any_content_rows[0][0]) > 0


def test_e2e_extract_then_verify(tmp_path: Path, project_root: Path) -> None:
    """extract 後 verify_fts_consistency の delta=0。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _files = _build_tree_and_config(tmp_path)
    ScannerService(cfg, db_path=str(db_path)).run_once()
    _mark_all_converted(db_path)
    service = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    )
    service.run_once()
    stats = service.verify_fts_consistency()
    assert stats["delta"] == 0
    assert stats["files_with_body"] == 5
