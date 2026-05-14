"""管理 handler (T12 Phase 6 / FR-23、step-up MFA 必須)。

エンドポイント:
    - POST /admin/users
    - GET /admin/users
    - DELETE /admin/users/{username}
    - POST /admin/users/{username}/totp-reset

すべて step-up MFA (sessions.step_up_verified_at) を要求する。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Path, status

from feature_locator.api.deps import get_user_admin_service, require_step_up
from feature_locator.api.schemas.admin import (
    TotpResetResponse,
    UserCreateRequest,
    UserCreateResponse,
    UserDisableResponse,
    UserListResponse,
    UserView,
)
from feature_locator.api.schemas.errors import ValidationFailed
from feature_locator.application.admin.user_admin_service import UserAdminService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])


def _mask_sid(sid: str | None) -> str | None:
    """SID 末尾 RID を伏字化する (cli._mask_sid 同等)。"""
    if not sid:
        return None
    parts = sid.split("-")
    if len(parts) <= 3:
        return sid
    parts[-1] = "***"
    return "-".join(parts)


def _user_to_view(user: Any) -> UserView:
    """``User`` (domain) → ``UserView`` (DTO) 変換。"""
    return UserView(
        user_id=int(user.user_id),
        username=str(user.username),
        display_name=user.display_name,
        is_admin=bool(user.is_admin),
        status=str(user.status.value if hasattr(user.status, "value") else user.status),
        sid_masked=_mask_sid(user.sid),
        created_at=str(user.created_at),
    )


@router.post(
    "/users",
    response_model=UserCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    body: UserCreateRequest,
    _: Any = Depends(require_step_up),
    service: UserAdminService = Depends(get_user_admin_service),
) -> UserCreateResponse:
    """ユーザ作成 (admin + step-up 必須)。"""
    try:
        result = service.add_user(
            body.username,
            password=body.password,
            display_name=body.display_name,
            is_admin=body.is_admin,
            sid=body.sid,
            lookup_sid=body.lookup_sid,
        )
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc

    return UserCreateResponse(
        user=_user_to_view(result.user),
        totp_provisioning_uri=result.totp_provisioning_uri,
    )


@router.get("/users", response_model=UserListResponse)
def list_users(
    include_disabled: bool = False,
    _: Any = Depends(require_step_up),
    service: UserAdminService = Depends(get_user_admin_service),
) -> UserListResponse:
    """ユーザ一覧。"""
    users = service.list_users(include_disabled=include_disabled)
    views = [_user_to_view(u) for u in users]
    return UserListResponse(users=views, total=len(views))


@router.delete(
    "/users/{username}",
    response_model=UserDisableResponse,
)
def disable_user(
    username: str = Path(..., min_length=1, max_length=64),
    _: Any = Depends(require_step_up),
    service: UserAdminService = Depends(get_user_admin_service),
) -> UserDisableResponse:
    """ユーザ無効化。"""
    ok = service.disable_user(username)
    return UserDisableResponse(username=username, disabled=bool(ok))


@router.post(
    "/users/{username}/totp-reset",
    response_model=TotpResetResponse,
)
def reset_totp(
    username: str = Path(..., min_length=1, max_length=64),
    _: Any = Depends(require_step_up),
    service: UserAdminService = Depends(get_user_admin_service),
) -> TotpResetResponse:
    """TOTP secret 再発行。"""
    try:
        result = service.reset_totp(username)
    except LookupError as exc:
        raise ValidationFailed(str(exc)) from exc
    return TotpResetResponse(
        username=username, provisioning_uri=result.provisioning_uri
    )


__all__ = ["router"]
