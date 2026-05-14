"""Argon2PasswordHasher の単体テスト (T07 Phase 9a)。"""

from __future__ import annotations

import pytest

from feature_locator.domain.services.auth_service import Argon2PasswordHasher


@pytest.fixture
def hasher() -> Argon2PasswordHasher:
    """テスト軽量化のため低 cost パラメータで構成。"""
    return Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)


def test_hash_and_verify_roundtrip(hasher: Argon2PasswordHasher) -> None:
    """hash() → verify() が成功する。"""
    pw = "S0me-strong-pw"
    h = hasher.hash(pw)
    assert h.startswith("$argon2id$")
    assert hasher.verify(pw, h) is True


def test_verify_rejects_wrong_password(hasher: Argon2PasswordHasher) -> None:
    """異なるパスワードは False。"""
    h = hasher.hash("correct horse battery staple")
    assert hasher.verify("wrong", h) is False


def test_verify_rejects_empty_inputs(hasher: Argon2PasswordHasher) -> None:
    """空入力は False を返す (例外を投げない)。"""
    h = hasher.hash("pw")
    assert hasher.verify("", h) is False
    assert hasher.verify("pw", "") is False


def test_verify_invalid_hash_returns_false(hasher: Argon2PasswordHasher) -> None:
    """不正な hash 文字列でも例外を投げず False。"""
    assert hasher.verify("anything", "not-a-real-hash") is False


def test_needs_rehash_false_for_same_params(hasher: Argon2PasswordHasher) -> None:
    """同じパラメータで作った hash は再 hash 不要。"""
    h = hasher.hash("pw")
    assert hasher.needs_rehash(h) is False


def test_needs_rehash_true_when_params_change() -> None:
    """より強いパラメータの hasher は古い hash を再 hash 対象と判定する。"""
    weak = Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)
    strong = Argon2PasswordHasher(time_cost=3, memory_cost_kib=64 * 1024, parallelism=2)
    old_hash = weak.hash("pw")
    assert strong.needs_rehash(old_hash) is True


def test_hash_empty_password_raises(hasher: Argon2PasswordHasher) -> None:
    """空文字列パスワードは禁止 (ValueError)。"""
    with pytest.raises(ValueError):
        hasher.hash("")
