"""``WikiService.run_once`` の単体テスト (T11 Phase 5)。

検証観点:
    - Alembic upgrade 済 DB に minimum data を投入し、run_once で
      features / folders / indexes / log が atomic に生成される。
    - 1 ページの render が失敗しても、他は継続される (NFR-R-01)。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.wiki_service import WikiService
from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.models.wiki import (
    WikiPage,
    WikiRenderTarget,
)


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(project_root / "src/feature_locator/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _build_minimal_config(tmp_path: Path) -> Config:
    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(TargetRoot(path=str(tmp_path), label="ProjectA", backend="local_fs"),),
            include_extensions=(".md",),
            exclude_dirs=(".git",),
            old_archive_keywords=("old",),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(output_root=str(tmp_path / "raw")),
    )


def _seed_minimum_data(db_path: Path) -> tuple[int, int]:
    """``folders`` 1 件 + ``files`` 1 件 + ``features`` 1 件 + ``mentions`` 1 件。

    Returns:
        (feature_id, folder_id)。
    """
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO folders (folder_path, label, folder_type, "
                "                     summary_short, main_topics, is_old_or_archive) "
                "VALUES ('/p/A/design', 'team-A', 'design', '設計フォルダ', "
                "        '発注 / 在庫', 0)"
            )
        )
        folder_id = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path='/p/A/design'")
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO files (source_path, folder_id, file_name, extension, "
                "                   status, conversion_status, classifier_category, "
                "                   modified_at) "
                "VALUES ('/p/A/design/A_設計.md', :fid, 'A_設計.md', 'md', "
                "        'active', 'success', 'design', '2026-04-22 09:00:00')"
            ),
            {"fid": folder_id},
        )
        file_id = conn.execute(
            text("SELECT file_id FROM files WHERE source_path='/p/A/design/A_設計.md'")
        ).scalar_one()
        conn.execute(
            text("INSERT INTO features (canonical_name, feature_type) VALUES ('発注機能', '機能')")
        )
        feature_id = conn.execute(
            text("SELECT feature_id FROM features WHERE canonical_name='発注機能'")
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO feature_aliases (feature_id, alias, source) "
                "VALUES (:fid, '発注', 'rule')"
            ),
            {"fid": feature_id},
        )
        conn.execute(
            text(
                "INSERT INTO feature_mentions (feature_id, alias, file_id, folder_path, "
                "                              hit_count, confidence, snippet, "
                "                              classifier_category, detected_by) "
                "VALUES (:fid, '発注機能', :file, '/p/A/design', 1, 1.0, "
                "        '発注機能では...', 'design', 'keyword')"
            ),
            {"fid": feature_id, "file": file_id},
        )
    return int(feature_id), int(folder_id)


@pytest.fixture()
def prepared_db(tmp_path: Path, project_root: Path) -> Path:
    """Alembic upgrade 済 DB + 最小データを返す。"""
    db_path = tmp_path / "index.db"
    _apply_migrations(db_path, project_root)
    _seed_minimum_data(db_path)
    return db_path


def test_run_once_generates_features_folders_indexes(tmp_path: Path, prepared_db: Path) -> None:
    """正常系: features / folders / indexes / log が全部 atomic に出る。"""
    wiki_dir = tmp_path / "wiki"
    service = WikiService(
        _build_minimal_config(tmp_path),
        db_path=str(prepared_db),
        wiki_dir=wiki_dir,
    )
    report = service.run_once()

    assert report.errors == [], report.summary()
    assert report.features_rendered == 1
    assert report.folders_rendered == 1
    # log header (新規) + feature_to_folder + similar = 3
    assert report.indexes_rendered >= 2
    # 出力物の検証
    feature_files = list((wiki_dir / "features").glob("*.md"))
    folder_files = list((wiki_dir / "folders").glob("*.md"))
    assert len(feature_files) == 1
    assert len(folder_files) == 1
    assert (wiki_dir / "indexes" / "feature_to_folder.md").is_file()
    assert (wiki_dir / "indexes" / "similar.md").is_file()
    # log.md が累積追記される
    log_text = (wiki_dir / "log.md").read_text(encoding="utf-8")
    assert "run_id=" in log_text
    assert "target=feature" in log_text
    assert "target=folder" in log_text


def test_run_once_continues_on_partial_failure(tmp_path: Path, prepared_db: Path) -> None:
    """NFR-R-01: 1 ページ失敗で他は継続する。"""

    class FlakyRenderer:
        def __init__(self, wiki_dir: Path) -> None:
            self._wiki_dir = wiki_dir

        def render_feature(self, feature_id: int) -> WikiPage:
            raise RuntimeError("simulated feature render failure")

        def render_folder(self, folder_id: int) -> WikiPage:
            return WikiPage(
                path=self._wiki_dir / "folders" / f"{folder_id:06d}_x.md",
                content="# folder ok\n",
                front_matter={"folder_id": folder_id},
            )

        def render_index(self, target: WikiRenderTarget) -> WikiPage:
            return WikiPage(
                path=self._wiki_dir / "indexes" / f"{target.value}.md",
                content=f"# {target.value}\n",
                front_matter={"kind": target.value},
            )

    wiki_dir = tmp_path / "wiki2"
    service = WikiService(
        _build_minimal_config(tmp_path),
        db_path=str(prepared_db),
        wiki_dir=wiki_dir,
        renderer=FlakyRenderer(wiki_dir),  # type: ignore[arg-type]
    )
    report = service.run_once()

    # feature は失敗するが、folder と index は出る
    assert report.features_rendered == 0
    assert report.folders_rendered == 1
    assert report.indexes_rendered >= 2  # log + 索引 2 種
    assert any(e["target"] == WikiRenderTarget.FEATURE.value for e in report.errors), report.errors
    assert (wiki_dir / "folders").exists()
    # FlakyRenderer は target.value をそのままファイル名にする
    assert (wiki_dir / "indexes" / f"{WikiRenderTarget.INDEX_FEATURE_TO_FOLDER.value}.md").is_file()
    assert (wiki_dir / "indexes" / f"{WikiRenderTarget.INDEX_SIMILAR.value}.md").is_file()


def test_run_once_empty_db_produces_only_indexes_and_log(
    tmp_path: Path, project_root: Path
) -> None:
    """データが空でも run_once は走り切り、索引と log だけ生成される。"""
    db_path = tmp_path / "empty.db"
    _apply_migrations(db_path, project_root)

    wiki_dir = tmp_path / "wiki3"
    service = WikiService(
        _build_minimal_config(tmp_path),
        db_path=str(db_path),
        wiki_dir=wiki_dir,
    )
    report = service.run_once()
    assert report.features_rendered == 0
    assert report.folders_rendered == 0
    assert report.indexes_rendered >= 2
    assert (wiki_dir / "indexes" / "feature_to_folder.md").is_file()
    assert (wiki_dir / "indexes" / "similar.md").is_file()


def test_run_once_is_idempotent(tmp_path: Path, prepared_db: Path) -> None:
    """同じ DB に対して 2 回 run_once を回しても安定 (上書きで終わる)。"""
    wiki_dir = tmp_path / "wiki4"
    service = WikiService(
        _build_minimal_config(tmp_path),
        db_path=str(prepared_db),
        wiki_dir=wiki_dir,
    )
    r1 = service.run_once()
    r2 = service.run_once()
    assert r1.features_rendered == r2.features_rendered == 1
    assert r1.folders_rendered == r2.folders_rendered == 1
    # log.md は累積される (run_id が 2 件分)
    log_text = (wiki_dir / "log.md").read_text(encoding="utf-8")
    assert log_text.count("run_id=") >= 4  # 2 run x 2 行以上


def test_from_config_path_factory(tmp_path: Path, project_root: Path) -> None:
    """``WikiService.from_config_path`` が config YAML を受けて動く。"""
    db_path = tmp_path / "factory.db"
    _apply_migrations(db_path, project_root)

    cfg_yaml = tmp_path / "dummy.yaml"
    cfg_yaml.write_text(
        "scan:\n"
        "  target_roots:\n"
        f"    - path: {tmp_path!s}\n"
        "      label: T\n"
        "      backend: local_fs\n"
        "  include_extensions: ['.md']\n"
        "  exclude_dirs: ['.git']\n"
        "  old_archive_keywords: ['old']\n",
        encoding="utf-8",
    )
    wiki_dir = tmp_path / "wiki5"
    service = WikiService.from_config_path(cfg_yaml, db_path=str(db_path), wiki_dir=wiki_dir)
    report = service.run_once()
    assert report.indexes_rendered >= 2
