"""``change_log`` テーブルへのスキャナ変更履歴記録 (T06 Phase 1)。

差分検知の結果 (added / modified / deleted) を 1 件 1 行で蓄積する。
``run_id`` でグループ化し、後続フェーズ (Markdown 変換 / FTS 更新) が
差分のみを処理するためのキーとして利用する。

参照: 02_functional_design.md v0.4 §3.16 change_log
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

ChangeType = Literal["added", "modified", "deleted"]
ALLOWED_TYPES: frozenset[str] = frozenset({"added", "modified", "deleted"})


@dataclass(frozen=True)
class ChangeRecord:
    """``change_log`` 1 行分の入力。

    Attributes:
        source_path: 変更対象の絶対パス。
        change_type: ``added`` / ``modified`` / ``deleted`` のいずれか。
        old_sha256: 変更前の sha256 (added では None)。
        new_sha256: 変更後の sha256 (deleted では None)。
    """

    source_path: str
    change_type: ChangeType
    old_sha256: str | None = None
    new_sha256: str | None = None


def bulk_insert(engine: Engine, run_id: str, records: Sequence[ChangeRecord]) -> int:
    """``change_log`` に変更履歴を一括 INSERT する。

    Args:
        engine: SQLAlchemy ``Engine``。
        run_id: スキャン run の識別子 (idx_change_run で参照)。
        records: 変更履歴。

    Returns:
        実際に INSERT した行数。

    Raises:
        ValueError: ``change_type`` が enum 外。
    """
    if not records:
        return 0

    for r in records:
        if r.change_type not in ALLOWED_TYPES:
            raise ValueError(
                f"invalid change_type: {r.change_type!r} (allowed: {sorted(ALLOWED_TYPES)})"
            )

    sql = text(
        """
        INSERT INTO change_log (run_id, source_path, change_type, old_sha256, new_sha256)
        VALUES (:run_id, :source_path, :change_type, :old_sha256, :new_sha256)
        """
    )
    payload = [
        {
            "run_id": run_id,
            "source_path": r.source_path,
            "change_type": r.change_type,
            "old_sha256": r.old_sha256,
            "new_sha256": r.new_sha256,
        }
        for r in records
    ]
    with engine.begin() as conn:
        conn.execute(sql, payload)
    return len(payload)


def count_by_run(engine: Engine, run_id: str) -> dict[str, int]:
    """指定 run_id の change_type ごとの件数を集計する。

    Args:
        engine: SQLAlchemy ``Engine``。
        run_id: スキャン run の識別子。

    Returns:
        ``{"added": n, "modified": m, "deleted": k}``。
    """
    sql = text(
        "SELECT change_type, COUNT(*) FROM change_log WHERE run_id = :run_id GROUP BY change_type"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"run_id": run_id}).fetchall()
    counts: dict[str, int] = {"added": 0, "modified": 0, "deleted": 0}
    for r in rows:
        ct = str(r[0])
        if ct in counts:
            counts[ct] = int(r[1])
    return counts


def list_recent_run_ids(engine: Engine, limit: int = 10) -> list[str]:
    """直近の run_id 一覧を取得する (デバッグ / レポート用)。

    Args:
        engine: SQLAlchemy ``Engine``。
        limit: 取得件数。

    Returns:
        最新順の run_id 列。
    """
    sql = text(
        "SELECT run_id, MAX(created_at) AS last_at FROM change_log "
        "GROUP BY run_id ORDER BY last_at DESC LIMIT :n"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"n": int(limit)}).fetchall()
    return [str(r[0]) for r in rows]


def filter_distinct_paths(records: Iterable[ChangeRecord]) -> list[ChangeRecord]:
    """同一 source_path で重複した変更を 1 件に正規化する。

    優先順位: ``deleted`` > ``modified`` > ``added``。
    """
    priority = {"added": 0, "modified": 1, "deleted": 2}
    best: dict[str, ChangeRecord] = {}
    for r in records:
        prev = best.get(r.source_path)
        if prev is None or priority[r.change_type] > priority[prev.change_type]:
            best[r.source_path] = r
    return list(best.values())
