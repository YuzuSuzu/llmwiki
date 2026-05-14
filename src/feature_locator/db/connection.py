"""SQLAlchemy 接続 + PRAGMA 適用 (T06 Phase 1)。

参照: 02_functional_design.md v0.4 §3.7.1 共通 PRAGMA

PRAGMA (全接続共通):
- ``journal_mode = WAL``  (FD-W2 同時読込性能)
- ``synchronous = NORMAL`` (FD §3.7.1)
- ``busy_timeout = 5000`` (一般接続)
- ``foreign_keys = ON``    (整合性必須)
- ``cache_size = -64000``  (約 64MB)
- ``temp_store = MEMORY``

audit 専用接続は ``busy_timeout = 30000`` を使用 (writer 単一化、FD-M2)。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

#: 既定 DB パス (alembic.ini と整合)
DEFAULT_DB_PATH: str = "state/index.db"


def _apply_pragmas(
    dbapi_connection: Any,
    connection_record: Any,
    *,
    busy_timeout_ms: int = 5000,
) -> None:
    """SQLite PRAGMA を 1 接続に適用する (FD §3.7.1)。

    Args:
        dbapi_connection: SQLAlchemy ``connect`` イベントの DBAPI 接続。
        connection_record: SQLAlchemy 内部レコード (未使用)。
        busy_timeout_ms: ``busy_timeout`` ミリ秒。一般 5000 / audit 30000。
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA cache_size = -64000")
        cursor.execute("PRAGMA temp_store = MEMORY")
    finally:
        cursor.close()


def _ensure_parent_dir(db_path: str) -> None:
    """SQLite DB ファイルの親ディレクトリを用意する (``state/`` 等)。"""
    p = Path(db_path)
    parent = p.parent
    if str(parent) not in ("", ".") and not parent.exists():
        parent.mkdir(parents=True, exist_ok=True)
        logger.info("created parent directory", extra={"dir": str(parent)})


def _build_sqlite_url(db_path: str | Path) -> str:
    """ローカル SQLite の URL を生成する。

    Args:
        db_path: DB ファイル絶対 or 相対パス、``:memory:``、SQLAlchemy URL のいずれか。

    Returns:
        ``sqlite:///...`` 形式の URL。
    """
    s = str(db_path)
    if s.startswith("sqlite:"):
        return s
    if s == ":memory:":
        return "sqlite:///:memory:"
    # Windows パスでも ``sqlite:///`` で OK
    return f"sqlite:///{s}"


def create_app_engine(
    db_path: str | Path = DEFAULT_DB_PATH,
    *,
    busy_timeout_ms: int = 5000,
    echo: bool = False,
) -> Engine:
    """アプリケーション用 (reader + 一般 writer) Engine を生成する。

    Args:
        db_path: DB ファイルパス、``:memory:`` も可。
        busy_timeout_ms: 一般接続の busy_timeout。
        echo: SQL ロギング (デバッグ用)。

    Returns:
        PRAGMA 適用済の SQLAlchemy ``Engine``。
    """
    db_path_str = str(db_path)
    if db_path_str not in (":memory:",) and not db_path_str.startswith("sqlite:"):
        _ensure_parent_dir(db_path_str)

    url = _build_sqlite_url(db_path)
    # SQLite + check_same_thread=False は接続プール上の必要設定
    engine = create_engine(
        url,
        echo=echo,
        future=True,
        connect_args={"check_same_thread": False, "timeout": busy_timeout_ms / 1000.0},
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: Any, connection_record: Any) -> None:
        _apply_pragmas(dbapi_connection, connection_record, busy_timeout_ms=busy_timeout_ms)

    return engine


def create_audit_engine(
    db_path: str | Path = "state/audit/audit_log.db",
    *,
    echo: bool = False,
) -> Engine:
    """audit 専用 Engine を生成する (busy_timeout = 30s, FD-M2 writer 単一化)。

    Args:
        db_path: audit DB のパス。
        echo: SQL ロギング。

    Returns:
        PRAGMA 適用済 + busy_timeout=30s の ``Engine``。
    """
    return create_app_engine(db_path, busy_timeout_ms=30_000, echo=echo)


def get_default_db_path() -> str:
    """環境変数 ``FEATURE_LOCATOR_DB_PATH`` または既定パスを返す。"""
    return os.environ.get("FEATURE_LOCATOR_DB_PATH", DEFAULT_DB_PATH)
