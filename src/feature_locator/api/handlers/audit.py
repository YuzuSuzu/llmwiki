"""監査ログ閲覧 handler (T12 Phase 6 / FR-19、step-up MFA 必須)。

NFR-S-13:
    audit_log は hash chain で改ざん検知可能。本エンドポイントでは
    row_hash を返し、整合性検証を任意で実行できるようにする。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query

from feature_locator.api.cursor import CursorState, decode_cursor, encode_cursor
from feature_locator.api.deps import get_audit_services, require_step_up_for_audit
from feature_locator.api.schemas.audit import (
    AUDIT_DEFAULT_LIMIT,
    AUDIT_MAX_LIMIT,
    AuditEventResponse,
    AuditListResponse,
)
from feature_locator.application.audit_service import AuditServices

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["audit"])


@router.get("/audit-log", response_model=AuditListResponse)
def get_audit_log(
    from_audit_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=AUDIT_DEFAULT_LIMIT, ge=1, le=AUDIT_MAX_LIMIT),
    cursor: str | None = Query(default=None),
    _: Any = Depends(require_step_up_for_audit),
    audit_services: AuditServices = Depends(get_audit_services),
) -> AuditListResponse:
    """監査ログ閲覧 (admin OR audit_viewer + step-up MFA 必須、T22-B)。"""
    offset = 0
    if cursor:
        state = decode_cursor(cursor)
        offset = max(0, int(state.offset))

    gateway = audit_services.gateway
    total = gateway.count_audit_rows()
    iterator = gateway.iter_audit_rows(from_id=from_audit_id)
    rows = list(iterator)

    page = rows[offset : offset + limit]
    events = [
        AuditEventResponse(
            audit_id=int(r.audit_id),
            ts=str(r.ts),
            action=str(r.action),
            user_id=r.user_id,
            resource_type=r.resource_type,
            resource_id=r.resource_id,
            allowed=bool(r.allowed),
            query_hash=r.query_hash,
            row_hash=r.row_hash,
        )
        for r in page
    ]
    next_cursor: str | None = None
    if (offset + len(events)) < len(rows):
        next_cursor = encode_cursor(
            CursorState(offset=offset + len(events), sort_key="audit_id_asc")
        )
    return AuditListResponse(
        events=events, total=int(total), next_cursor=next_cursor
    )


__all__ = ["router"]
