"""機能詳細 API スキーマ (T12 Phase 6)。

参照:
- doc/output/03_api_design.md v0.3 §3.4 (Feature detail endpoints)
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from feature_locator.api.schemas.similarity import FeatureRef


class FeatureProjectsResponse(BaseModel):
    """``GET /feature-projects`` (機能→プロジェクト) レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    feature: FeatureRef
    projects: list[dict[str, str | int]] = Field(default_factory=list)


class FeatureDetailResponse(BaseModel):
    """``GET /feature/{feature_id}`` 相当 (代表ファイル / score / alias)。"""

    model_config = ConfigDict(extra="forbid")

    feature: FeatureRef
    aliases: list[str] = Field(default_factory=list)
    file_count: int = Field(..., ge=0)
    representative_file_id: int | None = None


__all__ = ["FeatureDetailResponse", "FeatureProjectsResponse"]
