"""``features`` テーブルの低レベル CRUD (T09 Phase 3)。

api / application 層からの直接 import は ``.importlinter`` で禁止。
``extraction.db_gateways`` 経由で呼び出すこと。

参照:
- 02_functional_design.md v0.4 §3 features テーブル
- db/migrations/versions/20260514_0001_initial_schema.py
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeatureRecord:
    """``features`` テーブル 1 行の raw 表現。"""

    feature_id: int
    canonical_name: str
    feature_type: str | None
    description_short: str | None
    classifier_version: int
    created_at: str


def upsert_feature(
    conn: Connection,
    *,
    canonical_name: str,
    feature_type: str | None = None,
) -> int:
    """``features`` に UPSERT し ``feature_id`` を返す。

    UNIQUE(canonical_name) を活用、既存なら更新せずに ID 引き返す。

    Args:
        conn: 進行中のトランザクション接続。
        canonical_name: 機能正規名。
        feature_type: 接尾辞 (``機能`` 等)、初回作成時のみ採用。

    Returns:
        ``feature_id``。

    Raises:
        ValueError: ``canonical_name`` が空。
    """
    if not canonical_name:
        raise ValueError("canonical_name must not be empty")

    row = conn.execute(
        text("SELECT feature_id FROM features WHERE canonical_name = :n"),
        {"n": canonical_name},
    ).fetchone()
    if row is not None:
        return int(row[0])

    result = conn.execute(
        text(
            "INSERT INTO features (canonical_name, feature_type) "
            "VALUES (:n, :t) RETURNING feature_id"
        ),
        {"n": canonical_name, "t": feature_type},
    )
    return int(result.scalar_one())


def get_feature_by_name(
    engine: Engine, canonical_name: str
) -> FeatureRecord | None:
    """正規名から 1 件取得する。"""
    if not canonical_name:
        return None
    sql = text(
        "SELECT feature_id, canonical_name, feature_type, description_short, "
        "classifier_version, created_at FROM features WHERE canonical_name = :n"
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"n": canonical_name}).fetchone()
    return _row_to_feature(row) if row is not None else None


def list_features(
    engine: Engine, *, limit: int = 100, offset: int = 0
) -> list[FeatureRecord]:
    """``features`` 一覧を返す (feature_id 昇順)。"""
    if limit <= 0:
        return []
    sql = text(
        "SELECT feature_id, canonical_name, feature_type, description_short, "
        "classifier_version, created_at FROM features "
        "ORDER BY feature_id LIMIT :lim OFFSET :off"
    )
    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"lim": int(limit), "off": max(0, int(offset))}
        ).fetchall()
    return [_row_to_feature(r) for r in rows]


def count_features(engine: Engine) -> int:
    """``features`` の総件数を返す。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM features")).fetchone()
    return int(row[0]) if row is not None else 0


def bulk_upsert_features(
    engine: Engine, names: Sequence[str], *, feature_type: str | None = None
) -> dict[str, int]:
    """機能名群を一括 UPSERT し ``{name: feature_id}`` を返す (重複は無視)。

    Args:
        engine: SQLAlchemy ``Engine``。
        names: canonical_name 列 (重複 OK、内部で dedup)。
        feature_type: 新規作成時の feature_type。

    Returns:
        ``{canonical_name: feature_id}`` のマッピング。
    """
    unique = [n for n in dict.fromkeys(names) if n]
    if not unique:
        return {}
    out: dict[str, int] = {}
    with engine.begin() as conn:
        for n in unique:
            out[n] = upsert_feature(conn, canonical_name=n, feature_type=feature_type)
    return out


def _row_to_feature(r: Any) -> FeatureRecord:
    return FeatureRecord(
        feature_id=int(r[0]),
        canonical_name=str(r[1]),
        feature_type=str(r[2]) if r[2] is not None else None,
        description_short=str(r[3]) if r[3] is not None else None,
        classifier_version=int(r[4]),
        created_at=str(r[5]),
    )
