"""external モード用 NullLlmAdapter (T14 Phase 8 / AC-05a)。

external モード (既定、AC-05a) では Feature Locator サーバから LLM へ
egress させない。Codex CLI 側で構造化検索結果を受け取り、Codex の
モデルが回答を生成する。

本 adapter は AskService が誤って ``generate`` を呼んだ場合に
``RuntimeError`` を上げ、サーバから外部 egress が発生しないことを保証する。
"""

from __future__ import annotations

import logging

from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.ports.llm_adapter import LlmAdapter

logger = logging.getLogger(__name__)


class NullLlmAdapter(LlmAdapter):
    """external モード用 LLM スタブ。

    Notes:
        ``generate`` は常に ``RuntimeError`` を投げる。AskService 側で
        ``mode == LlmMode.EXTERNAL`` を判定し、``not_available`` を返す
        前提だが、ガード漏れに備えて本 adapter も例外で防御する。
    """

    @property
    def mode(self) -> LlmMode:
        """``LlmMode.EXTERNAL``。"""
        return LlmMode.EXTERNAL

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """external モードでは LLM を呼ばない (RuntimeError)。"""
        logger.error(
            "NullLlmAdapter.generate invoked; external mode must not call LLM",
            extra={"sid": request.requesting_sid},
        )
        raise RuntimeError(
            "external mode: LLM call is forbidden on server side. "
            "Use Codex CLI via tools/ask.py."
        )


__all__ = ["NullLlmAdapter"]
