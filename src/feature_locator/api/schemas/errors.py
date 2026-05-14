"""API エラーレスポンス (T12 Phase 6)。

設計方針:
    - 内部スタックトレース / SQL は ``detail`` に漏らさない。
    - ``code`` は ``snake_case``、UI / CLI 双方で利用可能にする。
    - 例外型は ``api.app`` の ``exception_handler`` で HTTP ステータスへマップ。

参照:
- doc/output/03_api_design.md v0.3 §4 (Error Model)
- doc/output/01_requirements.md v1.0 NFR-S-07
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    """全エラー共通のレスポンス body 構造。

    Attributes:
        code: ``unauthorized`` / ``access_denied`` / ``validation_error`` 等。
        message: 利用者向け概要メッセージ (日本語 OK)。
        detail: 補助情報 dict (機密値は禁止)。
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., description="安定的エラーコード。", examples=["access_denied"])
    message: str = Field(..., description="人間向けメッセージ。")
    detail: dict[str, str] | None = Field(
        default=None, description="補助情報 (機密値は含めない)。"
    )


# ---------------------------------------------------------------------------
# 例外クラス (api.app の exception_handler で HTTP コードにマップ)
# ---------------------------------------------------------------------------


class ApiError(Exception):
    """全 API エラーの基底クラス。"""

    #: HTTP ステータス
    status_code: int = 500
    #: ``ErrorResponse.code``
    code: str = "internal_error"

    def __init__(
        self, message: str, *, detail: dict[str, str] | None = None
    ) -> None:
        """初期化。"""
        super().__init__(message)
        self.message = message
        self.detail = detail


class Unauthorized(ApiError):
    """認証情報が無い / 失効した場合 (401)。"""

    status_code = 401
    code = "unauthorized"


class AccessDenied(ApiError):
    """認可拒否 (403、NFR-S-07)。"""

    status_code = 403
    code = "access_denied"


class ValidationFailed(ApiError):
    """入力検証エラー (422)。"""

    status_code = 422
    code = "validation_error"


class TooManyRequests(ApiError):
    """レート制限超過 (429)。"""

    status_code = 429
    code = "too_many_requests"


class InvalidCursor(ValidationFailed):
    """cursor pagination の payload が不正 (422)。"""

    code = "invalid_cursor"


__all__ = [
    "AccessDenied",
    "ApiError",
    "ErrorResponse",
    "InvalidCursor",
    "TooManyRequests",
    "Unauthorized",
    "ValidationFailed",
]
