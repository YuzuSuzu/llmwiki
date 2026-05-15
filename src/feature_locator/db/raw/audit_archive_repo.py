"""監査ログアーカイブ DB の低レベル CRUD (R2-M-1)。

R2-M-1: ``application.admin.audit_retention_service`` から ``sqlite3`` 直接
呼び出しを排除するための分離レイヤ。アーカイブ DB は本 DB とは独立した
SQLite ファイル (``state/audit/archive/audit_YYYYMM.db``) で、SQLAlchemy
``audit_engine`` の流儀 (busy_timeout 30s / WAL / foreign_keys) を踏襲する。

import-linter 整合:
    本ファイルは ``db.raw`` 層であるため ``sqlite3`` を含む任意の DB API を
    使用してよい。``application`` 層からは本リポジトリ経由のみアクセスする。

R2-C-2 連携:
    2-phase commit 用に ``write_to_tmp`` (準備フェーズ) と ``promote_tmp``
    (確定フェーズ) を提供する。途中障害時は ``cleanup_orphan_tmp`` で
    残骸を掃除できる。

参照:
- doc/output/32_code_quality_review_t19_t20_round2.md M-1 / C-2
- doc/output/04_architecture.md v0.4 ADR-013
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: アーカイブ DB に書き込む 1 行の raw タプル型。
#: ``(audit_id, user_id, action, resource_type, resource_id, allowed,
#:   query_hash, metadata, prev_hash, row_hash, ts)``
ArchiveRow = tuple[
    int,
    int | None,
    str,
    str | None,
    int | None,
    int,
    str | None,
    str | None,
    str,
    str,
    str,
]


@dataclass(frozen=True)
class ArchiveTarget:
    """アーカイブ書込先 (R2-C-2 2-phase commit 用)。

    Attributes:
        final_path: 最終的なアーカイブ DB ファイルパス。
        tmp_path: 準備フェーズで書き込む一時ファイルパス。promote 時に
            rename される。
    """

    final_path: Path
    tmp_path: Path

    @classmethod
    def for_month(cls, archive_dir: Path, month_tag: str) -> ArchiveTarget:
        """月タグ (``YYYYMM``) から書込先ペアを作る。"""
        return cls(
            final_path=archive_dir / f"audit_{month_tag}.db",
            tmp_path=archive_dir / f"audit_{month_tag}.db.tmp",
        )


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """アーカイブ DB に audit_log 同等の最小スキーマを用意する。

    検証に必要な列のみを保持し、本 DB と完全互換ではない (法令対応保管は
    別途運用ランブックの 7 年保持と組合せる想定)。
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            audit_id INTEGER PRIMARY KEY,
            user_id INTEGER,
            action TEXT NOT NULL,
            resource_type TEXT,
            resource_id INTEGER,
            allowed INTEGER NOT NULL,
            query_hash TEXT,
            metadata TEXT,
            prev_hash TEXT NOT NULL,
            row_hash TEXT NOT NULL,
            ts TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_archive_ts ON audit_log(ts)")


def _connect(path: Path) -> sqlite3.Connection:
    """共通 PRAGMA を当てた sqlite3 接続を返す (db.raw 内部利用専用)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def write_to_tmp(
    target: ArchiveTarget,
    rows: Sequence[ArchiveRow],
) -> None:
    """準備フェーズ: ``.db.tmp`` に bulk insert + commit する (R2-C-2 phase 1)。

    既存 ``.tmp`` があれば削除してから書き直す (冪等)。最終ファイル
    ``final_path`` には触れない。

    Args:
        target: 書込先。
        rows: 行タプルのシーケンス。

    Raises:
        sqlite3.Error: 書込失敗。
    """
    if target.tmp_path.exists():
        try:
            target.tmp_path.unlink()
        except OSError as exc:
            logger.warning(
                "failed to remove stale tmp archive",
                extra={"path": str(target.tmp_path), "error": str(exc)},
            )
    conn = _connect(target.tmp_path)
    try:
        _ensure_schema(conn)
        conn.executemany(
            """
            INSERT OR REPLACE INTO audit_log (
                audit_id, user_id, action, resource_type, resource_id,
                allowed, query_hash, metadata, prev_hash, row_hash, ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            list(rows),
        )
        conn.commit()
    finally:
        conn.close()


