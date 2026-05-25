"""TextSanitizer (T24-BV、設計書 §3.3)。

純粋関数で構成。
- sanitize_for_prompt: NFKC 正規化 + 制御文字除去 (改行・タブ保持)
- sanitize_for_storage: audit metadata 用、改行も削除し 1 行化
- escape_tag_boundaries: <user_question> tag 境界保護 (PromptBuilder で使用)
"""

from __future__ import annotations

import re
import unicodedata

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_for_prompt(text: str) -> str:
    """NFKC 正規化 + 制御文字除去 (改行・タブ保持)。"""
    normalized = unicodedata.normalize("NFKC", text)
    return _CONTROL_CHARS.sub("", normalized)


def sanitize_for_storage(text: str) -> str:
    """audit metadata 用。改行も削除し 1 行化。"""
    cleaned = sanitize_for_prompt(text)
    return cleaned.replace("\n", " ").replace("\r", " ")


def escape_tag_boundaries(text: str) -> str:
    """prompt 内 <user_question> tag 境界保護 (& を最初に置換)。"""
    return (
        text
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


__all__ = [
    "escape_tag_boundaries",
    "sanitize_for_prompt",
    "sanitize_for_storage",
]
