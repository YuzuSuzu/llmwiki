"""管理 API スキーマ (T12 Phase 6 / T07 連携)。

参照:
- doc/output/03_api_design.md v0.3 §3.5 (Admin endpoints)
- doc/output/01_requirements.md v1.0 FR-14 / NFR-S-05
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: ユーザ名 / 表示名の制約 (T07 UserAdminService と同等)。
USERNAME_MAX_LEN: int = 64
DISPLAY_NAME_MAX_LEN: int = 128
SID_MAX_LEN: int = 256


class UserCreateRequest(BaseModel):
    """``POST /admin/users`` リクエスト。"""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=1, max_length=USERNAME_MAX_LEN)
    password: str = Field(..., min_length=8, max_length=512)
    display_name: str | None = Field(default=None, max_length=DISPLAY_NAME_MAX_LEN)
    is_admin: bool = False
    sid: str | None = Field(default=None, max_length=SID_MAX_LEN)
    lookup_sid: bool = False


class UserView(BaseModel):
    """ユーザ 1 件の API 表示用。"""

    model_config = ConfigDict(extra="forbid")

    user_id: int
    username: str
    display_name: str | None
    is_admin: bool
    status: str
    sid_masked: str | None
    created_at: str


class UserCreateResponse(BaseModel):
    """``POST /admin/users`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    user: UserView
    totp_provisioning_uri: str | None = Field(
        default=None,
        description="admin の場合のみ返却。クライアントは 1 度だけ表示すること。",
    )


class UserListResponse(BaseModel):
    """``GET /admin/users`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    users: list[UserView] = Field(default_factory=list)
    total: int = Field(..., ge=0)


class UserDisableResponse(BaseModel):
    """``DELETE /admin/users/{username}`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    username: str
    disabled: bool


class TotpResetResponse(BaseModel):
    """``POST /admin/users/{username}/totp-reset`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    username: str
    provisioning_uri: str


__all__ = [
    "TotpResetResponse",
    "UserCreateRequest",
    "UserCreateResponse",
    "UserDisableResponse",
    "UserListResponse",
    "UserView",
]
