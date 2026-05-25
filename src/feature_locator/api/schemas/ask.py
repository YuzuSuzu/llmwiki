"""/ask API スキーマ (T14 Phase 8 / FR-11)。

参照:
    - doc/output/01_requirements.md v1.0 FR-11 / AC-05a / AC-05b
    - doc/output/03_api_design.md v0.3 §6 (POST /ask)
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AskStatus(StrEnum):
    """``AskResponse.status`` の取り得る値。"""

    OK = "ok"
    VALIDATION_FAILED = "validation_failed"
    NOT_AVAILABLE = "not_available"
    NO_RESULTS = "no_results"  # T24-BR: DB hit 0 件、AI 推論回避


class AskSource(BaseModel):
    """回答の根拠とした構造化検索結果 1 件 (UI 表示用)。"""

    model_config = ConfigDict(extra="forbid")

    feature_id: int = Field(..., ge=1)
    canonical_name: str
    file_count: int = Field(..., ge=0)
    project_labels: list[str] = Field(default_factory=list)


class AskRequest(BaseModel):
    """POST /ask リクエスト body。"""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        ..., min_length=1, max_length=1000, description="自然言語質問 (max 1000 chars)"
    )


class AskResponse(BaseModel):
    """POST /ask レスポンス body (status=ok 時)。"""

    model_config = ConfigDict(extra="forbid")

    status: AskStatus = AskStatus.OK
    answer: str
    sources: list[AskSource] = Field(default_factory=list)
    model: str | None = None
    latency_ms: int = Field(default=0, ge=0)


__all__ = [
    "AskRequest",
    "AskResponse",
    "AskSource",
    "AskStatus",
]
