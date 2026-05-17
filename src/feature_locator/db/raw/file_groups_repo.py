"""``file_groups`` テーブルの低レベル CRUD (T10 Phase 4 / FR-27)。

api / application 層からの直接 import は ``.importlinter`` で禁止
(``no_raw_db_from_application``)。``similarity.db_gateways`` 経由で呼ぶ。

参照:
- doc/output/01_requirements.md v1.0 FR-27
- db/migrations/versions/20260514_0001_initial_schema.py (DDL)

FD-C4: ``representative_file_id`` は二段 INSERT で NULL 許容、後追い更新する。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from feature_locator.domain.models.similarity import (
    DEFAULT_EDIT_DISTANCE_THRESHOLD,
    FileGroup,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FileGroupRow:
    """``file_groups`` raw 表現。"""

    group_id: int
    group_key: str
    representative_file_id: int | None
    edit_distance_threshold: int


def upsert_file_group(
    conn: Connection,
    *,
    group_key: str,
    edit_distance_threshold: int = DEFAULT_EDIT_DISTANCE_THRESHOLD,
) -> int:
    """``file_groups`` を UPSERT し ``group_id`` を返す。

    Args:
        conn: 進行中のトランザクション接続。
        group_key: 一意キー (UNIQUE 制約)。
        edit_distance_threshold: グループ化に使った閾値。

    Returns:
        ``group_id``。

    Raises:
        ValueError: ``group_key`` が空。
    """
    if not group_key:
        raise ValueError("group_key must not be empty")
    row = conn.execute(
        text("SELECT group_id FROM file_groups WHERE group_key = :k"),
        {"k": group_key},
    ).fetchone()
    if row is not None:
        gid = int(row[0])
        # 閾値だけ更新 (representative は別 API)
        conn.execute(
            text(
                "UPDATE file_groups "
                "   SET edit_distance_threshold = :th, "
                "       updated_at = CURRENT_TIMESTAMP "
                " WHERE group_id = :gid"
            ),
            {"th": int(edit_distance_threshold), "gid": gid},
        )
        return gid
    result = conn.execute(
        text(
            "INSERT INTO file_groups (group_key, edit_distance_threshold) "
            "VALUES (:k, :th) RETURNING group_id"
        ),
        {"k": group_key, "th": int(edit_distance_threshold)},
    )
    return int(result.scalar_one())


def set_representative(
    conn: Connection,
    *,
    group_id: int,
    file_id: int,
) -> None:
    """グループの代表ファイルを設定する (FD-C4 二段 INSERT の 2 段目)。"""
    conn.execute(
        text(
            "UPDATE file_groups "
            "   SET representative_file_id = :fid, "
            "       updated_at = CURRENT_TIMESTAMP "
            " WHERE group_id = :gid"
        ),
        {"fid": int(file_id), "gid": int(group_id)},
    )


def add_member(
    conn: Connection,
    *,
    group_id: int,
    file_id: int,
) -> None:
    """``files.file_group_id`` を上書きしてメンバ登録する。"""
    conn.execute(
        text(
            "UPDATE files SET file_group_id = :gid, "
            "       updated_at = CURRENT_TIMESTAMP "
            " WHERE file_id = :fid"
        ),
        {"gid": int(group_id), "fid": int(file_id)},
    )


def get_file_group(engine: Engine, group_id: int) -> FileGroup | None:
    """1 グループ取得 (member_file_ids も同梱)。"""
    sql = text(
        "SELECT group_id, group_key, representative_file_id, "
        "       edit_distance_threshold "
        "  FROM file_groups WHERE group_id = :gid"
    )
    members_sql = text(
        "SELECT file_id FROM files WHERE file_group_id = :gid ORDER BY file_id"
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"gid": int(group_id)}).fetchone()
        if row is None:
            return None
        members = conn.execute(members_sql, {"gid": int(group_id)}).fetchall()
    return FileGroup(
        group_id=int(row[0]),
        group_key=str(row[1]),
        representative_file_id=int(row[2]) if row[2] is not None else None,
        member_file_ids=tuple(int(m[0]) for m in members),
        edit_distance_threshold=int(row[3]),
    )


def list_file_groups(engine: Engine) -> list[FileGroupRow]:
    """全 file_groups 一覧 (group_id 昇順)。"""
    sql = text(
        "SELECT group_id, group_key, representative_file_id, "
        "       edit_distance_threshold "
        "  FROM file_groups ORDER BY group_id"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [_row_to_group_row(r) for r in rows]


def count_file_groups(engine: Engine) -> int:
    """``file_groups`` の件数。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM file_groups")).fetchone()
    return int(row[0]) if row is not None else 0


def _row_to_group_row(r: Any) -> FileGroupRow:
    return FileGroupRow(
        group_id=int(r[0]),
        group_key=str(r[1]),
        representative_file_id=int(r[2]) if r[2] is not None else None,
        edit_distance_threshold=int(r[3]),
    )


@dataclass(frozen=True)
class FileForGroup:
    """同フォルダ・命名グループ化に必要な ``files`` の射影。"""

    file_id: int
    file_name: str
    folder_id: int
    folder_path: str
    modified_at: str | None


def fetch_files_for_grouping(
    engine: Engine, *, only_active: bool = True
) -> list[FileForGroup]:
    """グループ化対象ファイル一覧を返す (active + body 反映済を優先)。

    Returns:
        ``FileForGroup`` 列 (folder_id 昇順、file_id 昇順)。
    """
    # S608 (SQL injection) 偽陽性: where は固定 2 文字列のいずれか
    where = "f.status = 'active'" if only_active else "1=1"
    sql = text(
        "SELECT f.file_id, f.file_name, f.folder_id, "  # noqa: S608
        "       fo.folder_path, f.modified_at "
        "  FROM files f "
        "  JOIN folders fo ON fo.folder_id = f.folder_id "
        f" WHERE {where} "
        " ORDER BY f.folder_id, f.file_id"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [
        FileForGroup(
            file_id=int(r[0]),
            file_name=str(r[1]),
            folder_id=int(r[2]),
            folder_path=str(r[3]),
            modified_at=str(r[4]) if r[4] is not None else None,
        )
        for r in rows
    ]


def clear_file_group_assignments(engine: Engine) -> int:
    """全ファイルの ``file_group_id`` を NULL に戻す (再計算時の冪等性)。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "UPDATE files SET file_group_id = NULL, "
                "       updated_at = CURRENT_TIMESTAMP "
                " WHERE file_group_id IS NOT NULL"
            )
        )
    return int(res.rowcount or 0)


__all__ = [
    "FileForGroup",
    "FileGroupRow",
    "add_member",
    "clear_file_group_assignments",
    "count_file_groups",
    "fetch_files_for_grouping",
    "get_file_group",
    "list_file_groups",
    "set_representative",
    "upsert_file_group",
]
