"""LLM ドメインモデル (T14 Phase 8 / FR-11 / FR-22)。

提供:
    - ``LlmMode``: external / embedded / none
    - ``LlmRequest``: 質問 + 可視性情報 + 構造化検索結果
    - ``LlmResponse``: 回答 + メタ
    - ``LlmGuardrailResult``: Pre/Post 検証結果 (AC-05b)
    - ``AskReport``: AskService の戻り値

設計判断:
    本モデルは ``domain`` 層に属するため infrastructure / db に依存しない。
    LLM への送信は **構造化検索結果のみ** (AC-05b.2 / NFR-S-20)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal


class LlmMode(StrEnum):
    """LLM 連携モード (FR-11)。

    Attributes:
        EXTERNAL: 既定。Feature Locator サーバから LLM へ egress なし
            (ユーザが Codex CLI を別途使う、AC-05a)。
        EMBEDDED: Azure OpenAI 直接呼出 (AC-05b、WFP allowlist 必須)。
        CODEX_CLI: T24-AD で追加。サーバが ``codex exec`` を subprocess
            で起動して質問を中継する。**重要**: codex CLI は OpenAI に
            外部送信するため、社内文書 / 機密データを context に含めるのは
            禁止。PoC / 開発機での動作確認用途のみ。
        NONE: LLM 機能無効 (テスト / メンテナンス)。
    """

    EXTERNAL = "external"
    EMBEDDED = "embedded"
    CODEX_CLI = "codex_cli"
    NONE = "none"


@dataclass(frozen=True)
class LlmRequest:
    """LLM リクエスト DTO (送信前確定値)。

    Attributes:
        question: ユーザの自然言語質問。
        requesting_sid: 依頼ユーザ SID (audit / ACL 連携)。
        visible_feature_ids: 可視 feature_id (Pre/Post 検証用)。
        visible_file_ids: 可視 file_id (Pre/Post 検証用)。
        structured_results: SearchService の整形済結果 (LLM に送る本文)。
    """

    question: str
    requesting_sid: str
    visible_feature_ids: frozenset[int]
    visible_file_ids: frozenset[int]
    structured_results: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class LlmResponse:
    """LLM レスポンス DTO。

    Attributes:
        answer: 生成された回答テキスト。
        model: 実モデル名 (例 ``gpt-4o``)。
        latency_ms: end-to-end ms (測定値)。
        token_count: 使用トークン数 (取得できない実装は 0)。
    """

    answer: str
    model: str
    latency_ms: int
    token_count: int = 0


@dataclass(frozen=True)
class LlmGuardrailResult:
    """Pre/Post 検証結果 (AC-05b)。

    Attributes:
        ok: ``True`` で違反なし。
        violated_keys: 違反となった抽出キー (feature_id / file_id / path)。
        reason: 失敗理由 (audit log + デバッグ用、ユーザ向けには出さない)。
    """

    ok: bool
    # N-2: default_factory=tuple より default=() の方が可読性が高く ruff の
    # B006 系警告も避けられる (タプルはイミュータブルなので default で安全)。
    violated_keys: tuple[str, ...] = ()
    reason: str = ""


#: ``AskReport.status`` の取り得る値。
AskStatusLiteral = Literal["ok", "validation_failed", "error", "not_available"]


@dataclass(frozen=True)
class AskReport:
    """``AskService.ask`` の戻り値。

    Attributes:
        status: ``ok`` / ``validation_failed`` / ``error`` / ``not_available``。
        response: ``status='ok'`` 時のみ非 None。
        guardrail: ``status='validation_failed'`` 時のみ詳細 (audit 用)。
        sources: 回答の根拠とした構造化検索結果 (UI 表示用)。
        reason: ``error`` / ``not_available`` 時の理由 (汎用文字列)。
    """

    status: AskStatusLiteral
    response: LlmResponse | None = None
    guardrail: LlmGuardrailResult | None = None
    sources: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    reason: str = ""


__all__ = [
    "AskReport",
    "AskStatusLiteral",
    "LlmGuardrailResult",
    "LlmMode",
    "LlmRequest",
    "LlmResponse",
]
