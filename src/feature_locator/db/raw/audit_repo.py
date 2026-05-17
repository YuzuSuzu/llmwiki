"""``audit_log`` / ``audit_meta_log`` テーブルの低レベル CRUD (T16 Phase 9c)。

対象テーブル:
    - ``audit_log`` (hash chain 監査トレイル、NFR-S-13)
    - ``audit_meta_log`` (監査閲覧操作の二次監査)

設計方針:
    ``db.raw`` は ``domain`` を import しない (layered contract)。
    raw DTO (``AuditRow``) を返し、上位層 (``audit.db_gateways``) で
    application 層との結線を担う。

参照:
- ``db/migrations/versions/20260514_0001_initial_schema.py`` (DDL)
- doc/output/01_requirements.md v1.0 NFR-S-13
- doc/output/04_architecture.md v0.4 §11 / ADR-013
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


# ============================================================================
# DTO
# ============================================================================


@dataclass(frozen=True)
class AuditRow:
    """``audit_log`` テーブル 1 行の raw 表現 (domain 非依存)。"""

    audit_id: int
    user_id: int | None
    action: str
    resource_type: str | None
    resource_id: int | None
    allowed: bool
    query_hash: str | None
    metadata_json: str | None
    prev_hash: str
    row_hash: str
    ts: str  # ISO8601 文字列


@dataclass(frozen=True)
class AuditInsert:
    """``insert_audit_row`` の入力 DTO。"""

    user_id: int | None
    action: str
    resource_type: str | None
    resource_id: int | None
    allowed: bool
    query_hash: str | None
    metadata_json: str | None
    prev_hash: str
    row_hash: str
    ts: str  # ISO8601


_SELECT_COLUMNS = (
    "audit_id, user_id, action, resource_type, resource_id, allowed, "
    "query_hash, metadata, prev_hash, row_hash, ts"
)


def _row_to_audit(row: tuple) -> AuditRow:
    """SQL 行 → ``AuditRow``。"""
    return AuditRow(
        audit_id=int(row[0]),
        user_id=int(row[1]) if row[1] is not None else None,
        action=str(row[2]),
        resource_type=str(row[3]) if row[3] is not None else None,
        resource_id=int(row[4]) if row[4] is not None else None,
        allowed=bool(row[5]),
        query_hash=str(row[6]) if row[6] is not None else None,
        metadata_json=str(row[7]) if row[7] is not None else None,
        prev_hash=str(row[8]),
        row_hash=str(row[9]),
        ts=str(row[10]),
    )


# ============================================================================
# audit_log
# ============================================================================


def insert_audit_row(engine: Engine, entry: AuditInsert) -> int:
    """``audit_log`` に 1 行 INSERT する (hash chain 担保は上位層)。

    Args:
        engine: SQLAlchemy ``Engine``。
        entry: 全フィールド + 計算済 ``prev_hash`` / ``row_hash``。

    Returns:
        新規 ``audit_id``。
    """
    sql = text(
        """
        INSERT INTO audit_log (
            user_id, action, resource_type, resource_id, allowed,
            query_hash, metadata, prev_hash, row_hash, ts
        )
        VALUES (
            :user_id, :action, :resource_type, :resource_id, :allowed,
            :query_hash, :metadata, :prev_hash, :row_hash, :ts
        )
        """
    )
    params = {
        "user_id": entry.user_id,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "allowed": 1 if entry.allowed else 0,
        "query_hash": entry.query_hash,
        "metadata": entry.metadata_json,
        "prev_hash": entry.prev_hash,
        "row_hash": entry.row_hash,
        "ts": entry.ts,
    }
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.lastrowid or 0)


def get_last_audit_row(engine: Engine) -> AuditRow | None:
    """最新行 (``audit_id DESC LIMIT 1``) を取得。hash chain の prev_hash 源泉。"""
    # S608 (SQL injection) 偽陽性: _SELECT_COLUMNS は固定 column 名定数のみ
    sql = text(
        f"SELECT {_SELECT_COLUMNS} FROM audit_log "  # noqa: S608
        "ORDER BY audit_id DESC LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(sql).fetchone()
    return _row_to_audit(tuple(row)) if row is not None else None


def iter_audit_rows(
    engine: Engine, *, from_id: int | None = None
) -> Iterator[AuditRow]:
    """``audit_id`` 昇順で全行を yield する (``verify_chain`` 用)。

    Args:
        engine: SQLAlchemy ``Engine``。
        from_id: 検証開始 ``audit_id`` (None なら全件)。
    """
    if from_id is None:
        sql = text(f"SELECT {_SELECT_COLUMNS} FROM audit_log ORDER BY audit_id ASC")  # noqa: S608
        params: dict[str, int] = {}
    else:
        sql = text(
            f"SELECT {_SELECT_COLUMNS} FROM audit_log "  # noqa: S608
            "WHERE audit_id >= :from_id ORDER BY audit_id ASC"
        )
        params = {"from_id": int(from_id)}
    with engine.connect() as conn:
        for row in conn.execute(sql, params):
            yield _row_to_audit(tuple(row))


def count_audit_rows(engine: Engine) -> int:
    """``audit_log`` 件数 (監視 / smoke 用)。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM audit_log")).fetchone()
    return int(row[0]) if row is not None else 0


# ============================================================================
# audit_meta_log (監査閲覧操作の二次監査、NFR-S-13)
# ============================================================================


@dataclass(frozen=True)
class AuditMetaInsert:
    """``audit_meta_log`` 1 行の入力 DTO。"""

    actor_user_id: int | None
    action: str
    target_range: str | None
    prev_hash: str
    row_hash: str
    ts: str


def insert_audit_meta(engine: Engine, entry: AuditMetaInsert) -> int:
    """``audit_meta_log`` に 1 行 INSERT する。"""
    sql = text(
        """
        INSERT INTO audit_meta_log (
            actor_user_id, action, target_range, prev_hash, row_hash, ts
        )
        VALUES (
            :actor_user_id, :action, :target_range, :prev_hash, :row_hash, :ts
        )
        """
    )
    params = {
        "actor_user_id": entry.actor_user_id,
        "action": entry.action,
        "target_range": entry.target_range,
        "prev_hash": entry.prev_hash,
        "row_hash": entry.row_hash,
        "ts": entry.ts,
    }
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.lastrowid or 0)


def get_last_audit_meta_hash(engine: Engine) -> str | None:
    """``audit_meta_log`` 最新 row_hash (chain 源泉)。"""
    sql = text(
        "SELECT row_hash FROM audit_meta_log ORDER BY meta_id DESC LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(sql).fetchone()
    return str(row[0]) if row is not None else None
