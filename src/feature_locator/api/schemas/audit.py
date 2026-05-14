"""監査ログ API スキーマ (T12 Phase 6 / FR-19 / NFR-S-13)。

参照:
- doc/output/03_api_design.md v0.3 §3.6 (Audit endpoints)
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: 1 リクエストで返す最大件数 (UI ページングを過剰にしない目的)。
AUDIT_MAX_LIMIT: int = 500
AUDIT_DEFAULT_LIMIT: int = 100


class AuditEventResponse(BaseModel):
    """監査ログ 1 件。"""

    model_config = ConfigDict(extra="forbid")

    audit_id: int
    ts: str
    action: str
    user_id: int | None
    resource_type: str | None
    resource_id: int | None
    allowed: bool
    query_hash: str | None
    row_hash: str | None = None


class AuditListResponse(BaseModel):
    """``GET /admin/audit-log`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    events: list[AuditEventResponse] = Field(default_factory=list)
    total: int = Field(..., ge=0)
    next_cursor: str | None = None


__all__ = [
    "AUDIT_DEFAULT_LIMIT",
    "AUDIT_MAX_LIMIT",
    "AuditEventResponse",
    "AuditListResponse",
]
