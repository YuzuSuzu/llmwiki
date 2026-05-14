"""SimilarityService の unit tests (T10 Phase 4)。

In-memory に近い動作確認のため一時 DB に Alembic を適用し、
feature_mentions 投入 → SimilarityService.run_once → file_groups /
feature_cooccurrence / feature_similarity を検証する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from feature_locator.application.similarity_service import SimilarityService


class TestSimilarityServiceRunOnce:
    """``SimilarityService.run_once`` の挙動。"""

    def test_creates_file_groups_with_representative(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        """同フォルダの spec_v1/v2/最新 がグループ化され、最新が代表になる。"""
        db_path, engine, ids = populated_db
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        report = service.run_once()
        assert report.errors == [], report.summary()
        assert report.groups_created >= 1

        with engine.connect() as conn:
            groups = conn.execute(
                text(
                    "SELECT group_id, representative_file_id "
                    "FROM file_groups"
                )
            ).fetchall()
            assignments = conn.execute(
                text(
                    "SELECT file_id, file_group_id FROM files "
                    "WHERE file_group_id IS NOT NULL"
                )
            ).fetchall()
        assert len(groups) >= 1
        # 代表は spec_最新 (最新 + naming=1.0)
        rep_ids = {int(g[1]) for g in groups if g[1] is not None}
        assert ids["f_latest"] in rep_ids

        # spec_v1 / spec_v2 / spec_最新 が同じグループに属する
        group_of = {int(r[0]): int(r[1]) for r in assignments}
        assert group_of.get(ids["f_v1"]) == group_of.get(ids["f_v2"])
        assert group_of.get(ids["f_v1"]) == group_of.get(ids["f_latest"])

    def test_creates_cooccurrence_pairs(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        """発注機能 ⇔ 在庫管理機能 ペアが共起カウントを持つ。"""
        db_path, engine, ids = populated_db
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        report = service.run_once()
        assert report.cooccurrence_pairs >= 1

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT same_file_count, same_folder_count, score "
                    "FROM feature_cooccurrence "
                    "WHERE feature_left = :a AND feature_right = :b"
                ),
                {
                    "a": min(ids["feat_a"], ids["feat_b"]),
                    "b": max(ids["feat_a"], ids["feat_b"]),
                },
            ).fetchone()
        assert row is not None
        same_file_count = int(row[0])
        assert same_file_count == 3
        assert float(row[2]) > 0.0

    def test_creates_similarity_pairs(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        """feature_similarity が 1 件以上書き込まれる。"""
        db_path, engine, ids = populated_db
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        report = service.run_once()
        assert report.similarity_pairs >= 1

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT feature_id, similar_feature_id, score, reason "
                    "FROM feature_similarity "
                    "WHERE feature_id = :fid"
                ),
                {"fid": ids["feat_a"]},
            ).fetchall()
        # 発注機能 → 在庫管理機能 (co_occurrence) が含まれる
        similar_ids = {int(r[1]) for r in rows}
        assert ids["feat_b"] in similar_ids

    def test_idempotent_run(
        self, populated_db, sim_config, project_root: Path
    ) -> None:
        """2 回 run しても件数は同じ (UPSERT による冪等性)。"""
        db_path, _engine, _ids = populated_db
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        r1 = service.run_once()
        r2 = service.run_once()
        assert r1.cooccurrence_pairs == r2.cooccurrence_pairs
        assert r1.similarity_pairs == r2.similarity_pairs

    def test_empty_db_no_errors(
        self, empty_db, sim_config, project_root: Path
    ) -> None:
        """空 DB でもクラッシュせず 0 件を返す。"""
        db_path, _engine = empty_db
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        report = service.run_once()
        assert report.groups_created == 0
        assert report.cooccurrence_pairs == 0
        assert report.similarity_pairs == 0
        assert report.errors == []


class TestRepresentativeSelection:
    """代表ファイル選定 (``0.6*recency + 0.4*naming``)。"""

    def test_latest_suffix_wins_when_modified_same(
        self, empty_db, sim_config, project_root: Path
    ) -> None:
        """同じ modified_at なら ``_最新`` が代表になる。"""
        from tests.unit.similarity.conftest import _insert_folder, insert_file

        db_path, engine = empty_db
        folder = _insert_folder(engine, path="/proj/docs", label="X")
        same_ts = "2026-05-13 10:00:00"
        f_v1 = insert_file(
            engine,
            source_path="/proj/docs/x_v1.md",
            folder_id=folder,
            file_name="x_v1.md",
            modified_at=same_ts,
        )
        f_latest = insert_file(
            engine,
            source_path="/proj/docs/x_最新.md",
            folder_id=folder,
            file_name="x_最新.md",
            modified_at=same_ts,
        )
        service = SimilarityService(
            sim_config,
            db_path=str(db_path),
            dict_path=project_root / "config/dict/general.yaml",
        )
        report = service.run_once()
        assert report.errors == []
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT representative_file_id FROM file_groups")
            ).fetchone()
        assert row is not None
        assert int(row[0]) == f_latest
        # f_v1 もグループ内にいる
        with engine.connect() as conn:
            assigned = conn.execute(
                text(
                    "SELECT file_id FROM files WHERE file_group_id IS NOT NULL"
                )
            ).fetchall()
        ids = {int(r[0]) for r in assigned}
        assert f_v1 in ids and f_latest in ids
