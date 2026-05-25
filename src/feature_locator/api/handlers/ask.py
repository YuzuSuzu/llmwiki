"""/ask API ハンドラ (T14 Phase 8 / FR-11 / AC-05a / AC-05b)。

エンドポイント:
    - POST /api/v1/ask: 自然言語質問 (JSON) → LLM 回答 (embedded モード)。
      R1-C-2: HTMX Form POST /ask (web ルーター) との URL 衝突解消のため
      API JSON エンドポイントを ``/api/v1/ask`` に分離した。

レスポンスコード:
    - 200: AskResponse (status=ok)。
    - 422: ValidationFailed (Pre-condition 違反、汎用文言で詳細は隠蔽)。
    - 500: 内部エラー / Post-condition 違反 (AC-05b.3 全体破棄、汎用文言)。
    - 503: not_available (external モード / LLM 無効)。

レート制限:
    NFR-O-06: 10 req/min/user。既存 RateLimiter (burst×3 軸) で十分制限
    されるため本ハンドラでは追加ロジックを置かない (将来 T17 で厳密化)。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request

from feature_locator.api.deps import (
    AppContainer,
    get_container,
    get_verified_session,
)
from feature_locator.api.schemas.ask import (
    AskRequest,
    AskResponse,
    AskSource,
    AskStatus,
)
from feature_locator.api.schemas.errors import (
    AccessDenied,
    ApiError,
    ValidationFailed,
)

logger = logging.getLogger(__name__)

#: API JSON ask エンドポイントの URL prefix (R1-C-2 / NFR-S-04)。
#:
#: HTMX Form POST /ask (Web UI、``handlers/web.py``) との URL 衝突を
#: 解消するため、JSON エンドポイントは ``/api/v1`` 名前空間に分離する。
API_ASK_PATH: str = "/api/v1/ask"

router = APIRouter(tags=["ask"])


class ServiceUnavailableError(ApiError):
    """LLM が利用不可 (external モード / 無効) 時の 503。"""

    status_code = 503
    code = "service_unavailable"


class LlmInternalError(ApiError):
    """LLM Post-condition 違反 / 通信失敗時の汎用 500 (詳細隠蔽)。"""

    status_code = 500
    code = "internal_error"


def _sources_to_schema(sources: tuple[dict[str, Any], ...]) -> list[AskSource]:
    """LlmRequest.structured_results → AskSource 配列に変換する。"""
    out: list[AskSource] = []
    for s in sources:
        fid = s.get("feature_id")
        name = s.get("canonical_name")
        if not isinstance(fid, int) or not isinstance(name, str):
            continue
        out.append(
            AskSource(
                feature_id=int(fid),
                canonical_name=str(name),
                file_count=int(s.get("file_count", 0) or 0),
                project_labels=list(s.get("project_labels") or []),
            )
        )
    return out


@router.post(API_ASK_PATH, response_model=AskResponse)
async def ask_endpoint(
    request: Request,
    payload: AskRequest,
    verified: Any = Depends(get_verified_session),
    container: AppContainer = Depends(get_container),
) -> AskResponse:
    """自然言語質問。"""
    if verified.user.sid is None:
        raise AccessDenied("user sid is not mapped")
    ask_services = getattr(container, "ask_services", None)
    if ask_services is None:
        raise ServiceUnavailableError("LLM is not configured")

    report = await ask_services.ask_service.ask(
        payload.question,
        requesting_sid=str(verified.user.sid),
        user_id=int(verified.user.user_id),
    )

    if report.status == "ok" and report.response is not None:
        return AskResponse(
            status=AskStatus.OK,
            answer=report.response.answer,
            sources=_sources_to_schema(report.sources),
            model=report.response.model,
            latency_ms=int(report.response.latency_ms),
        )
    # T24-BR: DB hit 0 件で codex 呼出をスキップした場合
    if report.status == "no_results":
        return AskResponse(
            status=AskStatus.NO_RESULTS,
            answer=report.reason or "登録済みフォルダ内に該当情報が見つかりませんでした。",
            sources=[],
            model=None,
            latency_ms=0,
        )
    if report.status == "validation_failed":
        # AC-05b.3: 汎用エラー (詳細は audit_log 側に残す)
        raise ValidationFailed("LLM response did not meet safety constraints")
    if report.status == "not_available":
        raise ServiceUnavailableError("LLM is not available in this deployment")
    # error
    raise LlmInternalError("LLM request failed")


__all__ = ["API_ASK_PATH", "router"]
