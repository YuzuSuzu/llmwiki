"""AzureOpenAIAdapter ユニットテスト (T14 Phase 8)。

httpx を mock-injection し、egress URL 検証 / タイムアウト / リトライを確認する。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from feature_locator.domain.models.llm import LlmMode, LlmRequest
from feature_locator.infrastructure.llm.azure_openai_adapter import (
    AZURE_OPENAI_HOST_SUFFIX,
    AzureOpenAIAdapter,
)

SID = "S-1-5-21-FAKE-USER"


def _make_request() -> LlmRequest:
    return LlmRequest(
        question="在庫管理機能の仕様",
        requesting_sid=SID,
        visible_feature_ids=frozenset({1}),
        visible_file_ids=frozenset({10}),
        structured_results=(
            {"feature_id": 1, "canonical_name": "在庫管理", "file_count": 2},
        ),
    )


def _make_transport(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    """httpx MockTransport を組み込んだ Client を返す。"""
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok_chat_response(content_obj: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = content_obj or {"answer": "在庫管理機能の仕様は spec.md にあります。"}
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "gpt-4o",
        "choices": [
            {
                "message": {"role": "assistant", "content": json.dumps(payload)},
                "finish_reason": "stop",
                "index": 0,
            }
        ],
        "usage": {"total_tokens": 42},
    }


def test_adapter_rejects_non_azure_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Azure 以外の endpoint は RuntimeError。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")
    with pytest.raises(RuntimeError):
        AzureOpenAIAdapter(
            endpoint="https://malicious.example.com",
            deployment="gpt-4o",
        )


def test_adapter_rejects_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """API キー未設定は起動時 RuntimeError。"""
    monkeypatch.delenv("FL_AZURE_OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        AzureOpenAIAdapter(
            endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
            deployment="gpt-4o",
        )


def test_adapter_generate_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常系: 200 OK で answer / latency_ms / token_count を返す。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")

    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(200, json=_ok_chat_response())

    client = _make_transport(handler)
    adapter = AzureOpenAIAdapter(
        endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
        deployment="gpt-4o",
        http_client=client,
    )
    assert adapter.mode == LlmMode.EMBEDDED
    resp = adapter.generate(_make_request(), timeout_sec=5)
    assert "在庫管理機能" in resp.answer
    assert resp.token_count == 42
    assert resp.latency_ms >= 0
    # egress URL チェック
    assert calls
    assert calls[0].url.host.endswith(AZURE_OPENAI_HOST_SUFFIX)
    assert "/openai/deployments/gpt-4o/chat/completions" in str(calls[0].url)


def test_adapter_generate_retries_on_500(monkeypatch: pytest.MonkeyPatch) -> None:
    """5xx は 1 回までリトライして成功すれば ok。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")
    attempts: dict[str, int] = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(503, json={"error": "server"})
        return httpx.Response(200, json=_ok_chat_response())

    client = _make_transport(handler)
    adapter = AzureOpenAIAdapter(
        endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
        deployment="gpt-4o",
        http_client=client,
    )
    resp = adapter.generate(_make_request(), timeout_sec=5)
    assert resp.answer
    assert attempts["n"] == 2


def test_adapter_generate_no_retry_on_400(monkeypatch: pytest.MonkeyPatch) -> None:
    """4xx は即時 RuntimeError (リトライしない)。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")
    attempts: dict[str, int] = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(400, json={"error": "bad"})

    client = _make_transport(handler)
    adapter = AzureOpenAIAdapter(
        endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
        deployment="gpt-4o",
        http_client=client,
    )
    with pytest.raises(RuntimeError):
        adapter.generate(_make_request(), timeout_sec=5)
    assert attempts["n"] == 1


def test_adapter_generate_timeout_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """httpx TimeoutException を TimeoutError として上に投げる。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")

    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated", request=req)

    client = _make_transport(handler)
    adapter = AzureOpenAIAdapter(
        endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
        deployment="gpt-4o",
        http_client=client,
        max_retries=0,
    )
    with pytest.raises(TimeoutError):
        adapter.generate(_make_request(), timeout_sec=5)


def test_adapter_generate_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON でない content は RuntimeError。"""
    monkeypatch.setenv("FL_AZURE_OPENAI_API_KEY", "test-key")

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "not a json"}}],
                "model": "gpt-4o",
            },
        )

    client = _make_transport(handler)
    adapter = AzureOpenAIAdapter(
        endpoint=f"https://tenant{AZURE_OPENAI_HOST_SUFFIX}",
        deployment="gpt-4o",
        http_client=client,
    )
    with pytest.raises(RuntimeError):
        adapter.generate(_make_request(), timeout_sec=5)
