"""Azure OpenAI Adapter (T14 Phase 8 / FR-22 / NFR-S-02 / AC-05b)。

embedded モード時、Azure OpenAI Chat Completions API を直接呼出す。

設計判断:
    - egress 先は ``https://<resource>.openai.azure.com/...`` 限定。
      WFP allowlist (T16) と整合させる。
    - 構造化検索結果は system message に埋め込み、user message には
      質問文のみを置く。
    - JSON 強制 (``response_format={"type": "json_object"}``)。
    - タイムアウト + 最大 1 回リトライ (NFR-O-06 整合)。
    - 認証は環境変数経由の API キー (config 経由でキー名を指定可能)。

参照:
    - doc/output/01_requirements.md v1.0 FR-22 / NFR-S-02 / NFR-S-21
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.ports.llm_adapter import LlmAdapter

logger = logging.getLogger(__name__)

#: タイムアウト既定 (秒)。
DEFAULT_TIMEOUT_SEC: int = 30

#: リトライ既定 (最大 1 回 = 初回 + リトライ 1)。
DEFAULT_MAX_RETRIES: int = 1

#: Azure OpenAI API のバージョン。
DEFAULT_API_VERSION: str = "2024-08-01-preview"

#: Azure OpenAI ホスト suffix (egress 検証用)。
AZURE_OPENAI_HOST_SUFFIX: str = ".openai.azure.com"

#: Chat Completions の system プロンプト。
_SYSTEM_PROMPT_TEMPLATE: str = (
    "あなたは社内ドキュメント検索基盤の応答アシスタントです。"
    "以下の **構造化検索結果のみ** を根拠に回答してください。"
    "結果に存在しない機能名 / ファイル名 / パスを推測 / 創作してはいけません。"
    "回答は JSON で ``{{\"answer\": <string>}}`` 形式とし、回答以外のフィールドは付けないこと。"
    "\n\n=== 構造化検索結果 ==="
    "\n{results_json}"
)


def _resolve_endpoint_from_env(env_value: str | None) -> str:
    """環境変数優先で endpoint を解決し、許可ドメインを検証する。

    R2-M-1: ``urllib.parse.urlparse`` を用いて RFC 3986 準拠に
    解析し、以下を厳格に検証する (旧実装の手動文字列操作によるバイパスを抑止)。

    - scheme は ``https`` 必須 (大文字 / ``HTTPS://`` も許容)。
    - userinfo (``user@host``) は **禁止** (SSRF 経由の bypass 防御)。
    - host は ``hostname`` 属性 (RFC 準拠) を採用し、``.openai.azure.com``
      で **末尾一致** (prefix ``.`` 必須: ``foo.openai.azure.com`` は OK、
      ``maliciousopenai.azure.com`` は NG)。
    - Punycode (IDN, ``xn--`` prefix) を **禁止** (homograph 攻撃防御)。
    - port は省略 / 443 のみ許可。
    """
    if env_value:
        endpoint = env_value
    else:
        endpoint = os.environ.get("FL_AZURE_OPENAI_ENDPOINT", "")
    endpoint = endpoint.rstrip("/")
    if not endpoint:
        raise RuntimeError(
            "Azure OpenAI endpoint is not set (FL_AZURE_OPENAI_ENDPOINT)"
        )
    try:
        parsed = urlparse(endpoint)
    except ValueError as exc:
        raise RuntimeError("Azure OpenAI endpoint is malformed") from exc
    scheme = (parsed.scheme or "").lower()
    if scheme != "https":
        raise RuntimeError(
            "Azure OpenAI endpoint must use https:// (got non-TLS URL)"
        )
    # userinfo (``user:pass@host``) を禁止 (RFC 3986 §3.2.1 SSRF bypass)
    if parsed.username is not None or parsed.password is not None:
        raise RuntimeError(
            "Azure OpenAI endpoint must not contain userinfo (user@host)"
        )
    host = (parsed.hostname or "").lower()
    if not host:
        raise RuntimeError(
            "Azure OpenAI endpoint must include a hostname"
        )
    # Punycode / IDN を禁止
    for label in host.split("."):
        if label.startswith("xn--"):
            raise RuntimeError(
                "Azure OpenAI endpoint must not use Punycode (xn--*) labels"
            )
    # suffix を厳格に: ``.openai.azure.com`` の前に必ず別 label が必要
    if not host.endswith(AZURE_OPENAI_HOST_SUFFIX) or host == AZURE_OPENAI_HOST_SUFFIX.lstrip("."):
        raise RuntimeError(
            f"Azure OpenAI endpoint must end with {AZURE_OPENAI_HOST_SUFFIX}; "
            f"got host={host!r}"
        )
    # prefix ``.`` 強制 (``...openai.azure.com`` を host = suffix そのものに
    # 偽装した場合の防御)。例: ``evilopenai.azure.com`` は endswith でも
    # ヒットするので、suffix の直前に dot がある (= 別ラベル) ことを要求。
    prefix_part = host[: -len(AZURE_OPENAI_HOST_SUFFIX)]
    if not prefix_part:
        raise RuntimeError(
            f"Azure OpenAI endpoint host must have a subdomain before "
            f"{AZURE_OPENAI_HOST_SUFFIX}; got host={host!r}"
        )
    # port は省略 / 443 のみ
    if parsed.port is not None and parsed.port != 443:
        raise RuntimeError(
            f"Azure OpenAI endpoint port must be omitted or 443; got {parsed.port}"
        )
    return endpoint


def _resolve_api_key(api_key_env: str) -> str:
    """API キーを環境変数から取得する (未設定なら ``RuntimeError``)。"""
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise RuntimeError(
            f"Azure OpenAI API key env '{api_key_env}' is not set"
        )
    return api_key


class AzureOpenAIAdapter(LlmAdapter):
    """Azure OpenAI 直接呼出 (embedded モード)。

    Args:
        endpoint: ``https://<resource>.openai.azure.com``。
            空文字なら ``FL_AZURE_OPENAI_ENDPOINT`` を参照。
        deployment: deployment 名 (例 ``gpt-4o``)。
        api_key_env: API キーが入っている環境変数名。
        api_version: Azure OpenAI API バージョン。
        max_retries: 最大リトライ回数 (デフォルト 1)。
        http_client: ``httpx.Client`` 差替 (テスト用)。

    Raises:
        RuntimeError: endpoint / api_key 解決に失敗した場合。
    """

    def __init__(
        self,
        *,
        endpoint: str | None,
        deployment: str,
        api_key_env: str = "FL_AZURE_OPENAI_API_KEY",
        api_version: str = DEFAULT_API_VERSION,
        max_retries: int = DEFAULT_MAX_RETRIES,
        http_client: httpx.Client | None = None,
    ) -> None:
        """初期化。endpoint / API キーは起動時に検証する。"""
        if not deployment:
            raise RuntimeError("Azure OpenAI deployment must be a non-empty string")
        self._endpoint = _resolve_endpoint_from_env(endpoint)
        self._deployment = deployment
        self._api_key_env = api_key_env
        self._api_version = api_version
        self._max_retries = max(0, int(max_retries))
        self._http_client = http_client
        # API キーは __init__ では取得だけ試行 (起動時 fail-fast)
        _ = _resolve_api_key(api_key_env)

    @property
    def mode(self) -> LlmMode:
        """``LlmMode.EMBEDDED``。"""
        return LlmMode.EMBEDDED

    def _build_url(self) -> str:
        """Chat Completions のフル URL を組み立てる。"""
        return (
            f"{self._endpoint}/openai/deployments/{self._deployment}"
            f"/chat/completions?api-version={self._api_version}"
        )

    def _build_payload(self, request: LlmRequest) -> dict[str, Any]:
        """system + user メッセージ payload を組み立てる。"""
        results_json = json.dumps(
            list(request.structured_results), ensure_ascii=False
        )
        system_msg = _SYSTEM_PROMPT_TEMPLATE.format(results_json=results_json)
        return {
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": request.question},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
        }

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """LLM へ問い合わせる (タイムアウト + 最大 1 回リトライ)。

        Raises:
            TimeoutError: タイムアウト。
            RuntimeError: 認証 / API / レスポンス JSON 不正。
        """
        if timeout_sec <= 0:
            raise RuntimeError("timeout_sec must be > 0")
        api_key = _resolve_api_key(self._api_key_env)
        url = self._build_url()
        payload = self._build_payload(request)
        headers = {
            "api-key": api_key,
            "content-type": "application/json",
        }

        client = self._http_client or httpx.Client(timeout=httpx.Timeout(timeout_sec))
        owns_client = self._http_client is None
        start = time.monotonic()
        last_exc: Exception | None = None
        attempts = self._max_retries + 1
        try:
            for attempt in range(attempts):
                try:
                    resp = client.post(url, json=payload, headers=headers)
                    resp.raise_for_status()
                    body = resp.json()
                    break
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    logger.warning(
                        "azure openai timeout",
                        extra={"attempt": attempt + 1, "url": url},
                    )
                    if attempt + 1 >= attempts:
                        raise TimeoutError(
                            f"Azure OpenAI timed out after {timeout_sec}s"
                        ) from exc
                except httpx.HTTPStatusError as exc:
                    # 5xx のみリトライ。4xx は即時失敗。
                    status = exc.response.status_code
                    last_exc = exc
                    logger.warning(
                        "azure openai http error",
                        extra={"status": status, "attempt": attempt + 1},
                    )
                    if status < 500 or attempt + 1 >= attempts:
                        raise RuntimeError(
                            f"Azure OpenAI HTTP {status}"
                        ) from exc
                except httpx.HTTPError as exc:
                    last_exc = exc
                    logger.warning(
                        "azure openai http error",
                        extra={"attempt": attempt + 1, "error": str(exc)},
                    )
                    if attempt + 1 >= attempts:
                        raise RuntimeError(
                            f"Azure OpenAI request failed: {exc}"
                        ) from exc
            else:
                raise RuntimeError(
                    f"Azure OpenAI failed after {attempts} attempts: {last_exc}"
                )
        finally:
            if owns_client:
                client.close()

        latency_ms = int((time.monotonic() - start) * 1000)
        return _parse_chat_completion(body, deployment=self._deployment, latency_ms=latency_ms)


def _parse_chat_completion(
    body: dict[str, Any], *, deployment: str, latency_ms: int
) -> LlmResponse:
    """Azure OpenAI Chat Completions レスポンスを ``LlmResponse`` に変換する。"""
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("Azure OpenAI response has no choices")
    first = choices[0]
    msg = first.get("message") if isinstance(first, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, str) or not content:
        raise RuntimeError("Azure OpenAI response has empty content")
    # response_format=json_object なので JSON を期待
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Azure OpenAI response is not valid JSON") from exc
    answer = parsed.get("answer") if isinstance(parsed, dict) else None
    if not isinstance(answer, str):
        raise RuntimeError("Azure OpenAI response missing 'answer' string field")
    usage = body.get("usage")
    token_count = 0
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, int):
            token_count = total
    model_name = (
        body.get("model")
        if isinstance(body.get("model"), str)
        else deployment
    )
    return LlmResponse(
        answer=answer,
        model=str(model_name),
        latency_ms=latency_ms,
        token_count=token_count,
    )


__all__ = [
    "AZURE_OPENAI_HOST_SUFFIX",
    "DEFAULT_API_VERSION",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SEC",
    "AzureOpenAIAdapter",
]
