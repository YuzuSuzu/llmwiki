"""SHA-256 計算ヘルパ (T06 Phase 1)。

ADR-016 staging 整合: Office 系ファイルでロックエラーが出た場合は
staging コピー後のローカルパスで再試行する。本モジュールはハッシュ計算に
専念し、コピー処理は ``scanner.staging`` に委譲する。

参照: 02_functional_design.md v0.4 §4.1 (差分検知 + sha256 計算)
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import BinaryIO

logger = logging.getLogger(__name__)

#: 4MB チャンク (FD §4.1, メモリ効率重視)
DEFAULT_CHUNK_SIZE: int = 4 * 1024 * 1024


def hash_stream(stream: BinaryIO, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """バイトストリームの SHA-256 を計算する。

    Args:
        stream: 読取可能なバイナリストリーム (current position から末尾まで読む)。
        chunk_size: 1 回の read で読む最大バイト数 (既定 4MB)。

    Returns:
        16 進小文字 64 文字の SHA-256 ダイジェスト。
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    digest = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def hash_file(path: str | Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """ファイルの SHA-256 を計算する (4MB チャンク読込)。

    ADR-011 Read-Only: ``open(mode='rb')`` のみ使用。

    Args:
        path: 計算対象の絶対パス。
        chunk_size: 1 回の read で読む最大バイト数。

    Returns:
        SHA-256 ダイジェスト (16 進小文字)。

    Raises:
        FileNotFoundError: パスが存在しない。
        PermissionError: 読取権限がない。
        OSError: その他 I/O 失敗。
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"hash_file: not found: {p}")
    with p.open("rb") as fp:
        return hash_stream(fp, chunk_size=chunk_size)


def hash_file_with_retry(
    path: str | Path,
    *,
    staging_copier: object | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> tuple[str, Path]:
    """ファイルが locked なら staging copy 後に再試行する。

    Args:
        path: 原本パス (target_roots 配下、Read-Only)。
        staging_copier: ``copy_to_staging(src) -> Path`` を提供する任意の
            オブジェクト (``scanner.staging`` の関数を渡す想定)。
            ``None`` の場合はリトライせず元の例外を再 raise。
        chunk_size: 1 回の read バイト数。

    Returns:
        ``(sha256, path_used)``: ハッシュ値と、実際にハッシュ計算に使った
        ファイルパス (原本 or staging コピー)。

    Raises:
        OSError: staging コピーも失敗した場合。
    """
    src = Path(path)
    try:
        return hash_file(src, chunk_size=chunk_size), src
    except PermissionError as exc:
        logger.info(
            "hash_file_with_retry: file locked, retrying via staging",
            extra={"path": str(src), "error": str(exc)},
        )
        if staging_copier is None:
            raise
        copy_fn = getattr(staging_copier, "copy_to_staging", None)
        if copy_fn is None or not callable(copy_fn):
            raise
        staged = copy_fn(src)
        if not isinstance(staged, Path):
            staged = Path(staged)
        return hash_file(staged, chunk_size=chunk_size), staged


def short_sha(sha256_hex: str, length: int = 12) -> str:
    """sha256 を staging ディレクトリ名等に使う短縮表現に変換する。

    Args:
        sha256_hex: 64 文字の 16 進ダイジェスト。
        length: 切り出し長 (既定 12 文字)。

    Returns:
        ``sha256_hex`` の先頭 ``length`` 文字。
    """
    if not sha256_hex:
        raise ValueError("short_sha: empty digest")
    if length <= 0 or length > 64:
        raise ValueError("short_sha: length must be in 1..64")
    return sha256_hex[:length]
