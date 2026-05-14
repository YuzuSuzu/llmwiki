"""共通 fixtures for T10 similarity unit tests。"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.config import (
    Config,
    ConversionConfig,
    LoggingConfig,
    ScanConfig,
    TargetRoot,
)
from feature_locator.db.connection import create_app_engine


def apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic upgrade head を実行する。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_folder(engine: Engine, *, path: str, label: str | None = None) -> int:
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT folder_id FROM folders WHERE folder_path = :p"),
            {"p": path},
        ).fetchone()
        if existing:
            return int(existing[0])
        res = conn.execute(
            text(
                "INSERT INTO folders (folder_path, label) VALUES (:p, :l) "
                "RETURNING folder_id"
            ),
            {"p": path, "l": label},
        )
        return int(res.scalar_one())


def insert_file(
    engine: Engine,
    *,
    source_path: str,
    folder_id: int,
    file_name: str,
    extension: str = ".md",
    modified_at: str = "2026-05-14 10:00:00",
    body: str | None = None,
    classifier_category: str | None = None,
) -> int:
    """テスト用にファイル 1 行を直接 INSERT する。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO files (source_path, folder_id, file_name, "
                "       extension, size_bytes, modified_at, sha256, body, "
                "       status, conversion_status, classifier_category) "
                "VALUES (:sp, :fid, :fn, :ext, 100, :mod, :sha, :body, "
                "       'active', 'success', :cat) RETURNING file_id"
            ),
            {
                "sp": source_path,
                "fid": folder_id,
                "fn": file_name,
                "ext": extension,
                "mod": modified_at,
                "sha": "x" * 64,
                "body": body,
                "cat": classifier_category,
            },
        )
        return int(res.scalar_one())


def insert_feature(engine: Engine, canonical_name: str) -> int:
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO features (canonical_name) VALUES (:n) "
                "RETURNING feature_id"
            ),
            {"n": canonical_name},
        )
        return int(res.scalar_one())


def insert_mention(
    engine: Engine,
    *,
    feature_id: int | None,
    alias: str,
    file_id: int,
    folder_path: str,
    classifier_category: str | None = None,
) -> int:
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO feature_mentions ("
                " feature_id, alias, file_id, folder_path, hit_count, "
                " confidence, snippet, classifier_category, detected_by) "
                "VALUES (:fid, :a, :file_id, :fp, 1, 1.0, NULL, :cat, 'keyword') "
                "RETURNING mention_id"
            ),
            {
                "fid": feature_id,
                "a": alias,
                "file_id": file_id,
                "fp": folder_path,
                "cat": classifier_category,
            },
        )
        return int(res.scalar_one())


def mark_folder_archive(engine: Engine, folder_id: int) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE folders SET is_old_or_archive = 1 WHERE folder_id = :fid"
            ),
            {"fid": folder_id},
        )


@pytest.fixture()
def empty_db(tmp_path: Path, project_root: Path) -> tuple[Path, Engine]:
    """空の (migrated) DB を返す。"""
    db_path = tmp_path / "index.db"
    apply_migrations(db_path, project_root)
    engine = create_app_engine(str(db_path))
    return db_path, engine


