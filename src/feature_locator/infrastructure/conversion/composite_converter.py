"""Composite Converter (T08 Phase 2)。

複数の ``Converter`` を保持し、入力ファイルの拡張子に応じて適切な実装を
選択する dispatch ロジック。

設計:
- ``register()`` で動的に Converter を追加可能。
- ``convert()`` は ``supports()`` で最初に該当した Converter に委譲。
- 該当無しの場合は ``UNSUPPORTED`` を返す (例外は送出しない)。

参照: 02_functional_design.md v0.4 §4.7
"""

from __future__ import annotations

import logging
from pathlib import Path

from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
    Converter,
)

logger = logging.getLogger(__name__)


class CompositeConverter:
    """拡張子に応じて子 Converter にディスパッチする。"""

    def __init__(self, converters: list[Converter] | None = None) -> None:
        """初期化。

        Args:
            converters: 初期登録する ``Converter`` 列。優先順序で並べる。
        """
        self._converters: list[Converter] = list(converters or [])

    def register(self, converter: Converter) -> None:
        """``Converter`` を末尾に追加する。

        Args:
            converter: ``supports`` / ``convert`` を実装するオブジェクト。

        Raises:
            TypeError: ``Converter`` Protocol を満たさない (``supports`` または
                ``convert`` の callable メソッドが欠落している) 場合。

        Notes:
            ``@runtime_checkable`` Protocol は属性存在しか確認しないため、
            ここで明示的な ``callable`` チェックを追加して Liskov 違反を早期検知する
            (Major-3 対応)。
        """
        if not callable(getattr(converter, "supports", None)) or not callable(
            getattr(converter, "convert", None)
        ):
            raise TypeError(
                f"converter must satisfy Converter protocol "
                f"(supports/convert callables required), got {type(converter).__name__}"
            )
        self._converters.append(converter)

    def _find(self, extension: str) -> Converter | None:
        """拡張子に対応する最初の ``Converter`` を返す。"""
        ext = extension.lower()
        for c in self._converters:
            if c.supports(ext):
                return c
        return None

    def supports(self, extension: str) -> bool:
        """登録済み Converter のいずれかが対応していれば True。"""
        return self._find(extension) is not None

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        """``source_path`` の拡張子に応じて変換を実行する。

        Args:
            source_path: 変換元。
            output_path: 出力先 ``.md``。

        Returns:
            ``ConversionResult``。対応 Converter が無ければ ``UNSUPPORTED``。
        """
        ext = Path(source_path).suffix.lower()
        converter = self._find(ext)
        if converter is None:
            logger.info(
                "composite: unsupported extension",
                extra={"extension": ext},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.UNSUPPORTED,
                error_message=f"unsupported extension: {ext}",
            )
        return converter.convert(source_path, output_path=output_path)
