"""``feature_aliases`` テーブルの低レベル CRUD (T09 Phase 3 / NFR-Q-07)。

UNIQUE(feature_id, alias) を活用し、INSERT OR IGNORE で重複を握りつぶす。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AliasInsert:
    """1 件分の alias 入力 DTO。"""

    feature_id: int
    alias: str
    confidence: float = 1.0
    source: str = "rule"


def upsert_alias(
    conn: Connection,
    *,
    feature_id: int,
    alias: str,
    confidence: float = 1.0,
    source: str = "rule",
) -> int:
    """``feature_aliases`` UPSERT (重複は ON CONFLICT で confidence 更新)。

    Returns:
        ``alias_id`` (新規挿入時は ``lastrowid``、既存時はその id)。
    """
    if not alias:
        raise ValueError("alias must not be empty")
    # 既存をまず確認
    row = conn.execute(
        text(
            "SELECT alias_id FROM feature_aliases "
            "WHERE feature_id = :fid AND alias = :a"
        ),
        {"fid": int(feature_id), "a": alias},
    ).fetchone()
    if row is not None:
        # confidence をより高い方に更新 (NFR-Q-07 取りこぼし防止)
        conn.execute(
            text(
                "UPDATE feature_aliases SET confidence = MAX(confidence, :c), "
                "source = :s WHERE alias_id = :aid"
            ),
            {"c": float(confidence), "s": source, "aid": int(row[0])},
        )
        return int(row[0])

    result = conn.execute(
        text(
            "INSERT INTO feature_aliases (feature_id, alias, confidence, source) "
            "VALUES (:fid, :a, :c, :s) RETURNING alias_id"
        ),
        {
            "fid": int(feature_id),
            "a": alias,
            "c": float(confidence),
            "s": source,
        },
    )
    return int(result.scalar_one())


def bulk_upsert_aliases(engine: Engine, entries: Sequence[AliasInsert]) -> int:
    """alias を bulk UPSERT し、追加された件数を返す。"""
    if not entries:
        return 0
    added = 0
    with engine.begin() as conn:
        for e in entries:
            row = conn.execute(
                text(
                    "SELECT alias_id FROM feature_aliases "
                    "WHERE feature_id = :fid AND alias = :a"
                ),
                {"fid": int(e.feature_id), "a": e.alias},
            ).fetchone()
            if row is None:
                conn.execute(
                    text(
                        "INSERT INTO feature_aliases "
                        "(feature_id, alias, confidence, source) "
                        "VALUES (:fid, :a, :c, :s)"
                    ),
                    {
                        "fid": int(e.feature_id),
                        "a": e.alias,
                        "c": float(e.confidence),
                        "s": e.source,
                    },
                )
                added += 1
    return added


def get_aliases(engine: Engine, feature_id: int) -> list[str]:
    """指定 feature_id の alias 列を返す (alias 昇順)。"""
    sql = text(
        "SELECT alias FROM feature_aliases WHERE feature_id = :fid ORDER BY alias"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
    return [str(r[0]) for r in rows]
