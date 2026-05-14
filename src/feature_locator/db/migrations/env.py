"""Alembic 環境設定。

参照: 機能設計書 02_functional_design.md v0.3 §3.7.1 共通 PRAGMA
- WAL モード、busy_timeout 5s、foreign_keys=ON、synchronous=NORMAL、cache_size=-64000
- audit 専用接続は別途 busy_timeout=30s (writer 単一化、FD-M2)
"""

from __future__ import annotations

import logging
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, event, pool

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

logger = logging.getLogger("alembic.env")

# target_metadata は SQLAlchemy ORM を使う場合に設定 (PoC では生 DDL のため None)
target_metadata = None


def _ensure_state_dir() -> None:
    """state/ ディレクトリが存在しなければ作成 (.gitignore で除外済み)。"""
    state_dir = Path("state")
    state_dir.mkdir(parents=True, exist_ok=True)


def _apply_pragmas(dbapi_connection, connection_record) -> None:
    """SQLite PRAGMA 設定 (FD §3.7.1)。"""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.execute("PRAGMA synchronous = NORMAL")
    cursor.execute("PRAGMA busy_timeout = 5000")
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA cache_size = -64000")
    cursor.execute("PRAGMA temp_store = MEMORY")
    cursor.close()


def run_migrations_offline() -> None:
    """オフライン (SQL 生成のみ、DB 接続なし) モード。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """オンライン (実 DB 接続) モード。"""
    _ensure_state_dir()
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    # PRAGMA を全接続に適用
    event.listen(connectable, "connect", _apply_pragmas)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
