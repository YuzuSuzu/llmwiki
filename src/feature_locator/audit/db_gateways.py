"""Audit gateway 具象 (T16 Phase 9c)。

``application.audit_service`` から見たときの ``AuditRepository`` 役。
``auth.db_gateways`` / ``acl.db_gateways`` と同型で、``db.raw.audit_repo``
を委譲する薄いラッパ層。import-linter 契約
``no_raw_db_from_application`` を満たすための glue。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

from sqlalchemy.engine import Engine

from feature_locator.db.raw import audit_archive_repo, audit_repo
from feature_locator.db.raw.audit_repo import (
    AuditInsert,
    AuditMetaInsert,
    AuditRow,
)

# Re-export raw DTO + archive repo facade for application layer
# (R2-M-1: application から db.raw 直接 import 回避するため、audit gateway
# 経由で ``audit_archive_repo`` を露出する)。
__all__ = [
    "AuditInsert",
    "AuditMetaInsert",
    "AuditRow",
    "SqlAlchemyAuditGateway",
    "audit_archive_repo",
]

logger = logging.getLogger(__name__)


class SqlAlchemyAuditGateway:
    """``audit_repo`` を委譲し application 層に提供する gateway。

    本 gateway は ``db.raw`` を application から隠蔽する薄い層。
    トランザクション境界は ``audit_repo`` の各関数が自前で持つ。
    """

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- audit_log ------------------------------------------------------
    def insert_audit_row(self, entry: AuditInsert) -> int:
        """``audit_log`` 1 行 INSERT。"""
        return audit_repo.insert_audit_row(self._engine, entry)

    def get_last_audit_row(self) -> AuditRow | None:
        """最新行 (prev_hash 源泉)。"""
        return audit_repo.get_last_audit_row(self._engine)

    def iter_audit_rows(self, *, from_id: int | None = None) -> Iterator[AuditRow]:
        """全行を ``audit_id`` 昇順 iter。"""
        return audit_repo.iter_audit_rows(self._engine, from_id=from_id)

    def count_audit_rows(self) -> int:
        """``audit_log`` 件数。"""
        return audit_repo.count_audit_rows(self._engine)

    # ---- audit_meta_log -------------------------------------------------
    def insert_audit_meta(self, entry: AuditMetaInsert) -> int:
        """``audit_meta_log`` 1 行 INSERT。"""
        return audit_repo.insert_audit_meta(self._engine, entry)

    def get_last_audit_meta_hash(self) -> str | None:
        """``audit_meta_log`` 最新 row_hash。"""
        return audit_repo.get_last_audit_meta_hash(self._engine)
