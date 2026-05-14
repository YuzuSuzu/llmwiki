"""target_roots を再帰 walk するクローラ (T06 Phase 1)。

ADR-011 Read-Only Source Policy 厳守: ``os.walk`` で読取のみ、
``open(mode='r')`` 系のみ使用、書込・タイムスタンプ更新を行わない。

参照:
- 02_functional_design.md v0.4 §4.1 Scanner Worker
- 04_architecture.md v0.4 §8.1 Scan Pipeline
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CrawledFile:
    """巡回で発見したファイル 1 件 (メタデータのみ、本体は未読)。

    Attributes:
        source_path: 絶対パス (UNC を含む)。
        root_label: 由来となる ``target_root.label``。
        folder_path: 親フォルダの絶対パス。
        file_name: ファイル名 (basename)。
        extension: 拡張子 (``.md`` 等、小文字)。
        size_bytes: ファイルサイズ (バイト)。
        modified_at: 最終更新時刻 (UTC ISO 8601)。
    """

    source_path: str
    root_label: str
    folder_path: str
    file_name: str
    extension: str
    size_bytes: int
    modified_at: str


def _normalize_extensions(extensions: Iterable[str]) -> frozenset[str]:
    """拡張子集合を小文字 + 先頭ドット付きに正規化する。"""
    normalized: set[str] = set()
    for ext in extensions:
        if not ext:
            continue
        e = ext.lower()
        if not e.startswith("."):
            e = "." + e
        normalized.add(e)
    return frozenset(normalized)


def _normalize_excludes(exclude_dirs: Iterable[str]) -> frozenset[str]:
    """除外ディレクトリ名集合を正規化する (basename 比較用)。"""
    return frozenset(name.strip() for name in exclude_dirs if name and name.strip())


def _format_mtime(mtime: float) -> str:
    """``stat.st_mtime`` を UTC ISO 8601 文字列に変換する。"""
    return datetime.fromtimestamp(mtime, tz=UTC).isoformat(timespec="seconds")


def crawl_root(
    root_path: str,
    root_label: str,
    *,
    include_extensions: Iterable[str],
    exclude_dirs: Iterable[str],
    follow_symlinks: bool = False,
) -> Iterator[CrawledFile]:
    """1 つの target_root 配下を再帰 walk する。

    Args:
        root_path: ルート絶対パスまたは UNC パス。
        root_label: ``TargetRoot.label`` (audit 用)。
        include_extensions: 対象拡張子 (例: ``[".md", ".xlsx"]``)。
        exclude_dirs: 巡回除外ディレクトリ名 (例: ``[".git", "node_modules"]``)。
        follow_symlinks: シンボリックリンクを辿るか (既定 False、ループ防止)。

    Yields:
        ``CrawledFile``: 拡張子フィルタを通過したファイルのメタデータ。

    Notes:
        - パスが存在しない / 到達不可なら警告ログを出して空 iterator を返す。
        - ``os.walk`` の ``onerror`` で例外を捕捉しログに残す (1 ファイルの
          パーミッションエラーで全体停止しない)。
    """
    include = _normalize_extensions(include_extensions)
    excludes = _normalize_excludes(exclude_dirs)

    root = Path(root_path)
    if not root.exists():
        logger.warning(
            "crawl_root: path does not exist", extra={"root": str(root), "label": root_label}
        )
        return
    if not root.is_dir():
        logger.warning(
            "crawl_root: path is not a directory",
            extra={"root": str(root), "label": root_label},
        )
        return

    def _on_error(exc: OSError) -> None:
        logger.warning(
            "crawl_root: os.walk error",
            extra={"root": str(root), "label": root_label, "error": str(exc)},
        )

    for dirpath, dirnames, filenames in os.walk(
        str(root), followlinks=follow_symlinks, onerror=_on_error
    ):
        # exclude_dirs を in-place で削除して降下を抑止
        dirnames[:] = [d for d in dirnames if d not in excludes]

        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if include and ext not in include:
                continue
            full_path = os.path.join(dirpath, fname)
            try:
                st = os.stat(full_path)
            except OSError as exc:
                logger.warning(
                    "crawl_root: stat failed",
                    extra={"path": full_path, "label": root_label, "error": str(exc)},
                )
                continue
            yield CrawledFile(
                source_path=full_path,
                root_label=root_label,
                folder_path=dirpath,
                file_name=fname,
                extension=ext,
                size_bytes=int(st.st_size),
                modified_at=_format_mtime(st.st_mtime),
            )


def crawl_all(
    target_roots: Iterable[tuple[str, str]],
    *,
    include_extensions: Iterable[str],
    exclude_dirs: Iterable[str],
) -> Iterator[CrawledFile]:
    """複数 target_roots を順次 walk する便宜関数。

    Args:
        target_roots: ``(path, label)`` のタプル列。
        include_extensions: 対象拡張子。
        exclude_dirs: 除外ディレクトリ名。

    Yields:
        全 root を結合した ``CrawledFile`` 列。
    """
    for path, label in target_roots:
        yield from crawl_root(
            path,
            label,
            include_extensions=include_extensions,
            exclude_dirs=exclude_dirs,
        )
