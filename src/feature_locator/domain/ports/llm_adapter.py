"""LLMAdapter / EgressVerifier Port (T14 Phase 8、FR-11 / FR-22 / NFR-S-02)。

設計判断:
    本モジュールは domain 層に属するため、Azure OpenAI SDK / httpx などの
    具象には依存しない。embedded モード時の Azure OpenAI 呼出は
    ``feature_locator.infrastructure.llm.azure_openai_adapter`` で実装される。

提供 Protocol:
    - ``LlmAdapter``: ``generate(LlmRequest, timeout_sec) -> LlmResponse``
    - ``EgressVerifier``: ``verify_endpoint_allowed(url) -> bool``
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse


@runtime_checkable
class LlmAdapter(Protocol):
    """LLM プロバイダ抽象 (Port、ADR-006)。

    実装:
        - ``AzureOpenAIAdapter`` (embedded モード)
        - ``NullLlmAdapter`` (external モード、呼ぶと例外)
        - ``FakeLlmAdapter`` (テスト)

    Notes:
        ``generate`` は同期メソッド。FastAPI 側で ``run_in_threadpool``
        または ``asyncio.to_thread`` で受ける。例外契約は実装側 docstring
        参照。
    """

    @property
    def mode(self) -> LlmMode:
        """採用モード (LlmMode.EXTERNAL / EMBEDDED / NONE)。"""
        ...

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """LLM へ問い合わせて回答を生成する。

        Args:
            request: 検証済の ``LlmRequest`` (Pre-condition pass 後)。
            timeout_sec: 1 回呼び出しのタイムアウト秒。

        Returns:
            ``LlmResponse``。

        Raises:
            TimeoutError: タイムアウト。
            RuntimeError: その他通信 / 認証 / API エラー。
        """
        ...


@runtime_checkable
class EgressVerifier(Protocol):
    """egress 先 URL が許可リスト内かを検証する (NFR-S-02)。

    実装:
        - WFP 設定確認 (T16 ``WfpPreflightCheck`` 連携)
        - Azure OpenAI ドメイン固定検証 (本 T14 では URL prefix 一致)
    """

    def verify_endpoint_allowed(self, url: str) -> bool:
        """指定 URL が allowlist 内なら ``True`` を返す。"""
        ...


__all__ = [
    "EgressVerifier",
    "LlmAdapter",
]
