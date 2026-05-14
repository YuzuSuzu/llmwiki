"""Converter Port (T08 Phase 2 / Markdown 変換)。

ファイルを Markdown 形式に変換する抽象境界。``infrastructure.conversion``
配下に具象 (markitdown / プレーンテキスト) を配置し、``application`` 層は
本 Port 経由でのみ呼び出す (ADR-014, NFR-M-10)。

import-linter 整合:
    本ファイルは ``domain.ports`` 配下のため、``infrastructure`` / ``db`` を
    直接 import してはならない (DIP / domain_purity 契約)。

参照:
- 01_requirements.md v1.0 FR-02 / NFR-R-01
- 02_functional_design.md v0.4 §4.7
- 04_architecture.md v0.4 §8.1, ADR-016
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable


class ConversionErrorKind(StrEnum):
    """変換失敗時の分類。

    Notes:
        ``too_large`` は事前判定 (max_file_mb 超過) で使う。``unsupported``
        は ``CompositeConverter`` が拡張子未対応と判断した場合。
        ``extraction_failed`` は markitdown 内部の例外、``io_error`` は
        ファイル read / 出力 write 失敗、``timeout`` / ``oom`` は将来の
        プロセス分離実装で利用予定。
    """

    TOO_LARGE = "too_large"
    UNSUPPORTED = "unsupported"
    EXTRACTION_FAILED = "extraction_failed"
    IO_ERROR = "io_error"
    TIMEOUT = "timeout"
    OOM = "oom"


@dataclass(frozen=True)
class ConversionResult:
    """1 ファイル分の変換結果。

    Attributes:
        success: 変換成功なら True、失敗時 False。
        error_kind: 失敗時の分類。成功時 None。
        error_message: 失敗時のメッセージ (構造化ログ用、機微情報を含めない)。
        output_bytes: 書き出した Markdown のバイト数 (成功時のみ)。
    """

    success: bool
    error_kind: ConversionErrorKind | None = None
    error_message: str | None = None
    output_bytes: int = 0


@runtime_checkable
class Converter(Protocol):
    """ファイル → Markdown 変換の抽象境界。

    実装は ``infrastructure.conversion`` 配下に置く。``CompositeConverter``
    が拡張子で実装を選択して dispatch する。
    """

    def supports(self, extension: str) -> bool:
        """``extension`` (``.xlsx`` のような ``.`` 始まり小文字) を扱えるか。"""
        ...

    def convert(self, source_path: Path, *, output_path: Path) -> ConversionResult:
        """``source_path`` を Markdown に変換し ``output_path`` へ書き出す。

        Args:
            source_path: 変換元 (Office 系は staging 済みパスを想定)。
            output_path: ``.md`` 出力先。親ディレクトリが無ければ作成する。

        Returns:
            ``ConversionResult`` (成功 / 失敗 + メッセージ)。
        """
        ...