@pytest.fixture()
def populated_db(empty_db) -> tuple[Path, Engine, dict[str, int]]:
    """Similarity / Impact テスト用のサンプル DB を返す。

    構成:
      folder1 ``/proj/docs`` (label="ProjectA"):
        - spec_v1.md    (modified 2026-05-01) classifier=requirements
        - spec_v2.md    (modified 2026-05-10) classifier=requirements
        - spec_最新.md  (modified 2026-05-13) classifier=requirements
      folder2 ``/proj/old`` (label="ProjectA", archived):
        - spec_old.md   (modified 2025-01-01) classifier=requirements
      folder3 ``/proj/src`` (label="ProjectA"):
        - service.md    (modified 2026-05-12) classifier=implementation

    features:
      - 発注機能 (mentions: spec_v1, spec_v2, spec_最新, spec_old, service)
      - 在庫管理機能 (mentions: spec_v1, spec_v2, service)
      - 集計バッチ (mentions: spec_最新)
    """
    db_path, engine = empty_db
    folder_docs = _insert_folder(engine, path="/proj/docs", label="ProjectA")
    folder_old = _insert_folder(engine, path="/proj/old", label="ProjectA")
    folder_src = _insert_folder(engine, path="/proj/src", label="ProjectA")
    mark_folder_archive(engine, folder_old)

    f_v1 = insert_file(
        engine,
        source_path="/proj/docs/spec_v1.md",
        folder_id=folder_docs,
        file_name="spec_v1.md",
        modified_at="2026-05-01 10:00:00",
        classifier_category="requirements",
    )
    f_v2 = insert_file(
        engine,
        source_path="/proj/docs/spec_v2.md",
        folder_id=folder_docs,
        file_name="spec_v2.md",
        modified_at="2026-05-10 10:00:00",
        classifier_category="requirements",
    )
    f_latest = insert_file(
        engine,
        source_path="/proj/docs/spec_最新.md",
        folder_id=folder_docs,
        file_name="spec_最新.md",
        modified_at="2026-05-13 10:00:00",
        classifier_category="requirements",
    )
    f_old = insert_file(
        engine,
        source_path="/proj/old/spec_old.md",
        folder_id=folder_old,
        file_name="spec_old.md",
        modified_at="2025-01-01 10:00:00",
        classifier_category="requirements",
    )
    f_service = insert_file(
        engine,
        source_path="/proj/src/service.md",
        folder_id=folder_src,
        file_name="service.md",
        modified_at="2026-05-12 10:00:00",
        classifier_category="implementation",
    )

    feat_a = insert_feature(engine, "発注機能")
    feat_b = insert_feature(engine, "在庫管理機能")
    feat_c = insert_feature(engine, "集計バッチ")

    # 発注機能 mentions
    for fid, folder_path, cat in [
        (f_v1, "/proj/docs", "requirements"),
        (f_v2, "/proj/docs", "requirements"),
        (f_latest, "/proj/docs", "requirements"),
        (f_old, "/proj/old", "requirements"),
        (f_service, "/proj/src", "implementation"),
    ]:
        insert_mention(
            engine,
            feature_id=feat_a,
            alias="発注機能",
            file_id=fid,
            folder_path=folder_path,
            classifier_category=cat,
        )
    # 在庫管理機能 mentions (発注機能と 3 ファイル共起)
    for fid, folder_path, cat in [
        (f_v1, "/proj/docs", "requirements"),
        (f_v2, "/proj/docs", "requirements"),
        (f_service, "/proj/src", "implementation"),
    ]:
        insert_mention(
            engine,
            feature_id=feat_b,
            alias="在庫管理機能",
            file_id=fid,
            folder_path=folder_path,
            classifier_category=cat,
        )
    # 集計バッチ mention 1 件のみ
    insert_mention(
        engine,
        feature_id=feat_c,
        alias="集計バッチ",
        file_id=f_latest,
        folder_path="/proj/docs",
        classifier_category="requirements",
    )

    return (
        db_path,
        engine,
        {
            "folder_docs": folder_docs,
            "folder_old": folder_old,
            "folder_src": folder_src,
            "f_v1": f_v1,
            "f_v2": f_v2,
            "f_latest": f_latest,
            "f_old": f_old,
            "f_service": f_service,
            "feat_a": feat_a,
            "feat_b": feat_b,
            "feat_c": feat_c,
        },
    )


@pytest.fixture()
def sim_config(tmp_path: Path) -> Config:
    """SimilarityService が要求する最小 Config (target_roots は dummy)。"""
    return Config(
        config_path=tmp_path / "dummy.yaml",
        scan=ScanConfig(
            target_roots=(
                TargetRoot(path=str(tmp_path), label="dummy", backend="local_fs"),
            ),
            include_extensions=(".md",),
            exclude_dirs=(),
        ),
        logging=LoggingConfig(),
        conversion=ConversionConfig(output_root=str(tmp_path / "raw")),
    )
