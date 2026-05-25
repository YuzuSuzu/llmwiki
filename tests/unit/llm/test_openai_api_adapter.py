"""OpenAIApiAdapter ユニットテスト (T24-BY)。

httpx MockTransport で OpenAI 公式 API レスポンスを差し込み、
JSON 応答 → ``=== SUMMARY ===`` マーカー形式再構築までを検証する。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from feature_locator.domain.models.llm import LlmMode, LlmRequest
from feature_locator.infrastructure.llm.openai_api_adapter import (
    OPENAI_API_HOST,
    OPENAI_API_URL,
    OpenAIApiAdapter,
    _reconstruct_marker_format,
)

SID = "S-1-5-21-FAKE-USER"


def _make_request() -> LlmRequest:
    return LlmRequest(
        question="賢者がタイトルの本を教えて",
        requesting_sid=SID,
        visible_feature_ids=frozenset(),
        visible_file_ids=frozenset(),
        structured_results=(
            {
                "file_name": "v01.rar",
                "source_path": "E:/漫画/転生賢者/v01.rar",
                "folder_label": "転生賢者の異世界ライフ",
            },
            {
                "file_name": "x01.rar",
                "source_path": "E:/漫画/失格紋/x01.rar",
                "folder_label": "失格紋の最強賢者",
            },
        ),
    )


def _make_transport(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok_chat_response(parsed_obj: dict[str, Any]) -> dict[str, Any]:
    """OpenAI Chat Completions の正常レスポンス (JSON モード) を生成する。"""
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "gpt-4o-mini",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(parsed_obj, ensure_ascii=False),
                },
                "finish_reason": "stop",
                "index": 0,
            }
        ],
        "usage": {"total_tokens": 100},
    }


def test_reconstruct_marker_format_with_summaries_and_supplement() -> None:
    """T24-BY: JSON 応答を === SUMMARY === マーカー形式に変換する。"""
    parsed = {
        "summaries": {
            "1": "異世界転生した賢者の物語。",
            "2": "失格紋を持つ最強賢者の活躍を描く。",
        },
        "supplement": "賢者系ライトノベルは人気ジャンル。",
    }
    text = _reconstruct_marker_format(parsed)
    assert text.startswith("=== SUMMARY ===")
    assert "1: 異世界転生した賢者の物語。" in text
    assert "2: 失格紋を持つ最強賢者の活躍を描く。" in text
    assert "=== SUPPLEMENT ===" in text
    assert "賢者系ライトノベルは人気ジャンル。" in text


def test_reconstruct_marker_format_supplement_only() -> None:
    """T24-BY: summaries が空でも supplement だけで OK。"""
    parsed = {"summaries": {}, "supplement": "一般知識回答です。"}
    text = _reconstruct_marker_format(parsed)
    assert "=== SUMMARY ===" not in text  # summaries 空 → 出力しない
    assert "=== SUPPLEMENT ===" in text
    assert "一般知識回答です。" in text


def test_adapter_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """API key 環境変数未設定なら起動時に RuntimeError。"""
    monkeypatch.delenv("FL_OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OpenAI API key"):
        OpenAIApiAdapter()


def test_adapter_mode_is_embedded(monkeypatch: pytest.MonkeyPatch) -> None:
    """mode は EMBEDDED 扱い (サーバ側 LLM 呼出)。"""
    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-test")
    adapter = OpenAIApiAdapter()
    assert adapter.mode is LlmMode.EMBEDDED


def test_adapter_calls_openai_api_and_reconstructs_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常系: OpenAI API を呼び、JSON → === SUMMARY === に再構築。"""
    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-test")
    received_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        # URL は OpenAI API
        assert request.url.host == OPENAI_API_HOST
        # Authorization Bearer
        assert request.headers.get("authorization") == "Bearer sk-test"
        payload = json.loads(request.content.decode("utf-8"))
        received_payloads.append(payload)
        # JSON モード強制
        assert payload["response_format"] == {"type": "json_object"}
        body = _ok_chat_response(
            {
                "summaries": {
                    "1": "転生賢者の異世界ライフは、賢者として異世界へ転生する物語。",
                    "2": "失格紋の最強賢者は、欠陥紋を持つ少年が世界最強になる物語。",
                },
                "supplement": "DB ヒットには複数の賢者系ライトノベルが含まれます。",
            }
        )
        return httpx.Response(200, json=body)

    client = _make_transport(handler)
    adapter = OpenAIApiAdapter(http_client=client)
    response = adapter.generate(_make_request(), timeout_sec=10)

    # === SUMMARY === マーカーで再構築される
    assert "=== SUMMARY ===" in response.answer
    assert "1: 転生賢者の異世界ライフ" in response.answer
    assert "2: 失格紋の最強賢者" in response.answer
    assert "=== SUPPLEMENT ===" in response.answer
    assert "DB ヒットには複数の賢者系ライトノベル" in response.answer
    # model / token_count 反映
    assert response.model == "gpt-4o-mini"
    assert response.token_count == 100
    # payload 内容検証
    assert len(received_payloads) == 1
    user_msg = received_payloads[0]["messages"][1]["content"]
    assert "賢者がタイトルの本を教えて" in user_msg
    assert "転生賢者の異世界ライフ" in user_msg
    assert "失格紋の最強賢者" in user_msg