def promote_tmp(target: ArchiveTarget) -> None:
    """確定フェーズ: ``.db.tmp`` を最終 ``.db`` に rename する (R2-C-2 phase 2)。

    既に最終ファイルが存在する場合は **マージ** する (再実行リカバリで
    同月アーカイブが既に確定済の場合)。マージは本 DB DELETE が並行して
    冪等であることに依存する (audit_id PRIMARY KEY + INSERT OR REPLACE)。

    Raises:
        FileNotFoundError: tmp が存在しない。
        sqlite3.Error: マージ失敗。
    """
    if not target.tmp_path.exists():
        raise FileNotFoundError(f"tmp archive not found: {target.tmp_path}")

    if not target.final_path.exists():
        # 単純 rename (同一ボリュームなら原子的)。
        os.replace(target.tmp_path, target.final_path)
        return

    # 既存 final にマージする (重複 audit_id は REPLACE)。
    tmp_conn = _connect(target.tmp_path)
    try:
        rows = tmp_conn.execute(
            "SELECT audit_id, user_id, action, resource_type, resource_id, "
            "allowed, query_hash, metadata, prev_hash, row_hash, ts "
            "FROM audit_log ORDER BY audit_id ASC"
        ).fetchall()
    finally:
        tmp_conn.close()

    final_conn = _connect(target.final_path)
    try:
        _ensure_schema(final_conn)
        final_conn.executemany(
            """
            INSERT OR REPLACE INTO audit_log (
                audit_id, user_id, action, resource_type, resource_id,
                allowed, query_hash, metadata, prev_hash, row_hash, ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        final_conn.commit()
    finally:
        final_conn.close()

    # マージ成功後に tmp を消す。
    try:
        target.tmp_path.unlink()
    except OSError as exc:
        logger.warning(
            "failed to remove merged tmp",
            extra={"path": str(target.tmp_path), "error": str(exc)},
        )


def cleanup_orphan_tmp(target: ArchiveTarget) -> None:
    """残った tmp を削除する (失敗時 orphan 防止、R2-C-2)。"""
    if target.tmp_path.exists():
        try:
            target.tmp_path.unlink()
            logger.info("removed orphan tmp", extra={"path": str(target.tmp_path)})
        except OSError as exc:
            logger.warning(
                "cleanup_orphan_tmp failed",
                extra={"path": str(target.tmp_path), "error": str(exc)},
            )


def archive_exists(target: ArchiveTarget) -> bool:
    """最終アーカイブが既に書かれているか判定する (R2-C-2 リカバリ用)。"""
    return target.final_path.exists()


def tmp_exists(target: ArchiveTarget) -> bool:
    """tmp が存在するか (R2-C-2 リカバリ判定)。"""
    return target.tmp_path.exists()


def count_archived(target: ArchiveTarget) -> int:
    """最終アーカイブの行数を返す (テスト / 整合性検証用)。"""
    if not target.final_path.exists():
        return 0
    conn = _connect(target.final_path)
    try:
        row = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def read_last_row_hash(target: ArchiveTarget) -> str | None:
    """最終アーカイブから最大 audit_id の row_hash を読み出す (R2-C-2 リカバリ)。

    Phase 3 (anchor 書込) 失敗からの再構築で利用する。

    Returns:
        ``last_row_hash`` 文字列。最終ファイル不存在 / 空 のとき ``None``。
    """
    if not target.final_path.exists():
        return None
    conn = _connect(target.final_path)
    try:
        row = conn.execute(
            "SELECT row_hash FROM audit_log "
            "ORDER BY audit_id DESC LIMIT 1"
        ).fetchone()
        return str(row[0]) if row else None
    finally:
        conn.close()


__all__ = [
    "ArchiveRow",
    "ArchiveTarget",
    "archive_exists",
    "cleanup_orphan_tmp",
    "count_archived",
    "promote_tmp",
    "read_last_row_hash",
    "tmp_exists",
    "write_to_tmp",
]
