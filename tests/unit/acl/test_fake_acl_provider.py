"""FakeAclProvider 単体テスト (T15 Phase 9b)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.infrastructure.acl.fake_acl_provider import (
    FakeAclProvider,
    FakeSidReuseDetector,
)


def test_grant_then_get_effective_rights_allows() -> None:
    """grant した (path, sid) は can_read=True。"""
    provider = FakeAclProvider()
    p = Path("/tmp/a.txt")
    provider.grant(p, "S-1-5-21-1")

    rights = provider.get_effective_rights(p, "S-1-5-21-1")
    assert rights.can_read is True
    assert rights.sid == "S-1-5-21-1"


def test_deny_overrides_allow() -> None:
    """deny ACE は allow を上書きする (Windows ACL 評価順)。"""
    provider = FakeAclProvider()
    p = Path("/tmp/b.txt")
    provider.grant(p, "S-1-5-21-2")
    provider.deny(p, "S-1-5-21-2")

    rights = provider.get_effective_rights(p, "S-1-5-21-2")
    assert rights.can_read is False


def test_unknown_path_raises_filenotfound() -> None:
    """登録されていないパスは FileNotFoundError。"""
    provider = FakeAclProvider()
    provider.grant(Path("/tmp/x.txt"), "S-1-5-21-3")  # 別パス
    with pytest.raises(FileNotFoundError):
        provider.get_effective_rights(Path("/tmp/y.txt"), "S-1-5-21-3")


def test_sd_hash_is_deterministic() -> None:
    """同じ ACL 状態なら SD hash は一致 (drift 検出の前提)。"""
    p = Path("/tmp/c.txt")
    a = FakeAclProvider()
    a.grant(p, "S-1-5-21-1")
    a.grant(p, "S-1-5-21-2")
    b = FakeAclProvider()
    b.grant(p, "S-1-5-21-2")
    b.grant(p, "S-1-5-21-1")  # 順序違い
    assert a.get_security_descriptor_hash(p) == b.get_security_descriptor_hash(p)


def test_sd_hash_changes_on_revoke() -> None:
    """ACL 変更で hash も変わる。"""
    p = Path("/tmp/d.txt")
    provider = FakeAclProvider()
    provider.grant(p, "S-1-5-21-1")
    before = provider.get_security_descriptor_hash(p)
    provider.revoke(p, "S-1-5-21-1")
    after = provider.get_security_descriptor_hash(p)
    assert before != after


def test_enumerate_aces_yields_both_allow_and_deny() -> None:
    """allow + deny を両方列挙する。"""
    provider = FakeAclProvider()
    p = Path("/tmp/e.txt")
    provider.grant(p, "S-1-5-21-1")
    provider.deny(p, "S-1-5-21-2")

    aces = list(provider.enumerate_aces(p))
    assert {(a.sid, a.perm) for a in aces} == {
        ("S-1-5-21-1", "allow"),
        ("S-1-5-21-2", "deny"),
    }
    assert all(a.source == "ntfs" for a in aces)


def test_sid_reuse_detector() -> None:
    """``mark_reused`` で再利用判定が True。"""
    detector = FakeSidReuseDetector()
    assert detector.is_reused("S-1-5-21-1") is False
    detector.mark_reused("S-1-5-21-1")
    assert detector.is_reused("S-1-5-21-1") is True
