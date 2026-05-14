"""StorageBackend Port (ADR-014)。

実装プロファイル:
- LocalFsBackend (ローカル)
- UNCBackend (UNC、ドメイン統合認証)
- 将来: SharePointBackend / S3Backend / BoxBackend

ADR-011 Read-Only Source Policy: target_roots は厳格に読取専用。
書込・更新・削除・タイムスタンプ変更 全て禁止。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePath
from typing import BinaryIO, Iterator, Protocol


class FileMetadata(Protocol):
    """ファイルメタデータ (読取のみ)。"""

    source_path: str
    size_bytes: int
    modified_at: datetime
    sha256: str


class StorageBackend(Protocol):
    """ストレージバックエンド抽象。

    NFR-S-24 (Read-Only Source) のため、書込メソッドは定義しない。
    """

    def list_files(self, root: str) -> Iterator[FileMetadata]:
        """ルート配下を再帰的に列挙する (読取のみ)。"""
        ...

    def read_bytes(self, source_path: str) -> bytes:
        """ファイルをバイト列で読み出す。

        Office 系 (xlsx/docx) はロック取得が発生する恐れがあるため、
        Scanner 側で staging.copy_to_staging() 経由で呼び出すこと (ADR-016)。
        """
        ...

    def open_read_stream(self, source_path: str) -> BinaryIO:
        """読取専用ストリームを開く (staging コピー用)。"""
        ...

    def get_metadata(self, source_path: str) -> FileMetadata:
        """メタデータのみ取得 (本体は読まない、差分検知用)。"""
        ...
