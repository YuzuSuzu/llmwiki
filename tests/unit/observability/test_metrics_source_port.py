"""MetricsSourcePort + SqliteMetricsSource テスト (T24-BK-c / TR-DB-17)。

Hexagonal port-adapter の動作を検証:
1. FakeMetricsSource を注入して collect_all が動く (テスト分離)
2. SqliteMetricsSource が実 SQLite から正しく集計
3. 不正 DB / 不存在 DB で例外なく 0 を返す
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from feature_locator.domain.ports.metrics_source import (
    DbFileSizes,
    MetricsSourcePort,
    TableCounts,
)
from feature_locator.infrastructure.observability.sqlite_metrics_source import (
    SqliteMetricsSource,
)
from feature_locator.observability import metrics


class FakeMetricsSource:
    """テスト用 Fake、明示的に値を返す。"""

    def __init__(
        self,
        counts: TableCounts | None = None,
        sizes: DbFileSizes | None = None,
        last_ts: float | None = None,
    ) -> None:
        self._counts = counts or TableCounts(0, 0, 0, 0, 0)
        self._sizes = sizes or DbFileSizes(0, 0, 0)
        self._last_ts = last_ts

    def get_table_counts(self) -> TableCounts:
        return self._counts

    def get_db_file_sizes(self) -> DbFileSizes:
        return self._sizes

    def get_audit_log_last_ts(self) -> float | None:
        return self._last_ts


@pytest.fixture(autouse=True)
def reset_cache() -> None:
    metrics._cache.force_refresh()


def test_collect_with_fake_source(tmp_path: Path) -> None:
    """Fake source を注入すれば SQLite なしで集計できる。"""
    fake = FakeMetricsSource(
        counts=TableCounts(
            files_active=100,
            files_deleted=5,
            file_acls=350,
            feature_acls=75,
            acl_cache=42,
        ),
        sizes=DbFileSizes(
            db_file_bytes=1024 * 1024 * 50,
            wal_file_bytes=1024 * 1024 * 2,
            body_fts_bytes=1024 * 1024 * 30,
        ),
        last_ts=1716628800.0,
    )

    metrics.collect_all(
        db_path=tmp_path / "no.db",
        incident_log_path=tmp_path / "no.jsonl",
        metrics_source=fake,
        force=True,
    )

    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")

    assert "fl_files_active 100.0" in text
    assert "fl_files_deleted 5.0" in text
    assert "fl_file_acls_rows 350.0" in text
    assert "fl_feature_acls_rows 75.0" in text
    assert "fl_acl_cache_rows 42.0" in text


def test_sqlite_metrics_source_with_real_db(tmp_path: Path) -> None:
    """SqliteMetricsSource が実 SQLite から件数を取得できる。"""
    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.executescript("""
            CREATE TABLE files (file_id INTEGER PRIMARY KEY, status TEXT);
            CREATE TABLE file_acls (acl_id INTEGER PRIMARY KEY);
            CREATE TABLE feature_acls (acl_id INTEGER PRIMARY KEY);
            CREATE TABLE acl_cache (cache_id INTEGER PRIMARY KEY);
            CREATE TABLE audit_log (audit_id INTEGER PRIMARY KEY, ts TEXT);
            INSERT INTO files (status) VALUES ('active'), ('active'), ('deleted');
            INSERT INTO file_acls DEFAULT VALUES;
            INSERT INTO file_acls DEFAULT VALUES;
            INSERT INTO audit_log (ts) VALUES ('2026-05-25 12:00:00');
        """)
        conn.commit()
    finally:
        conn.close()

    source = SqliteMetricsSource(db)
    counts = source.get_table_counts()
    assert counts.files_active == 2
    assert counts.files_deleted == 1
    assert counts.file_acls == 2
    assert counts.feature_acls == 0
    assert counts.acl_cache == 0

    sizes = source.get_db_file_sizes()
    assert sizes.db_file_bytes > 0
    # body_fts table 不在なので 0
    assert sizes.body_fts_bytes == 0

    last_ts = source.get_audit_log_last_ts()
    assert last_ts is not None


def test_sqlite_metrics_source_handles_missing_db(tmp_path: Path) -> None:
    """DB 不存在時は例外なく 0 を返す。"""
    source = SqliteMetricsSource(tmp_path / "nonexistent.db")
    counts = source.get_table_counts()
    assert counts == TableCounts(0, 0, 0, 0, 0)

    sizes = source.get_db_file_sizes()
    assert sizes == DbFileSizes(0, 0, 0)

    assert source.get_audit_log_last_ts() is None


def test_port_protocol_compliance() -> None:
    """SqliteMetricsSource と FakeMetricsSource が両方 MetricsSourcePort を満たす。"""
    sqlite_src: MetricsSourcePort = SqliteMetricsSource(Path("dummy.db"))
    fake_src: MetricsSourcePort = FakeMetricsSource()
    # 型チェッカーが Protocol 適合を保証 (Runtime check は省略)
    assert hasattr(sqlite_src, "get_table_counts")
    assert hasattr(fake_src, "get_table_counts")
