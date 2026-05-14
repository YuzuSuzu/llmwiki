"""Similarity gateway 具象 (T10 Phase 4)。

``auth.db_gateways`` / ``acl.db_gateways`` / ``extraction.db_gateways`` と同型。
``application`` 層から ``db.raw`` を直接 import しないための薄い委譲層。

提供責務:
- ``feature_cooccurrence`` の UPSERT / 取得。
- ``file_groups`` の UPSERT / 代表登録 / メンバ更新。
- ``feature_similarity`` の UPSERT / 取得。
- ``feature_mentions`` の集計 (共起計算用)。
- ``files`` / ``folders`` の射影 (代表ファイル選定 + project-projects 集計用)。

トランザクション境界は ``db.raw`` 側の各関数が自前で持つ
(``acl.db_gateways`` と同じ設計)。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.db.raw import (
    feature_cooccurrence_repo,
    feature_similarity_repo,
    file_groups_repo,
)
from feature_locator.db.raw.feature_cooccurrence_repo import CooccurrenceUpsert
from feature_locator.db.raw.file_groups_repo import (
    FileForGroup,
    FileGroupRow,
)
from feature_locator.db.raw.feature_similarity_repo import SimilarityUpsert
from feature_locator.domain.models.similarity import (
    CooccurrencePair,
    FileGroup,
    SimilarFeature,
)

# Re-export raw DTOs so application 層が ``db.raw`` を import せずに使える。
__all__ = [
    "CooccurrenceUpsert",
    "FeatureMentionRow",
    "FileForGroup",
    "FileGroupRow",
    "FileMetaRow",
    "SimilarityUpsert",
    "SqlAlchemySimilarityGateway",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeatureMentionRow:
    """``feature_mentions`` 集計用射影。"""

    mention_id: int
    feature_id: int | None
    file_id: int
    folder_path: str
    classifier_category: str | None


@dataclass(frozen=True)
class FileMetaRow:
    """impact-analysis 表示用に必要な ``files`` + ``folders`` 射影。"""

    file_id: int
    source_path: str
    file_name: str
    folder_id: int
    folder_label: str | None
    modified_at: str | None
    classifier_category: str | None
    file_group_id: int | None


class SqlAlchemySimilarityGateway:
    """``application.similarity_service`` / ``application.impact_service`` 用の委譲層。"""

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- feature_cooccurrence ---------------------------------------------
    def bulk_upsert_cooccurrence(
        self, entries: Sequence[CooccurrenceUpsert]
    ) -> int:
        """共起ペア群を bulk UPSERT する。"""
        return feature_cooccurrence_repo.bulk_upsert_cooccurrence(self._engine, entries)

    def get_cooccurrence_for_feature(
        self, feature_id: int, *, limit: int
    ) -> list[CooccurrencePair]:
        """共起ペアを score 降順で取得する。"""
        return feature_cooccurrence_repo.get_cooccurrence_for_feature(
            self._engine, feature_id, limit=limit
        )

    def count_cooccurrence_pairs(self) -> int:
        """``feature_cooccurrence`` の総件数。"""
        return feature_cooccurrence_repo.count_cooccurrence_pairs(self._engine)

    # ---- file_groups ------------------------------------------------------
    def fetch_files_for_grouping(self) -> list[FileForGroup]:
        """グループ化対象ファイル一覧を返す。"""
        return file_groups_repo.fetch_files_for_grouping(self._engine)

    def clear_file_group_assignments(self) -> int:
        """既存の ``files.file_group_id`` をクリアする。"""
        return file_groups_repo.clear_file_group_assignments(self._engine)

    def persist_file_group(
        self,
        *,
        group_key: str,
        edit_distance_threshold: int,
        member_file_ids: Sequence[int],
        representative_file_id: int | None,
    ) -> int:
        """1 グループ分の UPSERT + メンバ登録 + 代表設定を 1 TX で実行する。

        Returns:
            ``group_id``。
        """
        with self._engine.begin() as conn:
            gid = file_groups_repo.upsert_file_group(
                conn,
                group_key=group_key,
                edit_distance_threshold=edit_distance_threshold,
            )
            for fid in member_file_ids:
                file_groups_repo.add_member(conn, group_id=gid, file_id=int(fid))
            if representative_file_id is not None:
                file_groups_repo.set_representative(
                    conn, group_id=gid, file_id=int(representative_file_id)
                )
        return gid

    def get_file_group(self, group_id: int) -> FileGroup | None:
        """1 グループ取得。"""
        return file_groups_repo.get_file_group(self._engine, group_id)

    def count_file_groups(self) -> int:
        """``file_groups`` 総数。"""
        return file_groups_repo.count_file_groups(self._engine)

    # ---- feature_similarity ----------------------------------------------
    def bulk_upsert_similarity(self, entries: Sequence[SimilarityUpsert]) -> int:
        """類似ペア群を bulk UPSERT する。"""
        return feature_similarity_repo.bulk_upsert_similarity(self._engine, entries)

    def get_similar_features(
        self, feature_id: int, *, limit: int
    ) -> list[SimilarFeature]:
        """類似 features を取得する。"""
        return feature_similarity_repo.get_similar_features(
            self._engine, feature_id, limit=limit
        )

    def count_similarity_pairs(self) -> int:
        """``feature_similarity`` の総件数。"""
        return feature_similarity_repo.count_similarity_pairs(self._engine)

    # ---- feature_mentions (集計参照のみ) ----------------------------------
    def fetch_mentions_for_cooccurrence(self) -> list[FeatureMentionRow]:
        """共起計算用に ``feature_mentions`` を一括取得する (feature_id NOT NULL)。"""
        sql = text(
            "SELECT mention_id, feature_id, file_id, folder_path, classifier_category "
            "  FROM feature_mentions "
            " WHERE feature_id IS NOT NULL "
            " ORDER BY feature_id, file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            FeatureMentionRow(
                mention_id=int(r[0]),
                feature_id=int(r[1]) if r[1] is not None else None,
                file_id=int(r[2]),
                folder_path=str(r[3]),
                classifier_category=(str(r[4]) if r[4] is not None else None),
            )
            for r in rows
        ]

    def fetch_files_for_feature(self, feature_id: int) -> list[FileMetaRow]:
        """指定 feature_id を含むファイルメタを返す (impact-analysis 用)。"""
        sql = text(
            "SELECT DISTINCT f.file_id, f.source_path, f.file_name, "
            "       f.folder_id, fo.label, f.modified_at, "
            "       f.classifier_category, f.file_group_id "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " ORDER BY f.file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [_row_to_filemeta(r) for r in rows]

    def get_feature_by_id(self, feature_id: int) -> tuple[int, str] | None:
        """``feature_id`` → ``(feature_id, canonical_name)``。"""
        sql = text(
            "SELECT feature_id, canonical_name FROM features WHERE feature_id = :fid"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"fid": int(feature_id)}).fetchone()
        if row is None:
            return None
        return int(row[0]), str(row[1])

    def get_feature_by_name(self, name: str) -> tuple[int, str] | None:
        """canonical_name → ``(feature_id, canonical_name)``。"""
        if not name:
            return None
        sql = text(
            "SELECT feature_id, canonical_name FROM features WHERE canonical_name = :n"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"n": name}).fetchone()
        if row is None:
            return None
        return int(row[0]), str(row[1])

    def list_feature_names(self) -> list[tuple[int, str]]:
        """全 features の ``(feature_id, canonical_name)`` を返す。"""
        sql = text(
            "SELECT feature_id, canonical_name FROM features "
            "ORDER BY feature_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [(int(r[0]), str(r[1])) for r in rows]

    def get_archived_folder_ids(self) -> set[int]:
        """``folders.is_old_or_archive=1`` の ``folder_id`` 集合。"""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT folder_id FROM folders WHERE is_old_or_archive = 1"
                )
            ).fetchall()
        return {int(r[0]) for r in rows}

    def get_project_labels_for_feature(self, feature_id: int) -> list[dict[str, Any]]:
        """``feature-projects`` 用: feature → folder.label 集計。

        Returns:
            ``[{"label": "...", "folder_count": n, "file_count": m}, ...]``。
        """
        sql = text(
            "SELECT COALESCE(fo.label, '(unlabeled)') AS label, "
            "       COUNT(DISTINCT fo.folder_id) AS folder_count, "
            "       COUNT(DISTINCT f.file_id) AS file_count "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " GROUP BY COALESCE(fo.label, '(unlabeled)') "
            " ORDER BY file_count DESC, label"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [
            {
                "label": str(r[0]),
                "folder_count": int(r[1]),
                "file_count": int(r[2]),
            }
            for r in rows
        ]


def _row_to_filemeta(r: Any) -> FileMetaRow:
    return FileMetaRow(
        file_id=int(r[0]),
        source_path=str(r[1]),
        file_name=str(r[2]),
        folder_id=int(r[3]),
        folder_label=str(r[4]) if r[4] is not None else None,
        modified_at=str(r[5]) if r[5] is not None else None,
        classifier_category=str(r[6]) if r[6] is not None else None,
        file_group_id=int(r[7]) if r[7] is not None else None,
    )
