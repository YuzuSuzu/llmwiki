"""Wiki Renderer 用 DB Gateway (T11 Phase 5)。

``auth.db_gateways`` / ``acl.db_gateways`` / ``extraction.db_gateways``
/ ``similarity.db_gateways`` と同型。``application.wiki_service`` と
``infrastructure.wiki.markdown_renderer`` から ``db.raw`` を直接
import しないための薄い委譲層。

提供責務:
    - ``features`` 一覧取得 / 機能 1 件取得。
    - ``folders`` 一覧取得 / 1 件取得 / archived フラグ。
    - ``feature_mentions`` の機能別取得 (snippet 取得込み)。
    - ``feature_aliases`` の機能別取得。
    - ``files`` の機能別 / フォルダ別取得 (代表ファイル選定済結果反映)。
    - ``feature_similarity`` / ``feature_cooccurrence`` の取得。

トランザクション境界は ``db.raw`` 側関数および本 gateway 内 SQL に閉じる。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

__all__ = [
    "FeatureSummary",
    "FolderSummary",
    "MentionWithSnippet",
    "SqlAlchemyWikiGateway",
    "WikiFileRow",
]


@dataclass(frozen=True)
class FeatureSummary:
    """Wiki 機能ページ用の射影。"""

    feature_id: int
    canonical_name: str
    feature_type: str | None
    description_short: str | None


@dataclass(frozen=True)
class FolderSummary:
    """Wiki フォルダページ用の射影。"""

    folder_id: int
    folder_path: str
    label: str | None
    folder_type: str | None
    summary_short: str | None
    main_topics: str | None
    is_old_or_archive: bool


@dataclass(frozen=True)
class WikiFileRow:
    """機能ページ / フォルダページ用のファイル射影 (代表/関連)。"""

    file_id: int
    source_path: str
    file_name: str
    folder_id: int
    folder_path: str
    folder_label: str | None
    classifier_category: str | None
    modified_at: str | None
    file_group_id: int | None
    is_representative: bool


@dataclass(frozen=True)
class MentionWithSnippet:
    """機能ページ「根拠スニペット」セクション用の mention 射影。"""

    mention_id: int
    feature_id: int
    file_id: int
    source_path: str
    snippet: str | None
    classifier_category: str | None
    detected_by: str
    confidence: float


class SqlAlchemyWikiGateway:
    """``application.wiki_service`` / ``infrastructure.wiki`` 用の委譲層。"""

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- features --------------------------------------------------------
    def list_features(self) -> list[FeatureSummary]:
        """``features`` 全件を返す (feature_id 昇順)。"""
        sql = text(
            "SELECT feature_id, canonical_name, feature_type, description_short "
            "  FROM features ORDER BY feature_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            FeatureSummary(
                feature_id=int(r[0]),
                canonical_name=str(r[1]),
                feature_type=str(r[2]) if r[2] is not None else None,
                description_short=str(r[3]) if r[3] is not None else None,
            )
            for r in rows
        ]

    def get_feature(self, feature_id: int) -> FeatureSummary | None:
        """``feature_id`` で 1 件取得。"""
        sql = text(
            "SELECT feature_id, canonical_name, feature_type, description_short "
            "  FROM features WHERE feature_id = :fid"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"fid": int(feature_id)}).fetchone()
        if row is None:
            return None
        return FeatureSummary(
            feature_id=int(row[0]),
            canonical_name=str(row[1]),
            feature_type=str(row[2]) if row[2] is not None else None,
            description_short=str(row[3]) if row[3] is not None else None,
        )

    def get_aliases(self, feature_id: int) -> list[str]:
        """機能の alias 一覧 (canonical_name は除外、UNIQUE)。"""
        sql = text("SELECT alias FROM feature_aliases  WHERE feature_id = :fid ORDER BY alias")
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [str(r[0]) for r in rows]

    # ---- folders ---------------------------------------------------------
    def list_folders(self) -> list[FolderSummary]:
        """``folders`` 全件を返す (folder_id 昇順)。"""
        sql = text(
            "SELECT folder_id, folder_path, label, folder_type, "
            "       summary_short, main_topics, is_old_or_archive "
            "  FROM folders ORDER BY folder_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [_row_to_folder(r) for r in rows]

    def get_folder(self, folder_id: int) -> FolderSummary | None:
        """``folder_id`` で 1 件取得。"""
        sql = text(
            "SELECT folder_id, folder_path, label, folder_type, "
            "       summary_short, main_topics, is_old_or_archive "
            "  FROM folders WHERE folder_id = :fid"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"fid": int(folder_id)}).fetchone()
        return _row_to_folder(row) if row is not None else None

    # ---- files per feature ----------------------------------------------
    def fetch_files_for_feature(self, feature_id: int) -> list[WikiFileRow]:
        """指定機能を含む active ファイル + 代表フラグを返す。"""
        sql = text(
            "SELECT DISTINCT f.file_id, f.source_path, f.file_name, "
            "       f.folder_id, fo.folder_path, fo.label, "
            "       f.classifier_category, f.modified_at, f.file_group_id, "
            "       fg.representative_file_id "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            "  LEFT JOIN file_groups fg ON fg.group_id = f.file_group_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " ORDER BY f.modified_at DESC, f.file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [_row_to_wiki_file(r) for r in rows]

    def fetch_files_for_folder(self, folder_id: int) -> list[WikiFileRow]:
        """フォルダ配下の active ファイルを返す。"""
        sql = text(
            "SELECT f.file_id, f.source_path, f.file_name, "
            "       f.folder_id, fo.folder_path, fo.label, "
            "       f.classifier_category, f.modified_at, f.file_group_id, "
            "       fg.representative_file_id "
            "  FROM files f "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            "  LEFT JOIN file_groups fg ON fg.group_id = f.file_group_id "
            " WHERE f.folder_id = :fid AND f.status = 'active' "
            " ORDER BY f.modified_at DESC, f.file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(folder_id)}).fetchall()
        return [_row_to_wiki_file(r) for r in rows]

    def fetch_features_for_folder(self, folder_id: int) -> list[FeatureSummary]:
        """フォルダに mention のある機能を返す (feature_id 昇順)。"""
        sql = text(
            "SELECT DISTINCT fe.feature_id, fe.canonical_name, "
            "       fe.feature_type, fe.description_short "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN features fe ON fe.feature_id = m.feature_id "
            " WHERE f.folder_id = :fid AND f.status = 'active' "
            "   AND m.feature_id IS NOT NULL "
            " ORDER BY fe.feature_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(folder_id)}).fetchall()
        return [
            FeatureSummary(
                feature_id=int(r[0]),
                canonical_name=str(r[1]),
                feature_type=str(r[2]) if r[2] is not None else None,
                description_short=str(r[3]) if r[3] is not None else None,
            )
            for r in rows
        ]

    # ---- mention snippets ------------------------------------------------
    def fetch_mention_snippets(self, feature_id: int, *, limit: int) -> list[MentionWithSnippet]:
        """機能の根拠スニペットを ``limit`` 件取得する (snippet NOT NULL を優先)。"""
        if limit <= 0:
            return []
        sql = text(
            "SELECT m.mention_id, m.feature_id, m.file_id, f.source_path, "
            "       m.snippet, m.classifier_category, m.detected_by, m.confidence "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " ORDER BY CASE WHEN m.snippet IS NULL THEN 1 ELSE 0 END, "
            "          m.confidence DESC, m.mention_id "
            " LIMIT :lim"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id), "lim": int(limit)}).fetchall()
        return [
            MentionWithSnippet(
                mention_id=int(r[0]),
                feature_id=int(r[1]),
                file_id=int(r[2]),
                source_path=str(r[3]),
                snippet=str(r[4]) if r[4] is not None else None,
                classifier_category=str(r[5]) if r[5] is not None else None,
                detected_by=str(r[6]) if r[6] is not None else "",
                confidence=float(r[7]) if r[7] is not None else 0.0,
            )
            for r in rows
        ]

    # ---- aggregates ------------------------------------------------------
    def fetch_project_labels_for_feature(self, feature_id: int) -> list[tuple[str, int, int]]:
        """機能の (label, folder_count, file_count) を file_count 降順で返す。"""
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
        return [(str(r[0]), int(r[1]), int(r[2])) for r in rows]

    def fetch_similar_features(
        self, feature_id: int, *, limit: int
    ) -> list[tuple[int, str, float, str | None]]:
        """類似機能を ``(other_id, name, score, reason)`` の列で返す。"""
        if limit <= 0:
            return []
        sql = text(
            "SELECT s.similar_feature_id, fe.canonical_name, s.score, s.reason "
            "  FROM feature_similarity s "
            "  JOIN features fe ON fe.feature_id = s.similar_feature_id "
            " WHERE s.feature_id = :fid "
            " ORDER BY s.score DESC, s.similar_feature_id "
            " LIMIT :lim"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id), "lim": int(limit)}).fetchall()
        return [
            (
                int(r[0]),
                str(r[1]),
                float(r[2]),
                str(r[3]) if r[3] is not None else None,
            )
            for r in rows
        ]

    def fetch_all_similar_pairs(
        self, *, limit: int
    ) -> list[tuple[int, str, int, str, float, str | None]]:
        """``feature_similarity`` 全体を score 降順で返す (索引ページ用)。

        Returns:
            ``[(left_id, left_name, right_id, right_name, score, reason), ...]``。
        """
        if limit <= 0:
            return []
        sql = text(
            "SELECT s.feature_id, fa.canonical_name, "
            "       s.similar_feature_id, fb.canonical_name, "
            "       s.score, s.reason "
            "  FROM feature_similarity s "
            "  JOIN features fa ON fa.feature_id = s.feature_id "
            "  JOIN features fb ON fb.feature_id = s.similar_feature_id "
            " WHERE s.feature_id < s.similar_feature_id "
            " ORDER BY s.score DESC, s.feature_id, s.similar_feature_id "
            " LIMIT :lim"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"lim": int(limit)}).fetchall()
        return [
            (
                int(r[0]),
                str(r[1]),
                int(r[2]),
                str(r[3]),
                float(r[4]),
                str(r[5]) if r[5] is not None else None,
            )
            for r in rows
        ]


def _row_to_folder(r: Any) -> FolderSummary:
    return FolderSummary(
        folder_id=int(r[0]),
        folder_path=str(r[1]),
        label=str(r[2]) if r[2] is not None else None,
        folder_type=str(r[3]) if r[3] is not None else None,
        summary_short=str(r[4]) if r[4] is not None else None,
        main_topics=str(r[5]) if r[5] is not None else None,
        is_old_or_archive=bool(int(r[6])),
    )


def _row_to_wiki_file(r: Any) -> WikiFileRow:
    rep_id = int(r[9]) if r[9] is not None else None
    file_id = int(r[0])
    return WikiFileRow(
        file_id=file_id,
        source_path=str(r[1]),
        file_name=str(r[2]),
        folder_id=int(r[3]),
        folder_path=str(r[4]),
        folder_label=str(r[5]) if r[5] is not None else None,
        classifier_category=str(r[6]) if r[6] is not None else None,
        modified_at=str(r[7]) if r[7] is not None else None,
        file_group_id=int(r[8]) if r[8] is not None else None,
        is_representative=(rep_id is not None and rep_id == file_id),
    )
