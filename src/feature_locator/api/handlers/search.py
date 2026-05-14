"""検索 handler (T12 Phase 6 / FR-08)。

エンドポイント:
    - GET /search-feature (query / cursor / limit、ACL フィルタ済)
    - GET /folder-profile (path 指定)
    - GET /evidence (file_id 指定)

NFR-S-10:
    類似計算と同様、ACL フィルタを「結果生成より前」に適用する。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from feature_locator.api.cursor import CursorState, decode_cursor, encode_cursor
from feature_locator.api.deps import get_search_service, get_verified_session
from feature_locator.api.middleware.acl_middleware import ensure_visible_file_ids
from feature_locator.api.schemas.errors import AccessDenied
from feature_locator.api.schemas.search import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    EvidenceLine,
    EvidenceResponse,
    FolderProfileResponse,
    SearchFeatureResponse,
    SearchHit,
)
from feature_locator.application.search.search_service import SearchService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["search"])


@router.get("/search-feature", response_model=SearchFeatureResponse)
async def search_feature(
    request: Request,
    query: str = Query(..., min_length=1, max_length=512),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    cursor: str | None = Query(default=None),
    verified: Any = Depends(get_verified_session),
    search_service: SearchService = Depends(get_search_service),
) -> SearchFeatureResponse:
    """機能検索。

    Notes:
        - sid が未マップなら 403 (NFR-S-07)。
        - cursor は offset を運ぶ不透明トークン (HMAC 検証)。
    """
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")

    offset = 0
    if cursor:
        state = decode_cursor(cursor)
        offset = max(0, int(state.offset))

    visible = await ensure_visible_file_ids(request)
    hits = search_service.search(
        query, limit=limit, offset=offset, visible_file_ids=visible
    )
    total = search_service.total_matching(query, visible_file_ids=visible)

    next_cursor: str | None = None
    if (offset + len(hits)) < total:
        next_cursor = encode_cursor(
            CursorState(offset=offset + len(hits), sort_key="score_desc")
        )

    return SearchFeatureResponse(
        hits=[
            SearchHit(
                feature_id=h.feature_id,
                canonical_name=h.canonical_name,
                score=h.score,
                file_count=h.file_count,
                project_labels=list(h.project_labels),
                snippet=h.snippet,
            )
            for h in hits
        ],
        facets=[],
        next_cursor=next_cursor,
        total_estimated=int(total),
    )


@router.get("/folder-profile", response_model=FolderProfileResponse)
async def folder_profile(
    path: str = Query(..., min_length=1, max_length=4096),
    verified: Any = Depends(get_verified_session),
) -> FolderProfileResponse:
    """フォルダプロファイル (MVP: T11 連携待ち、現状はスケルトン)。

    Notes:
        path の正規化 / DB lookup は T13 Wiki / T17 で本実装予定。
        現状は 404 ではなく構造化された空レスポンスを返す (UI 開発を止めない)。
    """
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")
    return FolderProfileResponse(
        folder_id=-1,
        path=path,
        label="(pending T11/T13)",
        file_count=0,
        feature_count=0,
        archived=False,
    )


@router.get("/evidence", response_model=EvidenceResponse)
async def evidence(
    request: Request,
    file_id: int = Query(..., ge=1),
    verified: Any = Depends(get_verified_session),
) -> EvidenceResponse:
    """エビデンス取得 (MVP)。

    Notes:
        - file ACL 違反時は 403 (NFR-S-07)。
        - 本実装 (snippet 抽出) は T13 で予定。現状は file_id 確認のみ。
    """
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")

    visible = await ensure_visible_file_ids(request)
    if visible is not None and int(file_id) not in visible:
        raise AccessDenied("file is not visible")

    return EvidenceResponse(
        file_id=int(file_id),
        path="(pending T17)",
        lines=[EvidenceLine(line_no=1, snippet="(evidence loader is pending T17)")],
    )


__all__ = ["router"]