def test_adapter_raises_runtime_error_on_4xx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4xx (認証エラー等) は即時 RuntimeError、リトライしない。"""
    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-invalid")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid_key"}})

    client = _make_transport(handler)
    adapter = OpenAIApiAdapter(http_client=client)
    with pytest.raises(RuntimeError, match="HTTP 401"):
        adapter.generate(_make_request(), timeout_sec=10)


def test_adapter_retries_5xx_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5xx はリトライされ 2 回目に成功すれば応答が返る。"""
    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-test")
    call_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        if call_count["n"] == 1:
            return httpx.Response(503, json={"error": {"message": "down"}})
        return httpx.Response(
            200,
            json=_ok_chat_response(
                {
                    "summaries": {"1": "リトライ後の正常応答。"},
                    "supplement": "OK。",
                }
            ),
        )

    client = _make_transport(handler)
    adapter = OpenAIApiAdapter(http_client=client, max_retries=1)
    response = adapter.generate(_make_request(), timeout_sec=10)
    assert call_count["n"] == 2
    assert "リトライ後の正常応答。" in response.answer


def test_adapter_raises_on_non_json_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """応答 content が JSON でない場合 RuntimeError。"""
    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-test")

    def handler(request: httpx.Request) -> httpx.Response:
        body = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": "gpt-4o-mini",
            "choices": [
                {
                    "message": {"role": "assistant", "content": "not-json"},
                    "finish_reason": "stop",
                    "index": 0,
                }
            ],
        }
        return httpx.Response(200, json=body)

    client = _make_transport(handler)
    adapter = OpenAIApiAdapter(http_client=client)
    with pytest.raises(RuntimeError, match="not valid JSON"):
        adapter.generate(_make_request(), timeout_sec=10)


def test_openai_api_url_is_official_endpoint() -> None:
    """セキュリティ: egress 先は api.openai.com 固定。"""
    assert OPENAI_API_URL == "https://api.openai.com/v1/chat/completions"
    assert OPENAI_API_HOST == "api.openai.com"


def test_validate_url_rejects_punycode_labels() -> None:
    """T24-BY DR #1 反映: Punycode (xn--) ラベルを homograph 攻撃として拒否。"""
    from feature_locator.infrastructure.llm.openai_api_adapter import (
        _validate_url,
    )

    with pytest.raises(RuntimeError, match="Punycode"):
        _validate_url("https://xn--api-openai-com.example.com/v1/chat")


def test_validate_url_rejects_non_openai_host() -> None:
    """セキュリティ: api.openai.com 以外の host を拒否 (SSRF 防御)。"""
    from feature_locator.infrastructure.llm.openai_api_adapter import (
        _validate_url,
    )

    with pytest.raises(RuntimeError, match="api.openai.com"):
        _validate_url("https://evil.example.com/v1/chat")


def test_validate_url_rejects_userinfo() -> None:
    """セキュリティ: userinfo (user:pass@host) を拒否 (SSRF bypass 防御)。"""
    from feature_locator.infrastructure.llm.openai_api_adapter import (
        _validate_url,
    )

    with pytest.raises(RuntimeError, match="userinfo"):
        _validate_url("https://attacker:x@api.openai.com/v1/chat")


def test_validate_url_rejects_http_scheme() -> None:
    """セキュリティ: TLS なし (http://) を拒否。"""
    from feature_locator.infrastructure.llm.openai_api_adapter import (
        _validate_url,
    )

    with pytest.raises(RuntimeError, match="https"):
        _validate_url("http://api.openai.com/v1/chat")


def test_adapter_http_error_log_does_not_leak_response_body(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """T24-BY DR #2 反映: httpx.HTTPError のログに exception class 名のみ出力し、
    レスポンス本文や WWW-Authenticate ヘッダ断片が WARN ログに漏れない。
    """
    import logging as stdlib_logging

    monkeypatch.setenv("FL_OPENAI_API_KEY", "sk-test")
    sensitive_marker = "SENSITIVE_RESPONSE_BODY_HEADER_VALUE"

    def handler(request: httpx.Request) -> httpx.Response:
        # ConnectError をシミュレートして HTTPError 系を発火
        raise httpx.ConnectError(sensitive_marker)

    client = _make_transport(handler)
    adapter = OpenAIApiAdapter(http_client=client, max_retries=0)
    with caplog.at_level(stdlib_logging.WARNING):
        with pytest.raises(RuntimeError):
            adapter.generate(_make_request(), timeout_sec=5)
    # WARN レベルログに sensitive 文字列が含まれないこと
    warn_records = [r for r in caplog.records if r.levelno >= stdlib_logging.WARNING]
    for record in warn_records:
        # extra={"error_type": ...} 形式のみで、msg 本体には文字列無し
        assert sensitive_marker not in record.getMessage()
    # exception class 名 ("ConnectError") はログに含まれる (デバッグ可能性)
    assert any(
        "ConnectError" in str(getattr(r, "error_type", ""))
        for r in warn_records
    ) or any(
        "ConnectError" in r.getMessage() for r in warn_records
    )
