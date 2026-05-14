"""LocalFsBackend: StorageBackend Port のローカル FS 実装 (T06 Phase 1)。

ADR-011 Read-Only Source Policy:
    本クラスは ``open(mode='rb')`` 系のみを実装し、書込・更新・削除・
    タイムスタンプ変更系のメソッドは提供しない。

参照:
- domain/ports/storage_backend.py
- 04_architecture.md v0.4 §8.1 / ADR-014
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LocalFileMetadata:
    """``FileMetadata`` Protocol を満たすデータクラス。

    sha256 は遅延計算のため、メタデータのみ取得時は空文字とする
    (差分検知でハッシュ計算をスキップするケースを許容するため)。
    """

    source_path: str
    size_bytes: int
    modified_at: datetime
    sha256: str = ""


class LocalFsBackend:
    """ローカル FS / マウント済 UNC で動く StorageBackend 実装。

    UNC パスでも Python の ``open`` / ``os`` モジュールが透過的に扱える
    (Windows の場合、OS が SMB クライアントを担う)。
    ネットワーク固有の retry / circuit breaker は ``UNCBackend`` で拡張する。
    """

    def __init__(self, *, follow_symlinks: bool = False) -> None:
        """初期化。

        Args:
            follow_symlinks: True なら walk 中にシンボリックリンクを辿る
                (既定 False、ループ防止)。
        """
        self._follow_symlinks = follow_symlinks

    # ------------------------------------------------------------------
    # StorageBackend Protocol 実装
    # ------------------------------------------------------------------

    def list_files(self, root: str) -> Iterator[LocalFileMetadata]:
        """``root`` 配下を再帰列挙する (Read-Only)。

        Args:
            root: 絶対パスまたは UNC。

        Yields:
            ``LocalFileMetadata``。

        Notes:
            sha256 は計算しない (差分検知側で必要時のみ計算)。
        """
        root_path = Path(root)
        if not root_path.exists() or not root_path.is_dir():
            logger.warning("list_files: invalid root", extra={"root": str(root_path)})
            return

        def _on_error(exc: OSError) -> None:
            logger.warning(
                "list_files: walk error",
                extra={"root": str(root_path), "error": str(exc)},
            )

        for dirpath, _dirnames, filenames in os.walk(
            str(root_path), followlinks=self._follow_symlinks, onerror=_on_error
        ):
            for fname in filenames:
                full = os.path.join(dirpath, fname)
                try:
                    st = os.stat(full)
                except OSError as exc:
                    logger.warning(
                        "list_files: stat failed",
                        extra={"path": full, "error": str(exc)},
                    )
                    continue
                yield LocalFileMetadata(
                    source_path=full,
                    size_bytes=int(st.st_size),
                    modified_at=datetime.fromtimestamp(st.st_mtime, tz=UTC),
                )

    def read_bytes(self, source_path: str) -> bytes:
        """ファイルをバイト列で読み出す。

        Args:
            source_path: 絶対パス。

        Returns:
            ファイル内容のバイト列。

        Notes:
            Office 系 (xlsx/docx) はロック取得が発生する恐れがあるため、
            Scanner 側で staging.copy_to_staging() 経由で呼び出すこと (ADR-016)。
        """
        p = Path(source_path)
        # mode='rb' のみ。Read-Only Policy 準拠
        with p.open("rb") as fp:
            return fp.read()

    def open_read_stream(self, source_path: str) -> BinaryIO:
        """読取専用ストリームを開く。呼出側で必ず close すること。"""
        p = Path(source_path)
        return p.open("rb")  # type: ignore[return-value]

    def get_metadata(self, source_path: str) -> LocalFileMetadata:
        """メタデータのみ取得 (本体は読まない)。

        Args:
            source_path: 絶対パス。

        Returns:
            ``LocalFileMetadata``。

        Raises:
            FileNotFoundError: 存在しない。
            OSError: stat 失敗。
        """
        p = Path(source_path)
        if not p.exists():
            raise FileNotFoundError(f"get_metadata: not found: {p}")
        st = p.stat()
        return LocalFileMetadata(
            source_path=str(p),
            size_bytes=int(st.st_size),
            modified_at=datetime.fromtimestamp(st.st_mtime, tz=UTC),
        )

    # NOTE: write_bytes / remove / touch などのメソッドは ADR-011 により
    #       絶対に追加しないこと (LocalFsBackend は target_roots を Read-Only
    #       で扱う前提)。書込系は ``infrastructure.filesystem`` (Wiki 配信)
    #       など別 Port で実装する。
