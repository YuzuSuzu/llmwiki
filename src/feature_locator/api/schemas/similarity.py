"""類似機能 / 影響範囲 API スキーマ (T12 Phase 6 / FR-06 / FR-29)。

参照:
- doc/output/03_api_design.md v0.3 §3.3 (Similarity / Impact endpoints)
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class FeatureRef(BaseModel):
    """機能の最小参照。"""

    model_config = ConfigDict(extra="forbid")

    feature_id: int
    canonical_name: str


class SimilarFeatureHit(BaseModel):
    """類似機能 1 件。"""

    model_config = ConfigDict(extra="forbid")

    feature_id: int
    canonical_name: str
    score: float = Field(..., ge=0.0, le=1.0)
    reason: str
    computed_by: str


class SimilarFeatureResponse(BaseModel):
    """``GET /similar-features`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    feature: FeatureRef
    similars: list[SimilarFeatureHit] = Field(default_factory=list)


class FileImpactRef(BaseModel):
    """影響を受けるファイル参照。"""

    model_config = ConfigDict(extra="forbid")

    file_id: int
    path: str
    score: float = Field(..., ge=0.0, le=1.0)
    project_label: str | None = None
    modified_at: str | None = None
    archived: bool = False


class CooccurrenceRef(BaseModel):
    """共起ペア 1 件 (出力用)。"""

    model_config = ConfigDict(extra="forbid")

    feature_left: int
    feature_right: int
    same_file_count: int = Field(..., ge=0)
    same_folder_count: int = Field(..., ge=0)
    score: float = Field(..., ge=0.0, le=1.0)


class ImpactAnalysisResponse(BaseModel):
    """``GET /impact-analysis`` レスポンス。

    Notes:
        ``categorized`` キーは ``FileCategory`` の文字列値
        (manual / spec / config / log / other)。
    """

    model_config = ConfigDict(extra="forbid")

    feature: FeatureRef
    co_occurring: list[CooccurrenceRef] = Field(default_factory=list)
    categorized: dict[str, list[FileImpactRef]] = Field(default_factory=dict)
    archived: list[FileImpactRef] = Field(default_factory=list)
    representative_file: FileImpactRef | None = None
    acl_filtered: bool = False


class FeatureProjectsResponse(BaseModel):
    """``GET /feature-projects`` レスポンス。"""

    model_config = ConfigDict(extra="forbid")

    feature: FeatureRef
    projects: list[dict[str, str | int]] = Field(default_factory=list)


__all__ = [
    "CooccurrenceRef",
    "FeatureProjectsResponse",
    "FeatureRef",
    "FileImpactRef",
    "ImpactAnalysisResponse",
    "SimilarFeatureHit",
    "SimilarFeatureResponse",
]
