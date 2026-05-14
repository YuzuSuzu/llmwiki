"""``scanner.path_sanitizer`` ユニットテスト (T08 Phase 2)。"""

from __future__ import annotations

import hashlib
import unicodedata
from pathlib import Path

import pytest

from feature_locator.scanner.path_sanitizer import (
    MAX_FILENAME_LENGTH,
    PATH_HASH_LENGTH,
    compute_output_path,
    sanitize_to_md_filename,
)


def test_unc_path_uses_unc_prefix() -> None:
    src = r"\\10.100.100.100\work\foo\bar.xlsx"
    result = sanitize_to_md_filename(src)
    assert result.startswith("unc_10.100.100.100_work_foo_bar")
    assert result.endswith(".md")
    # 元拡張子は含めない
    assert ".xlsx" not in result.replace(".md", "")


def test_local_path_keeps_drive_letter_lowercased() -> None:
    src = r"C:\work\local\foo.xlsx"
    result = sanitize_to_md_filename(src)
    assert result.startswith("local_c_work_local_foo")
    assert result.endswith(".md")


def test_japanese_filename_preserved_with_nfc() -> None:
    src = r"C:\work\案件\機能\明細登録.xlsx"
    result = sanitize_to_md_filename(src)
    # NFC 正規化されているか
    assert result == unicodedata.normalize("NFC", result)
    assert "案件" in result
    assert "機能" in result
    assert "明細登録" in result
    assert result.endswith(".md")


def test_extension_stripped_no_double_md_suffix() -> None:
    src = r"C:\work\foo.docx"
    result = sanitize_to_md_filename(src)
    assert result.endswith(".md")
    # .docx.md にならない
    assert ".docx" not in result


def test_too_long_path_uses_hash_suffix() -> None:
    long_segment = "a" * 300
    src = f"C:\\work\\{long_segment}\\bar.xlsx"
    result = sanitize_to_md_filename(src)
    # 拡張子前の本体は MAX_FILENAME_LENGTH 以下
    base = result[: -len(".md")]
    assert len(base) <= MAX_FILENAME_LENGTH
    # 末尾に sha256[:16] が含まれる
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()
    assert digest[:PATH_HASH_LENGTH] in result


def test_segment_starting_with_digit_is_ok() -> None:
    src = r"C:\work\123_dir\456_file.txt"
    result = sanitize_to_md_filename(src)
    assert "123_dir" in result
    assert "456_file" in result


def test_forbidden_chars_replaced() -> None:
    src = r'C:\work\name<bad>:"|?*.txt'
    result = sanitize_to_md_filename(src)
    for forbidden in '<>:"|?*':
        assert forbidden not in result


def test_empty_input_raises() -> None:
    with pytest.raises(ValueError):
        sanitize_to_md_filename("")


def test_compute_output_path_joins_with_raw_root(tmp_path: Path) -> None:
    src = r"C:\work\foo.xlsx"
    out = compute_output_path(src, tmp_path)
    assert out.parent == tmp_path
    assert out.suffix == ".md"


def test_posix_style_unc_path() -> None:
    src = "//server/share/dir/file.docx"
    result = sanitize_to_md_filename(src)
    assert result.startswith("unc_")
    assert "server" in result
    assert "share" in result
    assert result.endswith(".md")


def test_consecutive_separators_collapsed() -> None:
    src = r"C:\\work\\\\foo\\bar.txt"
    result = sanitize_to_md_filename(src)
    # 連続 _ が圧縮されている
    assert "__" not in result


def test_digit_prefix_not_treated_as_drive() -> None:
    """Major-4: ``1:foo`` のような数字接頭辞は drive と認識しないこと。"""
    src = "1:foo/bar.txt"
    result = sanitize_to_md_filename(src)
    # drive 扱いなら ``local_1_foo_bar`` になるが、数字は drive ではないので
    # ``local_`` プレフィクスは付かず、``:`` のみ ``_`` に置換される。
    assert not result.startswith("local_1_")
    # ``:`` は禁止文字なので ``_`` に置換され、``1`` 単独セグメントが残る。
    assert "1" in result
    assert result.endswith(".md")


def test_drive_letter_lowercase_only_for_alpha() -> None:
    """英字 drive のみ ``local_`` プレフィクスが付く。"""
    src = r"D:\dir\f.txt"
    result = sanitize_to_md_filename(src)
    assert result.startswith("local_d_")
