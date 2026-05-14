"""認証 API スキーマ (T12 Phase 6 / FR-14)。

`/auth/login` / `/auth/logout` / `/auth/totp-verify` の I/O モデル。

参照:
- doc/output/03_api_design.md v0.3 §3.1 (Authentication endpoints)
- doc/output/01_requirements.md v1.0 FR-14 / NFR-S-05
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: TOTP コード桁数 (RFC 6238)。
TOTP_CODE_LENGTH: int = 6


class LoginRequest(BaseModel):
    """``POST /auth/login`` のリクエスト body。"""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=512)
    totp_code: str | None = Field(
        default=None,
        min_length=TOTP_CODE_LENGTH,
        max_length=TOTP_CODE_LENGTH,
        pattern=r"^[0-9]+$",
        description="admin ユーザは必須。",
    )


class SessionInfo(BaseModel):
    """セッション概要 (機密情報は含めない)。"""

    model_config = ConfigDict(extra="forbid")

    user_id: int
    username: str
    display_name: str | None
    is_admin: bool
    expires_at: str = Field(..., description="ISO8601 UTC。")
    step_up_verified: bool = False


class LoginResponse(BaseModel):
    """``POST /auth/login`` の成功レスポンス。

    Notes:
        ``token`` / ``csrf_token`` は平文で 1 度だけ返す。
        以後は HttpOnly Cookie ``fl_session`` と CSRF ヘッダで送る。
    """

    model_config = ConfigDict(extra="forbid")

    session: SessionInfo
    token: str = Field(..., description="bearer token (平文・1 度だけ返却)。")
    csrf_token: str = Field(..., description="CSRF token (平文・1 度だけ返却)。")


class TotpChallenge(BaseModel):
    """admin TOTP 検証エンドポイントのリクエスト。"""

    model_config = ConfigDict(extra="forbid")

    totp_code: str = Field(
        ...,
        min_length=TOTP_CODE_LENGTH,
        max_length=TOTP_CODE_LENGTH,
        pattern=r"^[0-9]+$",
    )
    step_up: bool = Field(
        default=False, description="True で step_up_verified_at を更新。"
    )


class TotpVerifyResponse(BaseModel):
    """TOTP 検証結果。"""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    step_up_verified: bool


class LogoutResponse(BaseModel):
    """ログアウト結果。"""

    model_config = ConfigDict(extra="forbid")

    ok: bool


__all__ = [
    "TOTP_CODE_LENGTH",
    "LoginRequest",
    "LoginResponse",
    "LogoutResponse",
    "SessionInfo",
    "TotpChallenge",
    "TotpVerifyResponse",
]
