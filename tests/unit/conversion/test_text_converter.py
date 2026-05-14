"""``infrastructure.conversion.text_converter`` ユニットテスト (T08)。"""

from __future__ import annotations

from pathlib import Path

from feature_locator.domain.ports.converter import ConversionErrorKind
from feature_locator.infrastructure.conversion.text_converter import TextConverter


def test_supports_md_txt_csv_only() -> None:
    c = TextConverter()
    assert c.supports(".md") is True
    assert c.supports(".txt") is True
    assert c.supports(".csv") is True
    assert c.supports(".MD") is True  # 大文字も許容
    assert c.supports(".xlsx") is False


def test_convert_utf8_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "src.md"
    src.write_text("# Hello\n日本語テスト\n", encoding="utf-8")
    out = tmp_path / "out.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is True
    assert out.read_text(encoding="utf-8") == "# Hello\n日本語テスト\n"
    assert result.output_bytes > 0


def test_convert_sjis_input(tmp_path: Path) -> None:
    src = tmp_path / "sjis.txt"
    src.write_bytes("機能仕様書\n".encode("cp932"))
    out = tmp_path / "sjis.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is True
    assert out.read_text(encoding="utf-8") == "機能仕様書\n"


def test_convert_utf16_with_bom(tmp_path: Path) -> None:
    src = tmp_path / "u16.txt"
    # UTF-16 LE BOM + UTF-16 LE 本体 (codecs の "utf-16" は LE BOM 付き)
    src.write_bytes("header\n".encode("utf-16"))
    out = tmp_path / "u16.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is True
    # decode 後に "header" を含むこと
    assert "header" in out.read_text(encoding="utf-8")


def test_convert_bom_utf8(tmp_path: Path) -> None:
    src = tmp_path / "bom.md"
    src.write_bytes(b"\xef\xbb\xbf# title\n")
    out = tmp_path / "bom.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is True
    assert out.read_text(encoding="utf-8") == "# title\n"


def test_convert_empty_file(tmp_path: Path) -> None:
    src = tmp_path / "empty.txt"
    src.write_bytes(b"")
    out = tmp_path / "empty.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is True
    assert out.read_text(encoding="utf-8") == ""


def test_convert_binary_garbage_falls_back_to_replace(tmp_path: Path) -> None:
    src = tmp_path / "garbage.txt"
    # cp932 でも decode できない不正バイト列を混ぜる
    src.write_bytes(b"\xff\xfe\xfdABCgarbage\x80\x81")
    out = tmp_path / "garbage.md"
    result = TextConverter().convert(src, output_path=out)
    # NFR-R-01: 失敗にせず lossy decode で書き出すこと
    assert result.success is True


def test_convert_missing_source(tmp_path: Path) -> None:
    src = tmp_path / "nope.txt"
    out = tmp_path / "nope.md"
    result = TextConverter().convert(src, output_path=out)
    assert result.success is False
    assert result.error_kind is ConversionErrorKind.IO_ERROR


def test_crlf_normalized_to_lf(tmp_path: Path) -> None:
    src = tmp_path / "crlf.txt"
    src.write_bytes(b"line1\r\nline2\r\n")
    out = tmp_path / "crlf.md"
    TextConverter().convert(src, output_path=out)
    assert out.read_bytes() == b"line1\nline2\n"
