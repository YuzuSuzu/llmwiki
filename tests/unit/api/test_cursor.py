"""Cursor pagination 単体テスト (T12 Phase 6)。"""

from __future__ import annotations

import time

import pytest

from feature_locator.api.cursor import (
    _SECRET_CACHE,
    CursorState,
    decode_cursor,
    encode_cursor,
)
from feature_locator.api.schemas.errors import InvalidCursor


@pytest.fixture(autouse=True)
def _reset_secret_cache() -> None:
    """各テスト前に in-memory secret をリセットする。"""
    _SECRET_CACHE.clear()
    yield
    _SECRET_CACHE.clear()


def test_encode_decode_roundtrip() -> None:
    """encode → decode で同じ state が復元できる。"""
    state = CursorState(offset=42, sort_key="score_desc", filter_hash="abc")
    cursor = encode_cursor(state)
    restored = decode_cursor(cursor)
    assert restored.offset == 42
    assert restored.sort_key == "score_desc"
    assert restored.filter_hash == "abc"


def test_tampered_signature_rejected() -> None:
    """signature を 1 文字変えると ``InvalidCursor`` になる。"""
    cursor = encode_cursor(CursorState(offset=1))
    payload, sig = cursor.split(".")
    tampered_sig = sig[:-1] + ("A" if sig[-1] != "A" else "B")
    with pytest.raises(InvalidCursor):
        decode_cursor(f"{payload}.{tampered_sig}")


def test_tampered_payload_rejected() -> None:
    """payload を 1 文字変えても signature 不一致で reject される。"""
    cursor = encode_cursor(CursorState(offset=1))
    payload, sig = cursor.split(".")
    tampered_payload = payload[:-1] + ("A" if payload[-1] != "A" else "B")
    with pytest.raises(InvalidCursor):
        decode_cursor(f"{tampered_payload}.{sig}")


def test_expired_cursor_rejected() -> None:
    """TTL 経過後の cursor は ``InvalidCursor`` になる。"""
    state = CursorState(offset=5, issued_at=time.time() - 1000.0)
    cursor = encode_cursor(state)
    with pytest.raises(InvalidCursor):
        decode_cursor(cursor, ttl_sec=10)


def test_invalid_format_rejected() -> None:
    """``.`` 区切りが無い文字列は弾く。"""
    with pytest.raises(InvalidCursor):
        decode_cursor("notacursor")


def test_dict_payload_supported() -> None:
    """``encode_cursor`` は dict も受け付ける (将来拡張用)。"""
    cursor = encode_cursor(
        {
            "offset": 7,
            "sort_key": "id_asc",
            "filter_hash": "",
            "issued_at": time.time(),
        }
    )
    restored = decode_cursor(cursor)
    assert restored.offset == 7
    assert restored.sort_key == "id_asc"
