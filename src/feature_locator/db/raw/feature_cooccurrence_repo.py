"""``feature_cooccurrence`` テーブルの低レベル CRUD (T10 Phase 4 / FR-29)。

api / application 層からの直接 import は ``.importlinter`` で禁止
(``no_raw_db_from_application``)。``similarity.db_gateways`` 経由で呼ぶ。

参照:
- doc/output/01_requirements.md v1.0 FR-29
- db/migrations/versions/20260514_0001_initial_schema.py (DDL)
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from feature_locator.domain.models.similarity import CooccurrencePair

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CooccurrenceUpsert:
    """``feature_cooccurrence`` UPSERT 入力 DTO (CHECK left < right を満たすこと)。"""

    feature_left: int
    feature_right: int
    same_file_count: int
    same_folder_count: int
    score: float


def upsert_cooccurrence(
    conn: Connection,
    *,
    feature_left: int,
    feature_right: int,
    same_file_count: int,
    same_folder_count: int,
    score: float,
) -> None:
    """``feature_cooccurrence`` を 1 件 UPSERT する。

    Args:
        conn: 進行中のトランザクション接続。
        feature_left: 小さい側 feature_id。
        feature_right: 大きい側 feature_id (``feature_left < feature_right``)。
        same_file_count: 同一ファイル共起数。
        same_folder_count: 同一フォルダ共起数。
        score: 正規化済スコア (0.0〜1.0)。

    Raises:
        ValueError: ``feature_left >= feature_right`` のとき。
    """
    if int(feature_left) >= int(feature_right):
        raise ValueError(
            f"feature_left ({feature_left}) must be < feature_right ({feature_right})"
        )
    conn.execute(
        text(
            """
            INSERT INTO feature_cooccurrence (
                feature_left, feature_right, same_file_count,
                same_folder_count, score, updated_at
            ) VALUES (
                :left, :right, :sfc, :sdc, :score, CURRENT_TIMESTAMP
            )
            ON CONFLICT(feature_left, feature_right) DO UPDATE SET
                same_file_count = excluded.same_file_count,
                same_folder_count = excluded.same_folder_count,
                score = excluded.score,
                updated_at = CURRENT_TIMESTAMP
            """
        ),
        {
            "left": int(feature_left),
            "right": int(feature_right),
            "sfc": int(same_file_count),
            "sdc": int(same_folder_count),
            "score": float(score),
        },
    )


def bulk_upsert_cooccurrence(
    engine: Engine, entries: Sequence[CooccurrenceUpsert]
) -> int:
    """``feature_cooccurrence`` を bulk UPSERT する (1 TX)。

    Returns:
        UPSERT 件数 (入力件数を返す、内部失敗は ValueError で大域)。
    """
    if not entries:
        return 0
    with engine.begin() as conn:
        for e in entries:
            upsert_cooccurrence(
                conn,
                feature_left=e.feature_left,
                feature_right=e.feature_right,
                same_file_count=e.same_file_count,
                same_folder_count=e.same_folder_count,
                score=e.score,
            )
    return len(entries)


def get_cooccurrence_for_feature(
    engine: Engine, feature_id: int, *, limit: int
) -> list[CooccurrencePair]:
    """指定 feature_id を含む共起ペアを score 降順で返す。

    Args:
        engine: SQLAlchemy ``Engine``。
        feature_id: 対象 feature_id。
        limit: 取得上限 (>0)。

    Returns:
        ``CooccurrencePair`` 列。
    """
    if limit <= 0:
        return []
    sql = text(
        """
        SELECT feature_left, feature_right, same_file_count,
               same_folder_count, score
          FROM feature_cooccurrence
         WHERE feature_left = :fid OR feature_right = :fid
         ORDER BY score DESC, feature_left, feature_right
         LIMIT :lim
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"fid": int(feature_id), "lim": int(limit)}
        ).fetchall()
    return [_row_to_pair(r) for r in rows]


def count_cooccurrence_pairs(engine: Engine) -> int:
    """``feature_cooccurrence`` の総件数を返す。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM feature_cooccurrence")).fetchone()
    return int(row[0]) if row is not None else 0


def _row_to_pair(r: Any) -> CooccurrencePair:
    return CooccurrencePair(
        feature_left=int(r[0]),
        feature_right=int(r[1]),
        same_file_count=int(r[2]),
        same_folder_count=int(r[3]),
        score=float(r[4]),
    )


__all__ = [
    "CooccurrenceUpsert",
    "bulk_upsert_cooccurrence",
    "count_cooccurrence_pairs",
    "get_cooccurrence_for_feature",
    "upsert_cooccurrence",
]
