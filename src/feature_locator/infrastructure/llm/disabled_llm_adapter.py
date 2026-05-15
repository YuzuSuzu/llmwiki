"""mode=none 用 ``DisabledLlmAdapter`` (T14 Phase 8 / R1-M-1)。

``LlmMode.NONE`` を返し、誤って ``generate`` が呼ばれた場合は
``RuntimeError`` で防御する。``NullLlmAdapter`` (external) と分離し、
``AskService.ask`` の ``mode == LlmMode.NONE`` 分岐が dead code に
ならないようにするための薄い adapter。
"""

from __future__ import annotations

import logging

from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.ports.llm_adapter import LlmAdapter

logger = logging.getLogger(__name__)


class DisabledLlmAdapter(LlmAdapter):
    """``LlmMode.NONE`` スタブ。

    Notes:
        AskService は ``mode == LlmMode.NONE`` を見て早期に
        ``not_available`` を返す。本 adapter の ``generate`` は二重防衛で
        ``RuntimeError`` を投げる。
    """

    @property
    def mode(self) -> LlmMode:
        """``LlmMode.NONE``。"""
        return LlmMode.NONE

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """mode=none では LLM を呼ばない (RuntimeError)。"""
        logger.error(
            "DisabledLlmAdapter.generate invoked; LLM is disabled (mode=none)",
            extra={"sid": request.requesting_sid},
        )
        raise RuntimeError(
            "LLM is disabled (mode=none); generate must not be called."
        )


__all__ = ["DisabledLlmAdapter"]
