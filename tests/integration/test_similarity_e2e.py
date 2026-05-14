"""Similarity end-to-end 統合テスト (T10 Phase 4)。

シナリオ:
    1. Alembic upgrade
    2. 7 ファイル投入 (A 機能の関連を 7 ファイル分作る)
    3. Scanner → 強制 conversion_status='success' → Extractor で
       feature_mentions を充填
    4. SimilarityService.run_once → file_groups / cooccurrence / similarity
    5. ImpactAnalysisService.analyze で categorized + archived 検証
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.extractor_service import ExtractorService
from feature_locator.application.impact_service import (
    ImpactAnalysisService,
    impact_report_to_json,
)
from feature_locator.application.scanner_service import ScannerService
from feature_locator.application.similarity_service import SimilarityService
from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.models.feature import FileCategory

pytestmark = pytest.mark.integration


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_tree_and_config(tmp_path: Path) -> tuple[Config, dict[str, Path]]:
    """7 ファイル配置: A 機能を全 7 ファイルで言及する。"""
    root = tmp_path / "src_tree"
    files: dict[str, Path] = {}

    # 要件 (3 ファイル: v1/v2/最新)
    (root / "docs" / "requirements").mkdir(parents=True)
    p1 = root / "docs" / "requirements" / "A_要件_v1.md"
    p1.write_text(
        "# 要件 v1\n発注機能の要件と在庫管理機能。", encoding="utf-8"
    )
    files["req_v1"] = p1

    p2 = root / "docs" / "requirements" / "A_要件_v2.md"
    p2.write_text(
        "# 要件 v2\n発注機能の要件 (改訂)。", encoding="utf-8"
    )
    files["req_v2"] = p2

    p3 = root / "docs" / "requirements" / "A_要件_最新.md"
    p3.write_text(
        "# 要件 最新\n発注機能の要件 (最新)。", encoding="utf-8"
    )
    files["req_latest"] = p3

    # 設計
    (root / "docs" / "design").mkdir(parents=True)
    p4 = root / "docs" / "design" / "A_設計.md"
    p4.write_text(
        "# 設計\n発注機能の設計と在庫管理画面。", encoding="utf-8"
    )
    files["design"] = p4

    # 実装
    (root / "src" / "order").mkdir(parents=True)
    p5 = root / "src" / "order" / "service.md"
    p5.write_text(
        "# 実装\n発注機能のサービス。", encoding="utf-8"
    )
    files["impl"] = p5

    # テスト
    (root / "tests" / "order").mkdir(parents=True)
    p6 = root / "tests" / "order" / "test_order.md"
    p6.write_text(
        "# テスト\n発注機能のテストケース。", encoding="utf-8"
    )
    files["test"] = p6

    # 旧 archive
    (root / "old").mkdir(parents=True)
    p7 = root / "old" / "A_要件_old.md"
    p7.write_text(
        "# 旧要件\n発注機能 (旧)。", encoding="utf-8"
    )
    files["archive"] = p7

    cfg = Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(root), label="ProjectA", backend="local_fs"),
            ),
            include_extensions=(".md",),
            exclude_dirs=(".git",),
            old_archive_keywords=("old",),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(output_root=str(tmp_path / "raw")),
    )
    return cfg, files


def _mark_all_converted_with_archive_flag(db_path: Path) -> None:
    """全 file について conversion_status='success' + archive folder フラグを立てる。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE files SET conversion_status='success', "
                "       converted_path=source_path"
            )
        )
        # /old/ を含むフォルダを archive 扱いに
        conn.execute(
            text(
                "UPDATE folders SET is_old_or_archive = 1 "
                " WHERE folder_path LIKE '%old%' OR folder_path LIKE '%/old'"
            )
        )


def test_e2e_similarity_and_impact(tmp_path: Path, project_root: Path) -> None:
    """7 ファイル投入 → similarity → impact-analysis のフルパス。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    cfg, _files = _build_tree_and_config(tmp_path)

    # 1. Scanner → 7 ファイル登録
    scan_report = ScannerService(cfg, db_path=str(db_path)).run_once()
    assert scan_report.added == 7

    # 2. converted_path 強制更新 + archive folder フラグ
    _mark_all_converted_with_archive_flag(db_path)

    # 3. Extractor (mentions 充填)
    extract_report = ExtractorService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    ).run_once()
    assert extract_report.files_processed == 7
    assert extract_report.features_added >= 1

    # 発注機能 feature が登録されている事を確認
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        feat_a_row = conn.execute(
            text("SELECT feature_id FROM features WHERE canonical_name = '発注機能'")
        ).fetchone()
    assert feat_a_row is not None
    feat_a_id = int(feat_a_row[0])

    # 4. SimilarityService.run_once
    sim_report = SimilarityService(
        cfg,
        db_path=str(db_path),
        dict_path=project_root / "config/dict/general.yaml",
    ).run_once()
    assert sim_report.errors == [], sim_report.summary()
    # 要件 3 ファイルがグループ化される
    assert sim_report.groups_created >= 1
    assert sim_report.cooccurrence_pairs >= 1
    assert sim_report.similarity_pairs >= 1

    # 5. ImpactAnalysisService.analyze
    impact = ImpactAnalysisService(db_path=str(db_path))
    report = impact.analyze(feat_a_id)
    assert report.feature_name == "発注機能"

    # 5a. 5 カテゴリ key が全部揃う
    assert set(report.categorized.keys()) == set(FileCategory)

    # 5b. requirements / design / implementation / test に該当ファイルあり
    req = report.categorized[FileCategory.REQUIREMENTS]
    assert len(req) >= 2  # v1 + v2 + 最新 のうち少なくとも 2
    design = report.categorized[FileCategory.DESIGN]
    assert any("A_設計" in r.path for r in design)
    impl = report.categorized[FileCategory.IMPLEMENTATION]
    assert any("service" in r.path for r in impl)
    tests_refs = report.categorized[FileCategory.TEST]
    assert any("test_order" in r.path for r in tests_refs)

    # 5c. archive ファイル分離
    assert any("A_要件_old" in r.path for r in report.archived)

    # 5d. JSON 化が壊れない
    payload = impact_report_to_json(report)
    assert payload["feature_id"] == feat_a_id
    assert isinstance(payload["co_occurring"], list)
