"""``MetricsSourcePort`` (T24-BK-c / TR-DB-17, TR-DB-19)。

observability 層が SQLite に直接接続するのを避けるための domain port。
具象実装は ``infrastructure/sqlite/sqlite_metrics_source.py``。

Hexagonal 6 層構成での位置:

    observability → application/services/metrics_service.py
                  → MetricsSourcePort (本 port)
                  ← infrastructure/sqlite/sqlite_metrics_source.py

この port を経由することで:

1. テーブル名変更 (例: ``files`` → ``documents``) で observability が壊れない
2. テスト時に ``FakeMetricsSource`` を注入可能 (REGISTRY singleton 問題と独立)
3. SQLite 以外のストア (将来 PostgreSQL / クラウド DB) への移行が容易
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TableCounts:
    """主要テーブルの件数スナップショット (observability 用)。"""

    files_active: int
    files_deleted: int
    file_acls: int
    feature_acls: int
    acl_cache: int


@dataclass(frozen=True)
class DbFileSizes:
    """DB ファイル + 関連ファイルのサイズ (bytes)。"""

    db_file_bytes: int
    wal_file_bytes: int
    body_fts_bytes: int  # dbstat 取得失敗時は 0


class MetricsSourcePort(Protocol):
    """observability 層が依存する port。

    実装側は値の取得失敗時に例外を投げてよい (collector 側で握り潰し)。
    """

    def get_table_counts(self) -> TableCounts:
        """主要テーブルの行数を取得。失敗時は ``OSError`` / ``RuntimeError``。"""
        ...

    def get_db_file_sizes(self) -> DbFileSizes:
        """DB / WAL / body_fts のサイズを取得。失敗時は 0 埋め可。"""
        ...

    def get_audit_log_last_ts(self) -> float | None:
        """最新 audit_log エントリの unix epoch。空 / 失敗時は ``None``。"""
        ...


__all__ = [
    "MetricsSourcePort",
    "TableCounts",
    "DbFileSizes",
]
