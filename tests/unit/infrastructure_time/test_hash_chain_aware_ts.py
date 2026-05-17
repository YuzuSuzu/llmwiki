"""Hash chain aware UTC ts 後方互換テスト (T24-J、Issue P1 #1)。

``HashChainAuditWriter`` は T24-J で aware UTC ISO 文字列 (``...+00:00``) を
``audit_log.ts`` に書き込むようになった。本テストは:

1. 新規 row 書込 + verify_chain が aware ts でも壊れない
2. naive ts と aware ts の混在 (旧行 + 新行) でも verify_chain が動く
3. 過去に書かれた naive ts は **そのまま** 不変に保持され、再 hash で一致する
   (audit_log は append-only、上書き禁止)

を確認する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.db.connection import create_audit_engine
from feature_locator.infrastructure.audit.hash_chain import (
    HashChainAuditWriter,
    verify_chain,
)


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture()
def audit_writer(
    tmp_path: Path, project_root: Path
) -> tuple[SqlAlchemyAuditGateway, HashChainAuditWriter]:
    db = tmp_path / "audit.db"
    _apply_migrations(db, project_root)
    engine = create_audit_engine(str(db))
    gw = SqlAlchemyAuditGateway(engine)
    return gw, HashChainAuditWriter(gw)


def test_aware_utc_ts_format_in_new_row(
    audit_writer: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
) -> None:
    """新規 append された行の ts は ``+00:00`` 接尾辞 (aware UTC ISO) を持つ。"""
    gw, writer = audit_writer
    audit_id = writer.append(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
    )
    last = gw.get_last_audit_row()
    assert last is not None
    assert last.audit_id == audit_id
    # T24-J: aware UTC を ISO で書込 → ``+00:00`` を含む
    assert "+00:00" in last.ts, f"expected aware UTC ISO with +00:00, got {last.ts!r}"


def test_verify_chain_with_aware_ts(
    audit_writer: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
) -> None:
    """aware UTC ts で書かれた行群が verify_chain で OK となる回帰。"""
    gw, writer = audit_writer
    for i in range(5):
        # user_id=None: FK 制約回避 (本テストの主旨は ts フォーマット、users 表は対象外)
        writer.append(
            action="search",
            user_id=None,
            resource_type="query",
            resource_id=i,
            allowed=True,
        )
    result = verify_chain(gw)
    assert result.ok is True, result.error_message
    assert result.checked_rows == 5
    assert result.first_broken_audit_id is None


def test_verify_chain_handles_explicit_naive_ts_legacy(
    audit_writer: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
) -> None:
    """**過去の naive ts 行** をシミュレーションし、verify_chain が aware/naive
    混在のチェーンでも壊れないことを確認 (後方互換 P1 #1)。

    audit_log.ts は payload の一部として hash 計算に入るが、書込時の
    文字列をそのまま再計算に使うため、文字列が変わらなければ aware/naive
    の差はチェーンの正当性に影響しない。
    """
    from datetime import datetime as _dt

    gw, writer = audit_writer

    # 過去行: naive ts (T24-J 以前のフォーマット) で append
    legacy_naive = _dt(2026, 1, 1, 0, 0, 0)  # tz-naive
    writer.append(
        action="login",
        user_id=None,
        resource_type=None,
        resource_id=None,
        allowed=True,
        ts=legacy_naive,
    )
    # 新規行: aware ts (T24-J 以降の既定)
    writer.append(
        action="search",
        user_id=None,
        resource_type="query",
        resource_id=42,
        allowed=True,
    )

    result = verify_chain(gw)
    assert result.ok is True, f"aware/naive mixed chain broken: {result.error_message}"
    assert result.checked_rows == 2


def test_verify_chain_meta_with_aware_ts(
    audit_writer: tuple[SqlAlchemyAuditGateway, HashChainAuditWriter],
) -> None:
    """``append_meta`` (audit_meta_log) も aware ts で書込 → verify OK 同型。"""
    gw, writer = audit_writer
    for i in range(3):
        # actor_user_id=None: users 表 FK 制約を回避 (本テストの主旨は ts フォーマット)
        writer.append_meta(
            actor_user_id=None,
            action="audit_view",
            target_range=f"range-{i}",
        )
    # メタチェーン側は専用 verify が無いため、最後の hash が取得できることを確認
    last_meta_hash = gw.get_last_audit_meta_hash()
    assert last_meta_hash is not None
    assert len(last_meta_hash) == 64  # sha256 hex
