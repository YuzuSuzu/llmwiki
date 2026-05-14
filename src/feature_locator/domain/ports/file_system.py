"""FileSystem Port (ADR-017)。

Wiki atomic swap (tmp → rename) や staging コピーをテスト可能にするため抽象化。
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Protocol


class FileSystem(Protocol):
    """ファイルシステム操作 Port。"""

    def write_atomic(self, target: Path, content: bytes) -> None:
        """tmp ファイル → rename で atomic に書き込む (NFR-S-09 Wiki 配信)。"""
        ...

    def open_read(self, path: Path) -> BinaryIO:
        """読取専用で開く。"""
        ...

    def exists(self, path: Path) -> bool:
        """パスが存在するか。"""
        ...
