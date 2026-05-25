"""``MetricsSourcePort`` の SQLite 実装 (T24-BK-c / TR-DB-17)。

observability 層から SQL / PRAGMA を分離し、テーブル名 / クエリ詳細は本実装に集約する。
read-only コネクション + 性能最適化 PRAGMA を使う。

参照:
- ``doc/runbooks/observability_dashboard.md``
- ``src/feature_locator/observability/metrics.py`` (利用側)
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from feature_locator.domain.ports.metrics_source import (
    DbFileSizes,
    MetricsSourcePort,
    TableCounts,
)

logger = logging.getLogger(__name__)


class SqliteMetricsSource(MetricsSourcePort):
    """``state/index.db`` を read-only で集計するメトリクスソース。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _open_readonly(self) -> sqlite3.Connection | None:
        """read-only コネクションを開く。DB 不存在なら None。"""
        if not self._db_path.exists():
            return None
        try:
            conn = sqlite3.connect(
                f"file:{self._db_path}?mode=ro", uri=True, timeout=5.0
            )
            # scrape 性能最適化 PRAGMA (S2 DR Round 1)
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA cache_size = -20000")  # 20 MB
            conn.execute("PRAGMA temp_store = MEMORY")
            return conn
        except sqlite3.Error as exc:
            logger.warning(
                "sqlite_metrics_source: open failed",
                extra={"error": str(exc), "db_path": str(self._db_path)},
            )
            return None

    def get_table_counts(self) -> TableCounts:
        conn = self._open_readonly()
        if conn is None:
            return TableCounts(0, 0, 0, 0, 0)
        try:
            def _count(sql: str) -> int:
                try:
                    row = conn.execute(sql).fetchone()
                    return int(row[0]) if row else 0
                except sqlite3.Error:
                    return 0

            return TableCounts(
                files_active=_count("SELECT count(*) FROM files WHERE status='active'"),
                files_deleted=_count("SELECT count(*) FROM files WHERE status='deleted'"),
                file_acls=_count("SELECT count(*) FROM file_acls"),
                feature_acls=_count("SELECT count(*) FROM feature_acls"),
                acl_cache=_count("SELECT count(*) FROM acl_cache"),
            )
        finally:
            conn.close()

    def get_db_file_sizes(self) -> DbFileSizes:
        db_bytes = 0
        wal_bytes = 0
        fts_bytes = 0
        try:
            if self._db_path.exists():
                db_bytes = self._db_path.stat().st_size
            wal_path = self._db_path.with_suffix(self._db_path.suffix + "-wal")
            if wal_path.exists():
                wal_bytes = wal_path.stat().st_size
        except OSError as exc:
            logger.warning(
                "sqlite_metrics_source: file stat failed",
                extra={"error": str(exc)},
            )

        # body_fts のサイズは dbstat 経由
        conn = self._open_readonly()
        if conn is not None:
            try:
                row = conn.execute(
                    "SELECT SUM(pgsize) FROM dbstat WHERE name LIKE 'body_fts%'"
                ).fetchone()
                fts_bytes = int(row[0]) if row and row[0] else 0
            except sqlite3.Error:
                fts_bytes = 0
            finally:
                conn.close()

        return DbFileSizes(
            db_file_bytes=db_bytes,
            wal_file_bytes=wal_bytes,
            body_fts_bytes=fts_bytes,
        )

    def get_audit_log_last_ts(self) -> float | None:
        conn = self._open_readonly()
        if conn is None:
            return None
        try:
            row = conn.execute(
                "SELECT MAX(strftime('%s', ts)) FROM audit_log"
            ).fetchone()
            if row and row[0]:
                return float(row[0])
            return None
        except sqlite3.Error:
            return None
        finally:
            conn.close()


__all__ = ["SqliteMetricsSource"]
