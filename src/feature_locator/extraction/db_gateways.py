"""Extraction gateway 具象 (T09 Phase 3)。

``auth.db_gateways`` / ``acl.db_gateways`` と同型。``application`` 層から
``db.raw`` を直接 import しないために、本 gateway が薄い委譲層となる。

提供責務:
- ``features`` の UPSERT / 一覧。
- ``feature_aliases`` の UPSERT。
- ``feature_mentions`` の bulk insert / 集計。
- ``files`` の body + classifier_category 更新、抽出待ち取得。
- ``raw_fts`` 整合性検査。

トランザクション境界は ``db.raw`` 側の各関数が自前で持つ。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy.engine import Engine

from feature_locator.db.raw import (
    feature_aliases_repo,
    feature_mentions_repo,
    features_repo,
    files_repo,
)
from feature_locator.db.raw.feature_aliases_repo import AliasInsert
from feature_locator.db.raw.feature_mentions_repo import MentionInsert
from feature_locator.db.raw.files_repo import FileBodyUpdate, FileRecord

# Re-export raw DTOs so application 層が ``db.raw`` を import せずに使える。
__all__ = [
    "AliasInsert",
    "FileBodyUpdate",
    "FileRecord",
    "MentionInsert",
    "SqlAlchemyExtractionGateway",
]

logger = logging.getLogger(__name__)


class SqlAlchemyExtractionGateway:
    """``application.extractor_service`` から呼ぶ薄い委譲層。"""

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- files ------------------------------------------------------------
    def fetch_pending_extraction(self) -> list[FileRecord]:
        """body NULL の success ファイルを返す。"""
        return files_repo.get_files_pending_extraction(self._engine)

    def get_folder_path(self, file_id: int) -> str | None:
        """file_id → folder_path。"""
        return files_repo.get_folder_path_for_file(self._engine, file_id)

    def bulk_update_file_body(self, updates: Sequence[FileBodyUpdate]) -> int:
        """files.body + classifier_category を一括更新 (raw_fts はトリガ同期)。"""
        return files_repo.bulk_update_file_body(self._engine, updates)

    # ---- features ---------------------------------------------------------
    def bulk_upsert_features(
        self, names: Sequence[str], *, feature_type: str | None = None
    ) -> dict[str, int]:
        """機能名群を UPSERT し ``{name: feature_id}`` を返す。"""
        return features_repo.bulk_upsert_features(
            self._engine, names, feature_type=feature_type
        )

    def count_features(self) -> int:
        """``features`` 総数を返す。"""
        return features_repo.count_features(self._engine)

    # ---- aliases ----------------------------------------------------------
    def bulk_upsert_aliases(self, entries: Sequence[AliasInsert]) -> int:
        """alias 群を UPSERT し追加件数を返す。"""
        return feature_aliases_repo.bulk_upsert_aliases(self._engine, entries)

    # ---- mentions ---------------------------------------------------------
    def bulk_insert_mentions(self, mentions: Sequence[MentionInsert]) -> int:
        """feature_mentions に bulk insert (1 TX)。"""
        return feature_mentions_repo.bulk_insert_mentions(self._engine, mentions)

    def count_mentions(self, feature_id: int | None = None) -> int:
        """mentions 件数。"""
        return feature_mentions_repo.count_mentions(self._engine, feature_id=feature_id)

    # ---- raw_fts 整合性 ---------------------------------------------------
    def count_active_files_with_body(self) -> int:
        """body NOT NULL の files 件数。"""
        return files_repo.count_active_files_with_body(self._engine)

    def count_raw_fts_rows(self) -> int:
        """raw_fts の content 非空 行数。"""
        return files_repo.count_raw_fts_rows(self._engine)
