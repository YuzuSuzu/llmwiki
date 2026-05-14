"""類似機能 / 影響範囲 / 機能-プロジェクト handler (T12 Phase 6 / FR-06 / FR-29)。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query

from feature_locator.api.deps import (
    get_acl_services,
    get_impact_service,
    get_verified_session,
)
from feature_locator.api.schemas.errors import AccessDenied, ValidationFailed
from feature_locator.api.schemas.similarity import (
    CooccurrenceRef,
    FeatureProjectsResponse,
    FeatureRef,
    FileImpactRef,
    ImpactAnalysisResponse,
    SimilarFeatureHit,
    SimilarFeatureResponse,
)
from feature_locator.application.acl_service import AclServices
from feature_locator.application.impact_service import ImpactAnalysisService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["similarity"])


def _file_ref_to_dto(ref: Any) -> FileImpactRef:
    """domain FileRef → API DTO 変換。"""
    return FileImpactRef(
        file_id=int(ref.file_id),
        path=str(ref.path),
        score=float(ref.score),
        project_label=ref.project_label,
        modified_at=ref.modified_at,
        archived=bool(ref.archived),
    )


@router.get("/similar-features", response_model=SimilarFeatureResponse)
def similar_features(
    feature_id: int = Query(..., ge=1),
    verified: Any = Depends(get_verified_session),
    impact_service: ImpactAnalysisService = Depends(get_impact_service),
) -> SimilarFeatureResponse:
    """類似機能取得 (FR-06)。"""
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")
    try:
        similars_raw = impact_service.get_similar_features(int(feature_id))
    except LookupError as exc:
        raise ValidationFailed(str(exc)) from exc

    # ImpactAnalysisService.get_similar_features は dict のリストを返す
    similars = [
        SimilarFeatureHit(
            feature_id=int(s["feature_id"]),
            canonical_name=str(s["canonical_name"]),
            score=float(s["score"]),
            reason=str(s["reason"]),
            computed_by=str(s["computed_by"]),
        )
        for s in similars_raw
    ]
    return SimilarFeatureResponse(
        feature=FeatureRef(
            feature_id=int(feature_id),
            canonical_name="",  # 名前は CLI と同様 caller が補完
        ),
        similars=similars,
    )


@router.get("/impact-analysis", response_model=ImpactAnalysisResponse)
def impact_analysis(
    feature_id: int = Query(..., ge=1),
    verified: Any = Depends(get_verified_session),
    impact_service: ImpactAnalysisService = Depends(get_impact_service),
    acl_services: AclServices = Depends(get_acl_services),
) -> ImpactAnalysisResponse:
    """影響範囲調査 (FR-29)。

    NFR-S-10 visibility filter:
        ``requesting_sid`` を渡し、類似計算前に ACL 絞り込みを行う。
    """
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")

    # impact_service は内部で AclQueryService を呼ぶ
    # → コンテナの acl_query_service を渡せるよう wrapper を用意する
    impact_service._acl = acl_services.query_service  # type: ignore[attr-defined]

    try:
        report = impact_service.analyze(
            int(feature_id), requesting_sid=str(verified.user.sid)
        )
    except LookupError as exc:
        raise ValidationFailed(str(exc)) from exc

    categorized = {
        cat.value: [_file_ref_to_dto(r) for r in refs]
        for cat, refs in report.categorized.items()
    }
    return ImpactAnalysisResponse(
        feature=FeatureRef(
            feature_id=int(report.feature_id),
            canonical_name=report.feature_name,
        ),
        co_occurring=[
            CooccurrenceRef(
                feature_left=int(p.feature_left),
                feature_right=int(p.feature_right),
                same_file_count=int(p.same_file_count),
                same_folder_count=int(p.same_folder_count),
                score=float(p.score),
            )
            for p in report.co_occurring
        ],
        categorized=categorized,
        archived=[_file_ref_to_dto(r) for r in report.archived],
        representative_file=(
            _file_ref_to_dto(report.representative_file)
            if report.representative_file is not None
            else None
        ),
        acl_filtered=bool(report.meta.get("acl_filtered", False)),
    )


@router.get("/feature-projects", response_model=FeatureProjectsResponse)
def feature_projects(
    feature_id: int = Query(..., ge=1),
    verified: Any = Depends(get_verified_session),
    impact_service: ImpactAnalysisService = Depends(get_impact_service),
) -> FeatureProjectsResponse:
    """機能→プロジェクト逆引き (T10 連携)。"""
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")
    try:
        labels = impact_service.get_project_labels(int(feature_id))
    except LookupError as exc:
        raise ValidationFailed(str(exc)) from exc

    return FeatureProjectsResponse(
        feature=FeatureRef(
            feature_id=int(labels["feature_id"]),
            canonical_name=str(labels["feature_name"]),
        ),
        projects=list(labels.get("projects", [])),
    )


__all__ = ["router"]
