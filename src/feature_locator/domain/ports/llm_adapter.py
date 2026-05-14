"""LLMAdapter Port。

実装: AzureOpenAIAdapter (embedded モード時のみ)
external モード (既定): LLM 呼出なし (Codex CLI が tools/*.py 経由で呼ぶ)
NFR-S-02 + NFR-S-11: Azure OpenAI 以外への egress 禁止 (WFP で強制)。
"""

from __future__ import annotations

from typing import Protocol, Sequence


class LLMRequest(Protocol):
    """LLM リクエスト (構造化検索結果のみ送信、AC-05b.2)。"""

    feature_ids: Sequence[int]
    snippets: Sequence[str]
    question: str


class LLMAdapter(Protocol):
    """LLM プロバイダ抽象。"""

    def generate_answer(self, request: LLMRequest) -> str:
        """回答生成。

        violation 時 (AC-05b.3): 全体破棄 + 汎用エラー + リトライ禁止。
        """
        ...
