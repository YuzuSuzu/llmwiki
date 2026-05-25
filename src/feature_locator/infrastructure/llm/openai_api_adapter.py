"""OpenAI 公式 API Adapter (T24-BY)。

OpenAI 公式 API (api.openai.com) を Hybrid Composition 用途で直接呼出す。
codex CLI が `# 検索結果` セクションを誤認識する問題 (T24-BX 観察) の
代替経路として実装。

設計判断:
    - egress 先は ``https://api.openai.com/v1/chat/completions`` 限定。
    - JSON モード (``response_format={"type": "json_object"}``) で構造化応答を
      強制し、`_compose_hybrid_answer` が期待する `=== SUMMARY ===` 形式に
      adapter 側で再構築する (Hybrid composer 側は無変更)。
    - 認証は環境変数経由 (``FL_OPENAI_API_KEY`` デフォルト、config 変更可)。
    - codex_cli mode はデフォルトのまま。本 Adapter は ``mode=openai_api``
      で **明示的に** 切替えた時のみ起動する (ユーザ手動切替)。
    - kill-switch は本タスクのスコープ外 (T24-BW で実装予定)。

参照:
    - T24-BX: Hybrid Composition (`_compose_hybrid_answer`)
    - T24-AY: 外部送信ポリシー (api.openai.com は本 Adapter 専用 egress)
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

#: OpenAI 公式 API の Chat Completions エンドポイント。
OPENAI_API_URL: str = "https://api.openai.com/v1/chat/completions"

#: 許可ホスト (urlparse による厳格検証 / SSRF 防御)。
OPENAI_API_HOST: str = "api.openai.com"

#: デフォルトタイムアウト (秒)。
DEFAULT_TIMEOUT_SEC: int = 30

#: 最大リトライ回数 (5xx 時のみ)。
DEFAULT_MAX_RETRIES: int = 1

#: system prompt: AI には Hybrid Composition の役割を伝える。
#: 出力は JSON object を期待 (response_format で強制)。
_SYSTEM_PROMPT: str = (
    "あなたは社内資料検索アシスタントです。"
    "下記の DB ヒット (作品/資料のフォルダ名リスト) に基づき、"
    "各作品のあらすじを 1-2 文で要約してください。"
    "出力は JSON object で次のスキーマに従ってください:\n"
    "```json\n"
    "{\n"
    '  "summaries": {\n'
    '    "1": "<[1] のフォルダ名から推測したあらすじ>",\n'
    '    "2": "<[2] のフォルダ名から推測したあらすじ>"\n'
    "  },\n"
    '  "supplement": "<質問への補足を 2-4 文で>"\n'
    "}\n"
    "```\n"
    "ルール:\n"
    "- ファイル名・パスは summaries に書かない (アプリ側で付与する)。\n"
    "- DB に登録されていない書籍名を summaries に書かない。\n"
    "  例: 『ハリー・ポッターと賢者の石』『賢者の贈り物』など、"
    "DB ヒットに含まれていない作品は出力に含めない。\n"
    "- summaries のキーは DB ヒットの [N] 番号 (文字列)。\n"
    "- インターネット検索・URL fetch・外部 API 呼出は行わない。"
)


def _resolve_api_key(api_key_env: str) -> str:
    """API キーを環境変数から取得する (未設定なら ``RuntimeError``)。"""
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        raise RuntimeError(
            f"OpenAI API key env '{api_key_env}' is not set"
        )
    return api_key


def _validate_url(url: str) -> None:
    """SSRF 防御: api.openai.com 以外への egress を拒否する。

    Azure adapter と同じく urlparse による厳格検証を行う。
    T24-BY DR #1 反映: IDN/Punycode (xn--) ラベル禁止を追加 (homograph 攻撃防御)。
    """
    parsed = urlparse(url)
    if (parsed.scheme or "").lower() != "https":
        raise RuntimeError("OpenAI API URL must use https://")
    if parsed.username is not None or parsed.password is not None:
        raise RuntimeError("OpenAI API URL must not contain userinfo")
    host = (parsed.hostname or "").lower()
    if not host:
        raise RuntimeError("OpenAI API URL must include a hostname")
    # T24-BY DR #1: Punycode (IDN, xn-- prefix) を禁止 (homograph 攻撃防御)。
    # 設定改ざんで `xn--api-openai-com-xxx` のような偽装ホストを受け付けない。
    for label in host.split("."):
        if label.startswith("xn--"):
            raise RuntimeError(
                "OpenAI API URL must not use Punycode (xn--*) labels"
            )
    if host != OPENAI_API_HOST:
        raise RuntimeError(
            f"OpenAI API URL must point to {OPENAI_API_HOST}; got host={host!r}"
        )
    if parsed.port is not None and parsed.port != 443:
        raise RuntimeError(
            f"OpenAI API URL port must be omitted or 443; got {parsed.port}"
        )


def _build_user_message(request: LlmRequest) -> str:
    """ユーザメッセージを組み立てる。

    各 hit を JSON 配列で渡し、AI に明示的なコンテキストとして提供する。
    """
    hits_payload: list[dict[str, str]] = []
    for idx, result in enumerate(request.structured_results, start=1):
        folder = str(result.get("folder_label") or "(no folder)")
        file_name = str(result.get("file_name") or "(no name)")
        snippet = str(result.get("snippet", "")).strip()
        entry: dict[str, str] = {
            "id": str(idx),
            "folder": folder,
            "sample_file": file_name,
        }
        if snippet:
            entry["body_excerpt"] = snippet[:300]  # token 節約
        hits_payload.append(entry)

    return (
        f"質問: {request.question.strip()}\n\n"
        f"DB ヒット件数: {len(hits_payload)}\n"
        f"DB ヒット (JSON):\n{json.dumps(hits_payload, ensure_ascii=False, indent=2)}"
    )


def _reconstruct_marker_format(parsed: dict[str, Any]) -> str:
    """JSON 応答を `=== SUMMARY ===` 形式に再構築する。

    既存の ``_compose_hybrid_answer`` / ``_parse_hybrid_ai_response`` は
    マーカー形式を期待するため、JSON モードの応答をこの形式に変換して
    LlmResponse.answer に詰める。これで composer 側に変更不要。
    """
    lines: list[str] = []
    summaries = parsed.get("summaries") if isinstance(parsed, dict) else None
    if isinstance(summaries, dict) and summaries:
        lines.append("=== SUMMARY ===")
        # キーは文字列か int の可能性があるので数値順にソート
        for key in sorted(summaries.keys(), key=lambda k: int(str(k))):
            value = summaries[key]
            if isinstance(value, str):
                lines.append(f"{key}: {value}")
    supplement = parsed.get("supplement") if isinstance(parsed, dict) else None
    if isinstance(supplement, str) and supplement.strip():
        lines.append("=== SUPPLEMENT ===")
        lines.append(supplement.strip())
    return "\n".join(lines)


class OpenAIApiAdapter(LlmAdapter):
    """OpenAI 公式 API 直叩き Adapter (T24-BY)。

    Args:
        api_key_env: API キーが格納された環境変数名 (既定 ``FL_OPENAI_API_KEY``)。
        model: OpenAI モデル名 (既定 ``gpt-4o-mini``)。
        max_retries: 最大リトライ回数 (5xx 時のみ)。
        http_client: ``httpx.Client`` 差替 (テスト用)。

    Raises:
        RuntimeError: API キーが未設定 or model が空。
    """

    def __init__(
        self,
        *,
        api_key_env: str = "FL_OPENAI_API_KEY",
        model: str = "gpt-4o-mini",
        max_retries: int = DEFAULT_MAX_RETRIES,
        http_client: httpx.Client | None = None,
    ) -> None:
        """初期化。API キーは起動時に fail-fast 検証する。"""
        if not model:
            raise RuntimeError("OpenAI model must be a non-empty string")
        # 起動時に API キー存在チェック (実値はキャッシュせず毎回読み直す)
        _ = _resolve_api_key(api_key_env)
        _validate_url(OPENAI_API_URL)
        self._api_key_env = api_key_env
        self._model = model
        self._max_retries = max(0, int(max_retries))
        self._http_client = http_client

    @property
    def mode(self) -> LlmMode:
        """``LlmMode.EMBEDDED`` (サーバ側 LLM 呼出を行う)。

        OpenAI API は Azure と同様 embedded カテゴリに分類する。
        """
        return LlmMode.EMBEDDED

    def _build_payload(self, request: LlmRequest) -> dict[str, Any]:
        """Chat Completions payload を組み立てる。

        - system: 役割と JSON スキーマ
        - user: 質問 + DB ヒット (JSON)
        - response_format: json_object (構造化応答強制)
        - temperature: 0.0 (確定的応答)
        """
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": _build_user_message(request)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
        }

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        """OpenAI API へ問い合わせる (タイムアウト + 5xx リトライ)。

        Raises:
            TimeoutError: タイムアウト。
            RuntimeError: 認証 / API / JSON パース失敗。
        """
        if timeout_sec <= 0:
            raise RuntimeError("timeout_sec must be > 0")
        api_key = _resolve_api_key(self._api_key_env)
        payload = self._build_payload(request)
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        client = self._http_client or httpx.Client(
            timeout=httpx.Timeout(timeout_sec)
        )
        owns_client = self._http_client is None
        start = time.monotonic()
        last_exc: Exception | None = None
        attempts = self._max_retries + 1
        try:
            for attempt in range(attempts):
                try:
                    resp = client.post(
                        OPENAI_API_URL, json=payload, headers=headers
                    )
                    resp.raise_for_status()
                    body = resp.json()
                    break
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    logger.warning(
                        "openai api timeout",
                        extra={"attempt": attempt + 1},
                    )
                    if attempt + 1 >= attempts:
                        raise TimeoutError(
                            f"OpenAI API timed out after {timeout_sec}s"
                        ) from exc
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    last_exc = exc
                    logger.warning(
                        "openai api http error",
                        extra={"status": status, "attempt": attempt + 1},
                    )
                    if status < 500 or attempt + 1 >= attempts:
                        raise RuntimeError(
                            f"OpenAI API HTTP {status}"
                        ) from exc
                except httpx.HTTPError as exc:
                    last_exc = exc
                    # T24-BY DR #2 反映: str(exc) はレスポンス本文や
                    # WWW-Authenticate ヘッダ断片 (key prefix 含む) を含む
                    # 可能性があるため exception クラス名のみログに出力。
                    # 詳細デバッグ時は debug level で別途出力する。
                    logger.warning(
                        "openai api http error",
                        extra={
                            "attempt": attempt + 1,
                            "error_type": type(exc).__name__,
                        },
                    )
                    logger.debug(
                        "openai api http error detail",
                        extra={"error_repr": repr(exc)[:200]},
                    )
                    if attempt + 1 >= attempts:
                        # RuntimeError も exception class 名のみ
                        raise RuntimeError(
                            f"OpenAI API request failed: {type(exc).__name__}"
                        ) from exc
            else:
                raise RuntimeError(
                    f"OpenAI API failed after {attempts} attempts: {last_exc}"
                )
        finally:
            if owns_client:
                client.close()

        latency_ms = int((time.monotonic() - start) * 1000)
        return _parse_chat_completion(
            body, model=self._model, latency_ms=latency_ms
        )


def _parse_chat_completion(
    body: dict[str, Any], *, model: str, latency_ms: int
) -> LlmResponse:
    """OpenAI Chat Completions レスポンスを ``LlmResponse`` に変換する。

    JSON モードの応答を `=== SUMMARY ===` 形式に再構築して
    ``LlmResponse.answer`` に詰める (composer 側無変更で動作する)。
    """
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("OpenAI API response has no choices")
    first = choices[0]
    msg = first.get("message") if isinstance(first, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, str) or not content:
        raise RuntimeError("OpenAI API response has empty content")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("OpenAI API response is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("OpenAI API JSON response is not an object")
    marker_text = _reconstruct_marker_format(parsed)
    if not marker_text:
        # フォールバック: JSON だが summaries も supplement も無い → raw content
        marker_text = content.strip()
    usage = body.get("usage")
    token_count = 0
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, int):
            token_count = total
    model_name = body.get("model") if isinstance(body.get("model"), str) else model
    return LlmResponse(
        answer=marker_text,
        model=str(model_name),
        latency_ms=latency_ms,
        token_count=token_count,
    )


__all__ = [
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SEC",
    "OPENAI_API_HOST",
    "OPENAI_API_URL",
    "OpenAIApiAdapter",
]
