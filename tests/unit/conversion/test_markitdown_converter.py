"""``infrastructure.conversion.markitdown_converter`` ユニットテスト (T08)。

markitdown が import 不能な環境では smoke を skip する。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from feature_locator.domain.ports.converter import ConversionErrorKind
from feature_locator.infrastructure.conversion.markitdown_converter import (
    MarkitdownConverter,
)

_MARKITDOWN_AVAILABLE = importlib.util.find_spec("markitdown") is not None


def test_supports_office_and_pdf() -> None:
    c = MarkitdownConverter()
    assert c.supports(".xlsx") is True
    assert c.supports(".docx") is True
    assert c.supports(".pptx") is True
    assert c.supports(".pdf") is True
    assert c.supports(".XLSX") is True
    assert c.supports(".md") is False
    assert c.supports(".unknown") is False


def test_returns_error_when_markitdown_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``markitdown`` が import 不能なケースで ``EXTRACTION_FAILED`` を返す。"""
    src = tmp_path / "dummy.xlsx"
    src.write_bytes(b"not a real xlsx")
    out = tmp_path / "dummy.md"

    converter = MarkitdownConverter()
    # 環境を擬似的に「未インストール」に
    converter._cls = None  # type: ignore[attr-defined]
    converter._instance = None  # type: ignore[attr-defined]
    result = converter.convert(src, output_path=out)
    assert result.success is False
    assert result.error_kind is ConversionErrorKind.EXTRACTION_FAILED


@pytest.mark.skipif(not _MARKITDOWN_AVAILABLE, reason="markitdown not installed")
def test_convert_real_xlsx(tmp_path: Path) -> None:
    """openpyxl で実 xlsx を生成し markitdown で変換する smoke。"""
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "header"
    ws["A2"] = "row1"
    src = tmp_path / "smoke.xlsx"
    wb.save(src)

    out = tmp_path / "smoke.md"
    result = MarkitdownConverter().convert(src, output_path=out)
    assert result.success is True, result.error_message
    text = out.read_text(encoding="utf-8")
    assert "header" in text
    assert "row1" in text


def test_convert_missing_file_returns_io_error(tmp_path: Path) -> None:
    if not _MARKITDOWN_AVAILABLE:
        pytest.skip("markitdown not installed")
    src = tmp_path / "missing.xlsx"
    out = tmp_path / "missing.md"
    result = MarkitdownConverter().convert(src, output_path=out)
    assert result.success is False
    # markitdown は内部で FileNotFoundError を投げるので IO_ERROR にマップされる
    assert result.error_kind in (
        ConversionErrorKind.IO_ERROR,
        ConversionErrorKind.EXTRACTION_FAILED,
    )
