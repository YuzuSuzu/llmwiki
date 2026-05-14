"""``feature_similarity`` テーブルの低レベル CRUD (T10 Phase 4 / FR-06)。

api / application 層からの直接 import は ``.importlinter`` で禁止
(``no_raw_db_from_application``)。``similarity.db_gateways`` 経由で呼ぶ。

参照:
- doc/output/01_requirements.md v1.0 FR-06
- db/migrations/versions/20260514_0001_initial_schema.py (DDL)
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from feature_locator.domain.models.similarity import SimilarFeature

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SimilarityUpsert:
    """``feature_similarity`` UPSERT 1 件分 (feature_id != similar_feature_id)。"""

    feature_id: int
    similar_feature_id: int
    score: float
    reason: str | None = None
    computed_by: str = "co_occurrence"


def upsert_similarity(
    conn: Connection,
    *,
    feature_id: int,
    similar_feature_id: int,
    score: float,
    reason: str | None = None,
    computed_by: str = "co_occurrence",
) -> None:
    """``feature_similarity`` UPSERT。

    Raises:
        ValueError: ``feature_id == similar_feature_id`` のとき。
    """
    if int(feature_id) == int(similar_feature_id):
        raise ValueError("feature_id must differ from similar_feature_id")
    conn.execute(
        text(
            """
            INSERT INTO feature_similarity (
                feature_id, similar_feature_id, score, reason, computed_by, updated_at
            ) VALUES (
                :fid, :sid, :score, :reason, :by, CURRENT_TIMESTAMP
            )
            ON CONFLICT(feature_id, similar_feature_id) DO UPDATE SET
                score = excluded.score,
                reason = excluded.reason,
                computed_by = excluded.computed_by,
                updated_at = CURRENT_TIMESTAMP
            """
        ),
        {
            "fid": int(feature_id),
            "sid": int(similar_feature_id),
            "score": float(score),
            "reason": reason,
            "by": computed_by,
        },
    )


def bulk_upsert_similarity(
    engine: Engine, entries: Sequence[SimilarityUpsert]
) -> int:
    """``feature_similarity`` を bulk UPSERT する (1 TX)。"""
    if not entries:
        return 0
    with engine.begin() as conn:
        for e in entries:
            upsert_similarity(
                conn,
                feature_id=e.feature_id,
                similar_feature_id=e.similar_feature_id,
                score=e.score,
                reason=e.reason,
                computed_by=e.computed_by,
            )
    return len(entries)


def get_similar_features(
    engine: Engine, feature_id: int, *, limit: int
) -> list[SimilarFeature]:
    """指定 feature_id の類似 features を score 降順で返す。"""
    if limit <= 0:
        return []
    sql = text(
        """
        SELECT feature_id, similar_feature_id, score, reason, computed_by
          FROM feature_similarity
         WHERE feature_id = :fid
         ORDER BY score DESC, similar_feature_id
         LIMIT :lim
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"fid": int(feature_id), "lim": int(limit)}
        ).fetchall()
    return [_row_to_similar(r) for r in rows]


def count_similarity_pairs(engine: Engine) -> int:
    """``feature_similarity`` の総件数。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM feature_similarity")).fetchone()
    return int(row[0]) if row is not None else 0


def _row_to_similar(r: Any) -> SimilarFeature:
    return SimilarFeature(
        feature_id=int(r[0]),
        similar_feature_id=int(r[1]),
        score=float(r[2]),
        reason=str(r[3]) if r[3] is not None else None,
        computed_by=str(r[4]),
    )


__all__ = [
    "SimilarityUpsert",
    "bulk_upsert_similarity",
    "count_similarity_pairs",
    "get_similar_features",
    "upsert_similarity",
]
