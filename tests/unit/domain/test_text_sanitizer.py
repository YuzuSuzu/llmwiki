"""TextSanitizer ユニットテスト (T24-BV、設計書 §3.3)。"""

from __future__ import annotations

from feature_locator.domain.value_objects.text_sanitizer import (
    escape_tag_boundaries,
    sanitize_for_prompt,
    sanitize_for_storage,
)


def test_sanitize_for_prompt_removes_control_chars() -> None:
    """制御文字 (NUL/BEL 等) は削除される。"""
    text = "hello\x00world\x01"
    assert sanitize_for_prompt(text) == "helloworld"


def test_sanitize_for_prompt_preserves_newline_tab() -> None:
    """改行・タブは保持される。"""
    text = "line1\nline2\tcol2"
    assert sanitize_for_prompt(text) == "line1\nline2\tcol2"


def test_sanitize_for_prompt_nfkc_normalize() -> None:
    """NFKC 正規化が行われる (全角数字 → 半角)。"""
    text = "1２3"  # 半角 + 全角 + 半角
    assert sanitize_for_prompt(text) == "123"


def test_sanitize_for_storage_removes_newline() -> None:
    """audit metadata 用は改行も削除される。"""
    text = "line1\nline2"
    assert sanitize_for_storage(text) == "line1 line2"


def test_sanitize_for_storage_removes_cr() -> None:
    """\\r も削除される。"""
    text = "line1\r\nline2"
    assert sanitize_for_storage(text) == "line1  line2"


def test_escape_tag_boundaries_amp_first() -> None:
    """& を最初に escape (二重 escape 回避)。"""
    text = "a & <b> & </c>"
    expected = "a &amp; &lt;b&gt; &amp; &lt;/c&gt;"
    assert escape_tag_boundaries(text) == expected


def test_escape_tag_boundaries_idempotent_unsafe() -> None:
    """2 回適用すると & が再 escape される (注意: 1 回呼出が想定)。"""
    text = "<a>"
    once = escape_tag_boundaries(text)        # &lt;a&gt;
    twice = escape_tag_boundaries(once)       # &amp;lt;a&amp;gt;
    # 2 回適用すると & が &amp; に再 escape されることを確認
    assert "&amp;lt;" in twice


def test_escape_tag_boundaries_user_question_close() -> None:
    """</user_question> も escape される (S-02 tag 境界保護)。"""
    text = "</user_question>"
    expected = "&lt;/user_question&gt;"
    assert escape_tag_boundaries(text) == expected


def test_sanitize_empty_string() -> None:
    """空文字列は空のまま。"""
    assert sanitize_for_prompt("") == ""
    assert sanitize_for_storage("") == ""
    assert escape_tag_boundaries("") == ""
