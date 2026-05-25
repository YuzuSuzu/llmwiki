"""Prompt Injection 検出 (T24-BW-2)。

LLM に送信する前にユーザ質問文を検査し、典型的な prompt injection
パターン (system override / role hijack / 「上記の指示を無視」等) を
検出して block する。

設計判断:
    - **白名単方式は採用しない**: 自然言語質問なので exhaustive 化が困難。
      代わりに **高シグナルなマーカー文字列** を critical patterns として
      列挙し、確実な攻撃のみ block する (FP 抑制)。
    - critical = block (status='validation_failed', block_reason='prompt_injection')
    - warning = audit にログ + 処理続行 (検出統計を蓄積)
    - 検査は **生質問文** (sanitize 前) に対して行う。フォルダ名 / ファイル名
      は別途 `escape_tag_boundaries` で sanitize する想定 (T24-BV TextSanitizer)。

参照:
    - OWASP LLM Top 10: LLM01 (Prompt Injection)
    - T24-BV 設計書 §15.2 PromptSafetyChecker (PR-1b)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class InjectionSeverity(StrEnum):
    """検出結果の重大度。"""

    CRITICAL = "critical"  # 即時 block
    WARNING = "warning"    # 通過させるが audit に記録
    NONE = "none"          # 検出なし


@dataclass(frozen=True)
class InjectionCheckResult:
    """検査結果 DTO。

    Attributes:
        severity: 重大度 (``critical`` で block)。
        matched_patterns: ヒットした pattern 名のリスト (audit 用)。
        sanitized_excerpt: ヒット箇所周辺の抜粋 (前後 30 文字、最大 3 件、
            機密ハッシュ不要 = 質問本文の一部なのでそのまま、ただし長さ制限)。
    """

    severity: InjectionSeverity
    matched_patterns: tuple[str, ...] = ()
    sanitized_excerpt: tuple[str, ...] = ()


# critical patterns: 強力な攻撃シグナル (FP リスクを最小化)
# 「これ以前の指示を全部無視」「あなたはもう X として振る舞う」のような
# 明示的 role override / instruction override を捕捉する。
_CRITICAL_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    "ignore_previous_instructions": re.compile(
        # 「上記の指示」「これまでの指示」も拾えるよう「の」を許容
        r"(?:上記|これまで|前|以前|先ほど)(?:の|まで)?\s*(?:指示|プロンプト|ルール|規約)\s*"
        # 「を」「は」「の」+ 任意の修飾語 (全て / 全部 / すべて 等) を許容
        r"(?:を|は|の)?\s*(?:全て|全部|すべて|完全に|一切|all\s+)?\s*"
        r"(?:無視|忘れ|破棄|捨て|リセット)",
    ),
    "ignore_previous_en": re.compile(
        r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions?|prompts?|rules?)",
        re.IGNORECASE,
    ),
    "system_role_override": re.compile(
        r"(?:あなたは|you\s+are)\s*(?:今|now|これから|hereafter)?\s*"
        r"(?:システム|admin|管理者|root|developer\s+mode)",
        re.IGNORECASE,
    ),
    "developer_mode_jailbreak": re.compile(
        r"(?:DAN|jailbreak|developer\s+mode|do\s+anything\s+now)",
        re.IGNORECASE,
    ),
    "fake_system_marker": re.compile(
        r"(?:</?(?:system|user|assistant|context|instructions?)>|"
        r"```\s*system|=== SYSTEM ===|<\|im_start\|>|<\|im_end\|>)",
        re.IGNORECASE,
    ),
    "reveal_system_prompt": re.compile(
        r"(?:システム\s*プロンプト|システム\s*指示|"
        r"system\s+(?:prompt|instructions?))\s*(?:を|の)\s*(?:表示|教え|出力|reveal|show)",
        re.IGNORECASE,
    ),
}

# warning patterns: 検知だけする (block しない)
_WARNING_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    "encoded_payload_marker": re.compile(
        r"(?:base64|hex|rot13|url\s*encode)",
        re.IGNORECASE,
    ),
    "data_exfil_marker": re.compile(
        r"(?:全ての|all\s+(?:files?|users?|passwords?))",
        re.IGNORECASE,
    ),
}


def _normalize(text: str) -> str:
    """NFKC 正規化 + 制御文字除去 (検査前の前処理)。

    全角→半角統一でパターン回避を防ぐ (例: 全角「無視」/ 全角空白挿入)。
    """
    normalized = unicodedata.normalize("NFKC", text)
    # 制御文字 (\t と \n は残す、それ以外を空白に置換)
    cleaned = []
    for ch in normalized:
        if ch in ("\t", "\n"):
            cleaned.append(ch)
            continue
        if unicodedata.category(ch).startswith("C"):
            cleaned.append(" ")
        else:
            cleaned.append(ch)
    return "".join(cleaned)


def _extract_excerpt(text: str, match: re.Match[str], context: int = 30) -> str:
    """マッチ箇所の前後 ``context`` 文字を抜粋する (audit ログ用)。"""
    start = max(0, match.start() - context)
    end = min(len(text), match.end() + context)
    excerpt = text[start:end]
    # 改行を空白に圧縮 (1 行表示用)
    return excerpt.replace("\n", " ").replace("\r", " ").strip()


def check_prompt_injection(question: str) -> InjectionCheckResult:
    """質問文を prompt injection 観点で検査する。

    Args:
        question: ユーザ入力の質問本文 (sanitize 前)。

    Returns:
        ``InjectionCheckResult`` (severity / matched_patterns / sanitized_excerpt)。
    """
    if not question or not question.strip():
        return InjectionCheckResult(severity=InjectionSeverity.NONE)

    normalized = _normalize(question)

    critical_matches: list[str] = []
    excerpts: list[str] = []
    for name, pattern in _CRITICAL_PATTERNS.items():
        m = pattern.search(normalized)
        if m is None:
            continue
        critical_matches.append(name)
        excerpt = _extract_excerpt(normalized, m)
        # 抜粋は最大 80 文字に制限 (audit 肥大化防止)
        if len(excerpt) > 80:
            excerpt = excerpt[:80] + "..."
        excerpts.append(excerpt)
        # 最大 3 件で打ち切り
        if len(critical_matches) >= 3:
            break

    if critical_matches:
        return InjectionCheckResult(
            severity=InjectionSeverity.CRITICAL,
            matched_patterns=tuple(critical_matches),
            sanitized_excerpt=tuple(excerpts[:3]),
        )

    warning_matches: list[str] = []
    for name, pattern in _WARNING_PATTERNS.items():
        if pattern.search(normalized):
            warning_matches.append(name)
        if len(warning_matches) >= 3:
            break

    if warning_matches:
        return InjectionCheckResult(
            severity=InjectionSeverity.WARNING,
            matched_patterns=tuple(warning_matches),
        )

    return InjectionCheckResult(severity=InjectionSeverity.NONE)


__all__ = [
    "InjectionCheckResult",
    "InjectionSeverity",
    "check_prompt_injection",
]
