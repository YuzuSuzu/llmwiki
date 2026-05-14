"""hashing モジュールのユニットテスト (T06 Phase 1)。"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest

from feature_locator.scanner.hashing import (
    DEFAULT_CHUNK_SIZE,
    hash_file,
    hash_file_with_retry,
    hash_stream,
    short_sha,
)


def test_hash_stream_known_value() -> None:
    """既知の文字列に対する sha256 が hashlib と一致すること。"""
    data = b"feature-locator-phase1"
    expected = hashlib.sha256(data).hexdigest()
    actual = hash_stream(io.BytesIO(data))
    assert actual == expected
    assert len(actual) == 64


def test_hash_stream_empty() -> None:
    """空ストリームの sha256。"""
    expected = hashlib.sha256(b"").hexdigest()
    assert hash_stream(io.BytesIO(b"")) == expected


def test_hash_stream_chunked_matches_one_shot() -> None:
    """チャンクサイズに関わらず結果が一致すること。"""
    data = b"\x00\x01\x02" * 10_000  # 30000 byte
    one_shot = hash_stream(io.BytesIO(data))
    chunked = hash_stream(io.BytesIO(data), chunk_size=1024)
    tiny = hash_stream(io.BytesIO(data), chunk_size=7)
    assert one_shot == chunked == tiny


def test_hash_stream_invalid_chunk_size() -> None:
    """chunk_size <= 0 で ValueError。"""
    with pytest.raises(ValueError):
        hash_stream(io.BytesIO(b"x"), chunk_size=0)


def test_hash_file_reads_path(tmp_path: Path) -> None:
    """tmp_path 配下のファイルを正しくハッシュ化できること。"""
    payload = b"hello-feature-locator"
    target = tmp_path / "sample.bin"
    target.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    assert hash_file(target) == expected


def test_hash_file_not_found(tmp_path: Path) -> None:
    """存在しないパスは FileNotFoundError。"""
    with pytest.raises(FileNotFoundError):
        hash_file(tmp_path / "missing.bin")


def test_short_sha_truncates() -> None:
    """short_sha が指定長で切り出すこと。"""
    digest = "a" * 64
    assert short_sha(digest) == "a" * 12
    assert short_sha(digest, length=8) == "a" * 8


def test_short_sha_invalid_length() -> None:
    """range 外 length は ValueError。"""
    with pytest.raises(ValueError):
        short_sha("abcd", length=0)
    with pytest.raises(ValueError):
        short_sha("abcd", length=65)
    with pytest.raises(ValueError):
        short_sha("")


def test_hash_file_with_retry_uses_staging(tmp_path: Path, monkeypatch) -> None:
    """PermissionError → staging copier 経由で再試行する経路を検証する。"""
    real = tmp_path / "locked.bin"
    real.write_bytes(b"payload-A")
    staged = tmp_path / "staged.bin"
    staged.write_bytes(b"payload-A")

    # 最初の hash_file 呼出のみ PermissionError を投げる
    calls = {"n": 0}
    original_open = Path.open

    def fake_open(self, mode="r", *args, **kwargs):  # type: ignore[no-untyped-def]
        if self == real and calls["n"] == 0:
            calls["n"] += 1
            raise PermissionError("locked for test")
        return original_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fake_open)

    class DummyCopier:
        def copy_to_staging(self, src: Path) -> Path:
            return staged

    sha, used = hash_file_with_retry(real, staging_copier=DummyCopier())
    assert used == staged
    assert sha == hashlib.sha256(b"payload-A").hexdigest()


def test_default_chunk_size_constant() -> None:
    """DEFAULT_CHUNK_SIZE は 4MB であること (FD §4.1)。"""
    assert DEFAULT_CHUNK_SIZE == 4 * 1024 * 1024
