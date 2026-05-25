"""LLM adapter 具象 (T14 Phase 8)。

提供:
    - ``AzureOpenAIAdapter``: ``LlmMode.EMBEDDED`` (FR-22)。
        Azure OpenAI に egress して JSON 回答を取得する本番用 adapter。
    - ``OpenAIApiAdapter``: T24-BY。OpenAI 公式 API
        (``api.openai.com``) を直接叩く Hybrid Composition 用 adapter。
        codex CLI が prompt 文脈を誤認識する問題の代替経路。
    - ``NullLlmAdapter``: ``LlmMode.EXTERNAL`` (AC-05a)。
        サーバ側で LLM を呼ばない外部モード (Codex CLI 経由) の placeholder。
        ``generate`` 呼出は ``RuntimeError`` で防御 (egress 禁止)。
    - ``DisabledLlmAdapter``: ``LlmMode.NONE`` (R1-M-1)。
        config ``llm.mode=none`` または機能無効化時に DI される。
        ``generate`` は同じく ``RuntimeError`` で防御 (mode dispatch ガード漏れ
        への二重防衛)。

R2-N-1: ``NullLlmAdapter`` と ``DisabledLlmAdapter`` の役割は ``mode``
プロパティで明確に分離している:
    - external = 「外部ツール経由で生成、サーバから egress しない」
    - none = 「LLM 機能を運用上停止」
"""

from feature_locator.infrastructure.llm.azure_openai_adapter import (
    AZURE_OPENAI_HOST_SUFFIX,
    DEFAULT_API_VERSION,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SEC,
    AzureOpenAIAdapter,
)
from feature_locator.infrastructure.llm.disabled_llm_adapter import (
    DisabledLlmAdapter,
)
from feature_locator.infrastructure.llm.null_llm_adapter import NullLlmAdapter
from feature_locator.infrastructure.llm.openai_api_adapter import (
    OPENAI_API_HOST,
    OPENAI_API_URL,
    OpenAIApiAdapter,
)

__all__ = [
    "AZURE_OPENAI_HOST_SUFFIX",
    "DEFAULT_API_VERSION",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SEC",
    "OPENAI_API_HOST",
    "OPENAI_API_URL",
    "AzureOpenAIAdapter",
    "DisabledLlmAdapter",
    "NullLlmAdapter",
    "OpenAIApiAdapter",
]
