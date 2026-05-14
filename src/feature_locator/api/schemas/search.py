"""検索 API スキーマ (T12 Phase 6 / FR-08)。

`/search-feature` / `/folder-profile` / `/evidence` の I/O モデル。

参照:
- doc/output/03_api_design.md v0.3 §3.2 (Search endpoints)
- doc/output/01_requirements.md v1.0 FR-08 / NFR-S-10
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: ページサイズの既定値 / 上限 (NFR-P-04 と整合)。
DEFAULT_PAGE_LIMIT: int = 20
MAX_PAGE_LIMIT: int = 100


class FacetBucket(BaseModel):
    """ファセット 1 項目。"""

    model_config = ConfigDict(extra="forbid")

    value: str
    count: int = Field(..., ge=0)


class Facet(BaseModel):
    """ファセット集計 1 種類。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., description="ex: 'project' / 'category'")
    buckets: list[FacetBucket] = Field(default_factory=list)


class SearchHit(BaseModel):
    """検索結果 1 件 (FR-08)。"""

    model_config = ConfigDict(extra="forbid")

    feature_id: int
    canonical_name: str
    score: float = Field(..., ge=0.0, le=1.0)
    file_count: int = Field(..., ge=0)
    project_labels: list[str] = Field(default_factory=list)
    snippet: str | None = None


class SearchFeatureRequest(BaseModel):
    """``GET /search-feature`` のクエリ正規化用 (内部利用)。"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=512)
    limit: int = Field(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT)
    cursor: str | None = None
    facets: list[str] = Field(default_factory=list)


class SearchFeatureResponse(BaseModel):
    """``GET /search-feature`` のレスポンス。"""

    model_config = ConfigDict(extra="forbid")

    hits: list[SearchHit]
    facets: list[Facet] = Field(default_factory=list)
    next_cursor: str | None = None
    total_estimated: int = Field(..., ge=0)


class FolderProfileResponse(BaseModel):
    """``GET /folder-profile`` のレスポンス概要。"""

    model_config = ConfigDict(extra="forbid")

    folder_id: int
    path: str
    label: str
    file_count: int = Field(..., ge=0)
    feature_count: int = Field(..., ge=0)
    archived: bool = False


class EvidenceLine(BaseModel):
    """エビデンス 1 件 (file_id の前後文脈)。"""

    model_config = ConfigDict(extra="forbid")

    line_no: int
    snippet: str


class EvidenceResponse(BaseModel):
    """``GET /evidence`` のレスポンス。"""

    model_config = ConfigDict(extra="forbid")

    file_id: int
    path: str
    lines: list[EvidenceLine] = Field(default_factory=list)


__all__ = [
    "DEFAULT_PAGE_LIMIT",
    "MAX_PAGE_LIMIT",
    "EvidenceLine",
    "EvidenceResponse",
    "Facet",
    "FacetBucket",
    "FolderProfileResponse",
    "SearchFeatureRequest",
    "SearchFeatureResponse",
    "SearchHit",
]
