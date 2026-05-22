"""markitdown ベース Converter (T08 Phase 2)。

Office 系 (``.xlsx`` / ``.xls`` / ``.docx`` / ``.pptx``) と ``.pdf`` を
``markitdown`` ライブラリで Markdown に変換する。

挙動:
- ``markitdown`` が import 不能な環境では ``supports()`` が False を返し、
  ``convert()`` は ``ConversionResult(error_kind=EXTRACTION_FAILED)``。
- ``MarkItDown().convert(path)`` の例外は ``ConversionResult`` に閉じ込め、
  呼出元へは送出しない (NFR-R-01 部分失敗の許容)。

参照: 02_functional_design.md v0.4 §4.7, 04_architecture.md v0.4 ADR-016
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
)

logger = logging.getLogger(__name__)

#: markitdown が公式にサポートする拡張子のうち、本プロジェクトで利用するもの。
#:
#: T24-AP: マクロ有効形式 (.docm/.xlsm/.pptm) と .rtf を追加。
#: markitdown 内部では .docx 系と同じパスを通るため概ね動作するが、
#: 変換失敗時は ConversionResult(EXTRACTION_FAILED) で安全に skip される。
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".xlsx",
        ".xlsm",
        ".xls",
        ".docx",
        ".docm",
        ".doc",
        ".rtf",
        ".pptx",
        ".pptm",
        ".ppt",
        ".pdf",
    }
)


def _load_markitdown_cls() -> type[Any] | None:
    """markitdown が利用可能なら ``MarkItDown`` クラスを返す。

    Returns:
        ``MarkItDown`` クラス、または import 失敗時 ``None``。
    """
    try:
        from markitdown import MarkItDown  # type: ignore[import-not-found]
    except ImportError as exc:
        logger.info(
            "markitdown not installed", extra={"error": type(exc).__name__}
        )
        return None
    return MarkItDown


class MarkitdownConverter:
    """``markitdown`` を呼び出す Converter 実装。

    Notes:
        ``__init__`` ではクラス参照のみを解決する (``is_available`` を一定時間で
        判定可能にするため)。実インスタンス ``MarkItDown()`` の生成は
        ``_get_instance`` で最初の ``convert()`` 呼出時まで遅延する。
        markitdown 内部の重い初期化 (PDF/Office パーサのロード) はこの遅延で
        skip 可能。
    """

    def __init__(self) -> None:
        """初期化時に markitdown のロード可否を確定させる。"""
        self._cls = _load_markitdown_cls()
        self._instance: Any | None = None

    @property
    def is_available(self) -> bool:
        """markitdown が import できれば True。"""
        return self._cls is not None

    def _get_instance(self) -> Any:
        """``MarkItDown`` インスタンスを lazy 生成する。

        Returns:
            ``MarkItDown`` インスタンス。``self._cls`` が ``None`` (markitdown
            未インストール) の場合は ``None``。
        """
        if self._instance is None and self._cls is not None:
            self._instance = self._cls()
        return self._instance

    def supports(self, extension: str) -> bool:
        """対象拡張子なら True (markitdown 不在時も True を返し、convert で失敗扱い)。

        Notes:
            ``CompositeConverter`` から見ると「対象拡張子だが変換不能」という
            ケースが分かるよう、扱いたい拡張子は常に True を返す。
            実際の失敗判定は ``convert()`` で ``EXTRACTION_FAILED`` として返す。
        """
        return extension.lower() in SUPPORTED_EXTENSIONS

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        """markitdown で変換し ``output_path`` に書き出す。

        Args:
            source_path: 変換元 (Office staging 済みパス推奨)。
            output_path: 出力先 ``.md``。

        Returns:
            ``ConversionResult``。markitdown 不在 / 変換失敗 / IO 失敗で
            ``ConversionErrorKind`` の各値を返す。
        """
        if not self.is_available:
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.EXTRACTION_FAILED,
                error_message="markitdown not installed",
            )

        md = self._get_instance()
        if md is None:
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.EXTRACTION_FAILED,
                error_message="markitdown init failed",
            )

        # markitdown.convert は str path を期待 (Windows Path も str 化)
        src_str = str(source_path)
        try:
            result = md.convert(src_str)
        except FileNotFoundError as exc:
            logger.warning(
                "markitdown: source not found",
                extra={"error": type(exc).__name__},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.IO_ERROR,
                error_message="source not found",
            )
        # NOTE: markitdown 内部は多種の例外を送出するため、ここだけ広めに捕捉する。
        # NFR-R-01「1 ファイル失敗で全体停止しない」を担保するための例外境界。
        except Exception as exc:
            logger.warning(
                "markitdown: convert failed",
                extra={"error": type(exc).__name__},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.EXTRACTION_FAILED,
                error_message=f"convert failed: {type(exc).__name__}",
            )

        text = getattr(result, "text_content", None) or ""

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            logger.warning(
                "markitdown: write failed",
                extra={"error": type(exc).__name__},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.IO_ERROR,
                error_message=f"write failed: {type(exc).__name__}",
            )

        return ConversionResult(
            success=True,
            output_bytes=output_path.stat().st_size,
        )
