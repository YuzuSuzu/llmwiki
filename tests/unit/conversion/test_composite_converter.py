"""``infrastructure.conversion.composite_converter`` ユニットテスト (T08)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
)
from feature_locator.infrastructure.conversion.composite_converter import (
    CompositeConverter,
)


class _StubConverter:
    """テスト用 ``Converter`` 実装。"""

    def __init__(self, extensions: set[str], success: bool = True) -> None:
        self._extensions = {e.lower() for e in extensions}
        self._success = success
        self.calls: list[Path] = []

    def supports(self, extension: str) -> bool:
        return extension.lower() in self._extensions

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        self.calls.append(source_path)
        if self._success:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(f"# from {source_path.suffix}\n", encoding="utf-8")
            return ConversionResult(
                success=True, output_bytes=output_path.stat().st_size
            )
        return ConversionResult(
            success=False,
            error_kind=ConversionErrorKind.EXTRACTION_FAILED,
            error_message="stub failure",
        )


def test_dispatch_chooses_first_matching_converter(tmp_path: Path) -> None:
    text_c = _StubConverter({".md", ".txt"})
    office_c = _StubConverter({".xlsx"})
    composite = CompositeConverter([text_c, office_c])

    src = tmp_path / "a.md"
    src.write_text("hello", encoding="utf-8")
    out = tmp_path / "a.out.md"
    composite.convert(src, output_path=out)
    assert text_c.calls == [src]
    assert office_c.calls == []


def test_unsupported_extension_returns_unsupported(tmp_path: Path) -> None:
    composite = CompositeConverter([_StubConverter({".md"})])
    src = tmp_path / "a.bin"
    src.write_bytes(b"x")
    out = tmp_path / "a.bin.md"
    result = composite.convert(src, output_path=out)
    assert result.success is False
    assert result.error_kind is ConversionErrorKind.UNSUPPORTED


def test_register_appends_dynamically(tmp_path: Path) -> None:
    composite = CompositeConverter()
    assert composite.supports(".docx") is False
    composite.register(_StubConverter({".docx"}))
    assert composite.supports(".docx") is True


def test_supports_returns_false_for_unknown() -> None:
    composite = CompositeConverter([_StubConverter({".md"})])
    assert composite.supports(".zzz") is False


def test_register_rejects_non_converter() -> None:
    """Major-3: Protocol 不満な値は ``TypeError`` で早期検知すること。"""
    composite = CompositeConverter()

    class _Broken:
        """``supports`` のみ持ち ``convert`` を欠く不正実装。"""

        def supports(self, extension: str) -> bool:  # noqa: D401
            return True

    with pytest.raises(TypeError):
        composite.register(_Broken())  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        composite.register(object())  # type: ignore[arg-type]
