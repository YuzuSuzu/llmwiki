"""プレーンテキスト Converter (T08 Phase 2)。

``.md`` / ``.txt`` / ``.csv`` を読み込み、エンコーディングを判定して
UTF-8 (改行 LF) で書き出すシンプルな実装。chardet 等の外部依存は使わず、
以下の順で decode を試行する:

1. UTF-16 LE/BE BOM 検出 (最優先、``\\xff\\xfe`` を cp932 に消費させない)
2. ``utf-8-sig`` (UTF-8 BOM 付き)
3. ``utf-8``
4. ``cp932``
5. ``utf-8`` + ``errors='replace'`` (lossy decode、バイナリ混入時の安全弁)

参照: 02_functional_design.md v0.4 §4.7
"""

from __future__ import annotations

import logging
from pathlib import Path

from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
)

logger = logging.getLogger(__name__)

#: 本実装が扱う拡張子セット。
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".md", ".txt", ".csv"})

#: 試行するエンコーディング順 (BOM 検出後のフォールバック)。
_ENCODING_CANDIDATES: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp932")

#: UTF-16 LE BOM。
_UTF16_LE_BOM: bytes = b"\xff\xfe"

#: UTF-16 BE BOM。
_UTF16_BE_BOM: bytes = b"\xfe\xff"

#: UTF-8 出力時の改行コード。
_OUTPUT_NEWLINE: str = "\n"


def _decode_with_fallback(data: bytes) -> str:
    """バイト列を最も成功確率の高いエンコーディングで decode する。

    試行順序 (モジュール docstring と一致):
    1. UTF-16 LE/BE BOM 検出 (BOM ありなら ``utf-16`` で decode)。
    2. ``utf-8-sig`` (UTF-8 BOM 付きを剥離して decode)。
    3. ``utf-8``。
    4. ``cp932`` (Windows 日本語コードページ)。
    5. ``utf-8`` + ``errors='replace'`` (lossy decode、バイナリ混入対応)。

    Args:
        data: 原本のバイト列。

    Returns:
        decode 後の文字列。最後の手段として UTF-8 + replace を使う。
    """
    # 1. UTF-16 BOM を最優先で検出 (cp932 が ``\xff\xfe`` を消費しないように)
    #    BOM が偶然 binary 先頭にあるケースでは utf-16 decode 自体が失敗するため、
    #    その場合は通常のフォールバックチェインに戻す。
    if data.startswith((_UTF16_LE_BOM, _UTF16_BE_BOM)):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass  # binary 混入として通常チェインに委譲

    # 2. BOM 無しの単純テキストは UTF-8 / cp932 を順に試行
    for enc in _ENCODING_CANDIDATES:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue

    # 3. どれも失敗したら lossy decode (バイナリ混入対応)
    logger.warning("text decode fallback to utf-8 replace")
    return data.decode("utf-8", errors="replace")


class TextConverter:
    """プレーンテキスト系を UTF-8 Markdown に正規化する Converter。"""

    def supports(self, extension: str) -> bool:
        """``.md`` / ``.txt`` / ``.csv`` のみ True。"""
        return extension.lower() in SUPPORTED_EXTENSIONS

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        """``source_path`` を UTF-8 Markdown として ``output_path`` に書き出す。

        Args:
            source_path: 変換元 (Read-Only)。
            output_path: 出力先 ``.md`` Path。

        Returns:
            ``ConversionResult``。失敗時は ``IO_ERROR`` を返す。
        """
        try:
            data = Path(source_path).read_bytes()
        except FileNotFoundError as exc:
            logger.warning(
                "text_converter: source not found",
                extra={"error": str(exc)},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.IO_ERROR,
                error_message="source not found",
            )
        except OSError as exc:
            logger.warning(
                "text_converter: read failed",
                extra={"error": type(exc).__name__},
            )
            return ConversionResult(
                success=False,
                error_kind=ConversionErrorKind.IO_ERROR,
                error_message=f"read failed: {type(exc).__name__}",
            )

        text = _decode_with_fallback(data)
        # 改行を LF に正規化
        text = text.replace("\r\n", _OUTPUT_NEWLINE).replace("\r", _OUTPUT_NEWLINE)

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(text, encoding="utf-8", newline=_OUTPUT_NEWLINE)
        except OSError as exc:
            logger.warning(
                "text_converter: write failed",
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
