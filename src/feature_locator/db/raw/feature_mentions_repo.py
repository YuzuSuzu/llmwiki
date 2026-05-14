"""``feature_mentions`` テーブルの低レベル CRUD (T09 Phase 3 / FR-04)。

snippet は最大 300 文字 (AC-01.4)。bulk_insert は 1 TX で実行。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MentionInsert:
    """1 件分の feature_mentions 入力 DTO。"""

    feature_id: int | None
    alias: str
    file_id: int
    folder_path: str
    hit_count: int = 1
    confidence: float = 1.0
    snippet: str | None = None
    sheet_name: str | None = None
    page_number: int | None = None
    classifier_category: str | None = None
    classifier_version: int = 1
    detected_by: str = "keyword"


def bulk_insert_mentions(engine: Engine, mentions: Sequence[MentionInsert]) -> int:
    """``feature_mentions`` に 1 トランザクションで bulk insert する。

    Returns:
        実際に挿入された行数。
    """
    if not mentions:
        return 0
    sql = text(
        """
        INSERT INTO feature_mentions (
            feature_id, alias, file_id, folder_path, hit_count, confidence,
            snippet, sheet_name, page_number, classifier_category,
            classifier_version, detected_by
        ) VALUES (
            :feature_id, :alias, :file_id, :folder_path, :hit_count, :confidence,
            :snippet, :sheet_name, :page_number, :classifier_category,
            :classifier_version, :detected_by
        )
        """
    )
    params = [
        {
            "feature_id": m.feature_id,
            "alias": m.alias,
            "file_id": int(m.file_id),
            "folder_path": m.folder_path,
            "hit_count": int(m.hit_count),
            "confidence": float(m.confidence),
            "snippet": m.snippet,
            "sheet_name": m.sheet_name,
            "page_number": m.page_number,
            "classifier_category": m.classifier_category,
            "classifier_version": int(m.classifier_version),
            "detected_by": m.detected_by,
        }
        for m in mentions
    ]
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.rowcount or len(params))


def count_mentions(engine: Engine, feature_id: int | None = None) -> int:
    """``feature_mentions`` の件数。``feature_id`` 指定で絞り込み。"""
    if feature_id is None:
        sql = text("SELECT COUNT(*) FROM feature_mentions")
        params: dict[str, object] = {}
    else:
        sql = text("SELECT COUNT(*) FROM feature_mentions WHERE feature_id = :fid")
        params = {"fid": int(feature_id)}
    with engine.connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row is not None else 0


def get_files_for_feature(
    engine: Engine, feature_id: int, *, limit: int = 100
) -> list[int]:
    """指定 feature_id を含むファイル ``file_id`` 列を返す (重複排除)。"""
    if limit <= 0:
        return []
    sql = text(
        """
        SELECT DISTINCT file_id FROM feature_mentions
        WHERE feature_id = :fid
        ORDER BY file_id
        LIMIT :lim
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"fid": int(feature_id), "lim": int(limit)}
        ).fetchall()
    return [int(r[0]) for r in rows]


def update_mention_categories_by_file(
    engine: Engine, file_id: int, category: str | None
) -> int:
    """ファイル単位で feature_mentions.classifier_category を一括反映する。"""
    sql = text(
        """
        UPDATE feature_mentions
           SET classifier_category = :cat
         WHERE file_id = :fid
        """
    )
    with engine.begin() as conn:
        res = conn.execute(sql, {"cat": category, "fid": int(file_id)})
    return int(res.rowcount or 0)
