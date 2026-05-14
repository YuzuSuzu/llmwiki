"""Sha256SessionTokenGenerator の単体テスト (T07 Phase 9a)。"""

from __future__ import annotations

import hashlib

import pytest

from feature_locator.domain.services.auth_service import Sha256SessionTokenGenerator


def test_generate_returns_distinct_values() -> None:
    """連続発行で session_id / token / csrf が重複しないこと。"""
    gen = Sha256SessionTokenGenerator()
    a = gen.generate()
    b = gen.generate()
    assert a.session_id != b.session_id
    assert a.token != b.token
    assert a.csrf_token != b.csrf_token


def test_token_hash_matches_sha256_hex() -> None:
    """token_hash は sha256 hex (lowercase) と一致する。"""
    gen = Sha256SessionTokenGenerator()
    t = gen.generate()
    assert t.token_hash == hashlib.sha256(t.token.encode("utf-8")).hexdigest()
    assert t.csrf_token_hash == hashlib.sha256(t.csrf_token.encode("utf-8")).hexdigest()
    assert len(t.token_hash) == 64
    assert t.token_hash == t.token_hash.lower()


def test_hash_token_is_deterministic() -> None:
    """同じ入力に対して hash_token は同じ出力を返す。"""
    gen = Sha256SessionTokenGenerator()
    a = gen.hash_token("abc123")
    b = gen.hash_token("abc123")
    assert a == b


def test_hash_token_rejects_empty() -> None:
    """空文字列の hash_token は ValueError。"""
    gen = Sha256SessionTokenGenerator()
    with pytest.raises(ValueError):
        gen.hash_token("")


def test_generated_token_has_reasonable_length() -> None:
    """url_safe Base64 で 32 バイト ≒ 43 文字以上のはず。"""
    gen = Sha256SessionTokenGenerator()
    t = gen.generate()
    assert len(t.token) >= 32
    assert len(t.session_id) >= 32
    assert len(t.csrf_token) >= 32
