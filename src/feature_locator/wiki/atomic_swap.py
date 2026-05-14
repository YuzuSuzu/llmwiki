"""Wiki atomic swap ユーティリティ (T11 Phase 5)。

NFR-S-09 / FD §5.1 図中: ``wiki/.tmp/*.md`` に書き込み、``os.replace``
で atomic rename することで「半生成 (partially written) を配信させない」
ことを保証する。

設計ポイント:
    - ``target`` と同じディレクトリに ``<basename>.tmp`` を生成する
      (異ファイルシステムでの ``os.replace`` 失敗を避けるため)。
    - 失敗時は tmp ファイルを必ず削除する (リーク防止)。
    - 並行リーダが ``target`` を開いている瞬間でも、Windows / POSIX
      とも ``os.replace`` が atomic (同一 FS) であるため、半生成内容は
      観測されない。
    - テスト用に ``replace_func`` / ``write_func`` を注入できる
      (FileSystem Port の代替、ADR-017)。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Final

logger = logging.getLogger(__name__)

#: tmp ファイルの接尾辞 (``foo.md`` → ``foo.md.tmp``)。
TMP_SUFFIX: Final[str] = ".tmp"

#: 既定エンコーディング。
DEFAULT_ENCODING: Final[str] = "utf-8"


def _default_write(tmp_path: Path, data: bytes) -> None:
    """tmp ファイルへ ``bytes`` を書く既定実装 (FileSystem Port の本番)。"""
    with tmp_path.open("wb") as fp:
        fp.write(data)


def _default_replace(tmp_path: Path, target: Path) -> None:
    """``os.replace`` を呼ぶ既定実装。"""
    os.replace(tmp_path, target)


def atomic_write(
    target: Path,
    content: str,
    *,
    encoding: str = DEFAULT_ENCODING,
    write_func: Callable[[Path, bytes], None] | None = None,
    replace_func: Callable[[Path, Path], None] | None = None,
) -> Path:
    """``target`` に Markdown 文字列を atomic に書き込む。

    動作:
        1. ``target.parent`` を ``mkdir(parents=True, exist_ok=True)``。
        2. ``target.parent / (target.name + ".tmp")`` に書込。
        3. ``os.replace(tmp, target)`` で atomic rename。
        4. 失敗時は tmp を ``unlink(missing_ok=True)`` で削除。

    Args:
        target: 書込先絶対パス (``Path``)。
        content: 書き込む UTF-8 文字列。
        encoding: ``content`` のエンコーディング (既定 ``utf-8``)。
        write_func: tmp 書込に使う関数注入 (テスト用)。
        replace_func: ``os.replace`` に使う関数注入 (テスト用)。

    Returns:
        実際に書込まれた ``target`` パス。

    Raises:
        OSError: 親ディレクトリ作成 / 書込 / rename に失敗した場合。
            (tmp ファイルは削除済)。
    """
    if not isinstance(target, Path):
        raise TypeError(f"target must be Path, got {type(target).__name__}")
    if content is None:
        raise ValueError("content must not be None")

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / (target.name + TMP_SUFFIX)

    writer = write_func if write_func is not None else _default_write
    replacer = replace_func if replace_func is not None else _default_replace
    try:
        writer(tmp_path, content.encode(encoding))
        replacer(tmp_path, target)
    except OSError as exc:
        # NFR-R-01 部分失敗の許容: tmp を消して例外を上位に投げる
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "atomic_write: tmp cleanup failed",
                extra={"tmp": str(tmp_path)},
                exc_info=True,
            )
        logger.error(
            "atomic_write failed",
            extra={"target": str(target), "error": type(exc).__name__},
        )
        raise
    return target


def append_log_line(
    target: Path,
    line: str,
    *,
    encoding: str = DEFAULT_ENCODING,
) -> Path:
    """``target`` に 1 行追記する (Wiki ``log.md`` 用、atomic ではない)。

    Wiki ``log.md`` は累積追記であり、各行が独立した監査痕跡となる。
    部分失敗時にも他の log 行を失わないため、本関数は atomic_swap を
    使わずに ``open('a')`` で追記のみ行う。

    Args:
        target: ``log.md`` の絶対パス。
        line: 追記する 1 行 (末尾改行は本関数が付与する)。
        encoding: テキストエンコーディング。

    Returns:
        ``target``。

    Raises:
        OSError: ディレクトリ作成 / 書込に失敗した場合。
    """
    if not isinstance(target, Path):
        raise TypeError(f"target must be Path, got {type(target).__name__}")
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = "" if line.endswith("\n") else "\n"
    with target.open("a", encoding=encoding) as fp:
        fp.write(line + suffix)
    return target


__all__ = ["DEFAULT_ENCODING", "TMP_SUFFIX", "append_log_line", "atomic_write"]
