"""ヘルスチェック handler (T12 Phase 6 / NFR-M-02)。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """``/health`` のレスポンス。"""

    model_config = ConfigDict(extra="forbid")

    status: str
    component: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """liveness probe。

    Notes:
        DB / 認証等の依存チェックは ``/health/ready`` (T22 で追加予定) に分離する。
        本エンドポイントは認証不要 (auth_middleware の PUBLIC_PATHS に含まれる)。
    """
    return HealthResponse(status="ok", component="feature-locator-api")


__all__ = ["router"]
