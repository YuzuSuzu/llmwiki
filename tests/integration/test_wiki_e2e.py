"""Wiki end-to-end 統合テスト (T11 Phase 5)。

シナリオ:
    1. Alembic upgrade。
    2. Scanner → 7 ファイル投入 (test_similarity_e2e.py と同じ tree)。
    3. converted_path 強制 success + archive folder フラグ。
    4. Extractor → mentions 充填。
    5. SimilarityService.run_once → file_groups / cooccurrence / similarity。
    6. WikiService.run_once → features / folders / indexes / log 生成。

検証:
    - features/, folders/, indexes/ の Markdown が出る。
    - 発注機能ページに代表ファイル / 類似機能 / プロジェクト一覧が出る。
    - log.md に各 target が記録される。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.extractor_service import ExtractorService
from feature_locator.application.scanner_service import ScannerService
from feature_locator.application.similarity_service import SimilarityService
from feature_locator.application.wiki_service import WikiService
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
    cfg.set_main_option("script_location", str(project_root / "src/feature_locator/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_tree_and_config(tmp_path: Path) -> Config:
    """test_similarity_e2e.py と同じ 7 ファイル構成。"""
    root = tmp_path / "src_tree"

    (root / "docs" / "requirements").mkdir(parents=True)
    (root / "docs" / "requirements" / "A_要件_v1.md").write_text(
        "# 要件 v1\n発注機能の要件と在庫管理機能。", encoding="utf-8"
    )
    (root / "docs" / "requirements" / "A_要件_v2.md").write_text(
        "# 要件 v2\n発注機能の要件 (改訂)。", encoding="utf-8"
    )
    (root / "docs" / "requirements" / "A_要件_最新.md").write_text(
        "# 要件 最新\n発注機能の要件 (最新)。", encoding="utf-8"
    )

    (root / "docs" / "design").mkdir(parents=True)
    (root / "docs" / "design" / "A_設計.md").write_text(
        "# 設計\n発注機能の設計と在庫管理画面。", encoding="utf-8"
    )

    (root / "src" / "order").mkdir(parents=True)
    (root / "src" / "order" / "service.md").write_text(
        "# 実装\n発注機能のサービス。", encoding="utf-8"
    )

    (root / "tests" / "order").mkdir(parents=True)
    (root / "tests" / "order" / "test_order.md").write_text(
        "# テスト\n発注機能のテストケース。", encoding="utf-8"
    )

    (root / "old").mkdir(parents=True)
    (root / "old" / "A_要件_old.md").write_text("# 旧要件\n発注機能 (旧)。", encoding="utf-8")

    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(TargetRoot(path=str(root), label="ProjectA", backend="local_fs"),),
            include_extensions=(".md",),
            exclude_dirs=(".git",),
            old_archive_keywords=("old",),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(output_root=str(tmp_path / "raw")),
    )


def _force_converted_and_archive(db_path: Path) -> None:
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE files SET conversion_status='success',        converted_path=source_path")
        )
        conn.execute(
            text("UPDATE folders SET is_old_or_archive = 1  WHERE folder_path LIKE '%old%'")
        )


def test_wiki_e2e_full_pipeline(tmp_path: Path, project_root: Path) -> None:
    """Scanner → Extractor → Similarity → Wiki 全パイプライン。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg = _build_tree_and_config(tmp_path)

    # 1. Scanner
    scan_report = ScannerService(cfg, db_path=str(db_path)).run_once()
    assert scan_report.added == 7

    # 2. force converted + archive flag
    _force_converted_and_archive(db_path)

    # 3. Extractor
    extract_report = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    ).run_once()
    assert extract_report.files_processed == 7

    # 4. Similarity (file_groups + cooccurrence + similarity)
    sim_report = SimilarityService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    ).run_once()
    assert sim_report.errors == [], sim_report.summary()

    # 5. Wiki
    wiki_dir = tmp_path / "wiki"
    wiki_report = WikiService(cfg, db_path=str(db_path), wiki_dir=wiki_dir).run_once()
    assert wiki_report.errors == [], wiki_report.summary()
    assert wiki_report.features_rendered >= 1
    assert wiki_report.folders_rendered >= 1
    assert wiki_report.indexes_rendered >= 2

    # 出力構造の検証
    feature_files = list((wiki_dir / "features").glob("*.md"))
    folder_files = list((wiki_dir / "folders").glob("*.md"))
    assert feature_files, "features/ に Markdown が無い"
    assert folder_files, "folders/ に Markdown が無い"
    assert (wiki_dir / "indexes" / "feature_to_folder.md").is_file()
    assert (wiki_dir / "indexes" / "similar.md").is_file()
    assert (wiki_dir / "log.md").is_file()

    # 発注機能ページの内容
    haiyo = [p for p in feature_files if "発注機能" in p.name]
    assert haiyo, f"発注機能ページが無い: {[p.name for p in feature_files]}"
    md = haiyo[0].read_text(encoding="utf-8")
    assert "# 機能: 発注機能" in md
    assert "## 代表ファイル" in md
    assert "## 関連フォルダ" in md
    assert "## 類似機能" in md
    assert "## 根拠スニペット" in md
    assert "## プロジェクト一覧" in md
    # 索引にも発注機能が出ている
    idx_md = (wiki_dir / "indexes" / "feature_to_folder.md").read_text(encoding="utf-8")
    assert "発注機能" in idx_md
    # log.md に target=feature / target=folder の記録が残る
    log_text = (wiki_dir / "log.md").read_text(encoding="utf-8")
    assert "target=feature" in log_text
    assert "target=folder" in log_text
