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
    """signature を 1 文字変えると ``InvalidCursor`` になる。

    R2-M-3: HMAC-SHA256 → base64url 末尾文字は 4 bit パディングを含むため、
    sig[-1] の改変だけでは ``base64.urlsafe_b64decode`` が同一バイト列を
    復元するケース (約 6.25%) が存在し flaky になっていた。
    sig の中央バイトを改変することで decode 後のバイト列が必ず変化することを
    保証する (HMAC verify は constant-time compare で確実に失敗する)。
    """
    cursor = encode_cursor(CursorState(offset=1))
    payload, sig = cursor.split(".")
    assert len(sig) >= 2, "signature too short"
    mid = len(sig) // 2
    # 中央文字を「他の base64url 文字」に確実に置換する。
    replacement = "A" if sig[mid] != "A" else "B"
    tampered_sig = sig[:mid] + replacement + sig[mid + 1 :]
    assert tampered_sig != sig
    with pytest.raises(InvalidCursor):
        decode_cursor(f"{payload}.{tampered_sig}")


def test_tampered_payload_rejected() -> None:
    """payload を 1 文字変えても signature 不一致で reject される。

    R2-M-3: 末尾パディングビットを避け中央文字を改変することで decode 後の
    バイト列差を保証する。
    """
    cursor = encode_cursor(CursorState(offset=1))
    payload, sig = cursor.split(".")
    assert len(payload) >= 2
    mid = len(payload) // 2
    replacement = "A" if payload[mid] != "A" else "B"
    tampered_payload = payload[:mid] + replacement + payload[mid + 1 :]
    assert tampered_payload != payload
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
