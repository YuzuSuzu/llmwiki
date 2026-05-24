"""監査ログアプリケーションサービス (T16 Phase 9c)。

責務:
    - ``record_event``: hash chain で 1 行 append
    - ``verify_integrity``: チェーン全体の改ざん検知
    - ``sync_anchor``: 外部 anchor へ最新 row_hash を送信

import-linter 整合:
    本ファイルは ``application`` 層のため ``db.raw`` を直接 import しない。
    ``feature_locator.audit.db_gateways.SqlAlchemyAuditGateway`` 経由で
    アクセスする (``auth_service`` と同じ pattern)。

参照:
- doc/output/01_requirements.md v1.0 NFR-S-13
- doc/output/04_architecture.md v0.4 ADR-013
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.db.connection import create_audit_engine, get_default_db_path
from feature_locator.infrastructure.audit.anchor_sync import (
    Anchor,
    AnchorSyncReport,
    AnchorSyncService,
    LocalFileAnchor,
)
from feature_locator.infrastructure.audit.hash_chain import (
    ChainVerificationResult,
    HashChainAuditWriter,
    verify_chain,
)

logger = logging.getLogger(__name__)


def _hash_query(query: str | None) -> str | None:
    """クエリ文字列を sha256 hex に変換する (NFR-S-14 平文保存禁止)。"""
    if not query:
        return None
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


class AuditService:
    """監査ログの記録 / 検証 / anchor 同期を司るサービス。"""

    def __init__(
        self,
        *,
        gateway: SqlAlchemyAuditGateway,
        writer: HashChainAuditWriter,
        anchor_sync: AnchorSyncService,
    ) -> None:
        """初期化。"""
        self._gw = gateway
        self._writer = writer
        self._anchor_sync = anchor_sync

    def record_event(
        self,
        *,
        action: str,
        user_id: int | None,
        resource_type: str | None,
        resource_id: int | None,
        allowed: bool,
        query: str | None = None,
        metadata: dict[str, Any] | None = None,
        ts: datetime | None = None,
    ) -> int:
        """監査イベントを hash chain で記録する。

        Args:
            action: ``audit_log.CHECK`` 制約に従う action 値。
            user_id: 実行ユーザ ID。
            resource_type: 対象リソース種別。
            resource_id: 対象 ID。
            allowed: 許可/拒否。
            query: クエリ平文 (内部で sha256 化、生は保存しない)。
            metadata: 追加 dict (機密フィールドは ID のみ)。
            ts: 書込時刻 (省略時は現在時刻)。

        Returns:
            ``audit_id``。

        Raises:
            ValueError: ``action`` が空、``allowed`` 型不正。
        """
        if not action:
            raise ValueError("action must be a non-empty string")
        return self._writer.append(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            allowed=bool(allowed),
            query_hash=_hash_query(query),
            metadata=metadata,
            ts=ts,
        )

    def verify_integrity(
        self, *, from_audit_id: int | None = None
    ) -> ChainVerificationResult:
        """``audit_log`` チェーンを検証する (NFR-S-13)。

        Args:
            from_audit_id: 検証開始 ``audit_id`` (None で全件)。

        Returns:
            ``ChainVerificationResult``。
        """
        result = verify_chain(self._gw, from_audit_id=from_audit_id)

        # T24-BE (TR-INC-5): chain 切断は CRITICAL incident (CLI から移動)。
        if not result.ok:
            try:
                from feature_locator.observability import (
                    Category,
                    Severity,
                    emit_incident,
                )
                emit_incident(
                    severity=Severity.CRITICAL,
                    category=Category.AUDIT_CHAIN_BROKEN,
                    title="audit_log hash chain 整合性違反",
                    detail={
                        "checked_rows": result.checked_rows,
                        "first_broken_audit_id": result.first_broken_audit_id,
                        "error_message": result.error_message,
                    },
                    source="application.audit_service.verify_integrity",
                    runbook="doc/runbooks/db_operations.md#uc6-t1-audit_log-の-hash-chain-検証",
                )
            except Exception:
                import logging as _log
                _log.getLogger(__name__).exception(
                    "incident_emit_failed",
                    extra={"event": "incident.emit_failed", "trigger": "audit_service.verify_integrity"},
                )
        return result

    def sync_anchor(self) -> AnchorSyncReport:
        """最新 row_hash を anchor に同期する (ADR-013)。"""
        return self._anchor_sync.sync_once()


@dataclass(frozen=True)
class AuditServices:
    """監査 DI 一式 (``AuthServices`` / ``AclServices`` と同型)。"""

    engine: Engine
    gateway: SqlAlchemyAuditGateway
    writer: HashChainAuditWriter
    anchor: Anchor
    anchor_sync: AnchorSyncService
    audit_service: AuditService


def build_audit_services(
    engine: Engine,
    *,
    anchor: Anchor | None = None,
) -> AuditServices:
    """``Engine`` + 任意の Anchor から ``AuditServices`` を構築する。"""
    gateway = SqlAlchemyAuditGateway(engine)
    writer = HashChainAuditWriter(gateway)
    real_anchor: Anchor = anchor or LocalFileAnchor()
    anchor_sync = AnchorSyncService(gateway=gateway, anchor=real_anchor)
    audit_service = AuditService(
        gateway=gateway, writer=writer, anchor_sync=anchor_sync
    )
    return AuditServices(
        engine=engine,
        gateway=gateway,
        writer=writer,
        anchor=real_anchor,
        anchor_sync=anchor_sync,
        audit_service=audit_service,
    )


def audit_services_from_db_path(
    db_path: str | Path | None = None,
    *,
    anchor: Anchor | None = None,
) -> AuditServices:
    """DB パスから ``AuditServices`` を構築する (CLI / 統合テスト用)。

    Notes:
        audit_log は ``files`` 等と同じ DB に存在する (initial_schema)。
        ``create_audit_engine`` (busy_timeout=30s) で writer 単一化対応。
    """
    path = str(db_path) if db_path is not None else get_default_db_path()
    engine = create_audit_engine(path)
    return build_audit_services(engine, anchor=anchor)
