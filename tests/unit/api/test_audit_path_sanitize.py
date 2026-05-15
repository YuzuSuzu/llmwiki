"""``audit_middleware._sanitize_audit_path`` の単体テスト (H-5 / NFR-S-13)。

クエリ文字列を allowlist で sanitize し、機密 token / session_id /
OAuth code 等が ``audit_log.metadata.path`` に残らないことを検証する。
"""

from __future__ import annotations

import pytest

from feature_locator.api.middleware.audit_middleware import (
    _AUDIT_PATH_ALLOWED_QUERY_KEYS,
    _sanitize_audit_path,
)


class TestSanitizeAuditPath:
    """allowlist 駆動のクエリ sanitize。"""

    def test_no_query_returns_path_as_is(self) -> None:
        assert _sanitize_audit_path("/search-feature") == "/search-feature"

    def test_drops_disallowed_keys(self) -> None:
        """``token`` / ``session_id`` 等は除去される。"""
        sanitized = _sanitize_audit_path("/auth/callback?token=abc123&session_id=sess_xyz")
        assert sanitized == "/auth/callback"
        assert "token" not in sanitized
        assert "session_id" not in sanitized

    def test_keeps_allowed_keys(self) -> None:
        """``page`` / ``q`` 等の運用キーは保持される。"""
        sanitized = _sanitize_audit_path("/search-feature?q=login&page=2")
        # 順序は入力順を維持
        assert sanitized == "/search-feature?q=login&page=2"

    def test_mixed_keys_only_keeps_allowlist(self) -> None:
        sanitized = _sanitize_audit_path(
            "/search-feature?q=login&token=secret&page=2&code=oauth_code"
        )
        assert "token" not in sanitized
        assert "code=" not in sanitized
        assert "q=login" in sanitized
        assert "page=2" in sanitized

    def test_drops_fragment(self) -> None:
        """``#`` 以降は常に除去 (機密 anchor がある場合の防御)。"""
        sanitized = _sanitize_audit_path("/wiki/feature/42#access_token=xyz")
        assert sanitized == "/wiki/feature/42"
        assert "access_token" not in sanitized

    def test_drops_fragment_with_query(self) -> None:
        sanitized = _sanitize_audit_path("/wiki/feature/42?q=login&page=1#token=abc")
        assert "#" not in sanitized
        assert "token" not in sanitized
        assert sanitized == "/wiki/feature/42?q=login&page=1"

    def test_bare_query_key_is_dropped(self) -> None:
        """``?foo`` 単独はキー値なしで破棄。"""
        sanitized = _sanitize_audit_path("/search-feature?foo")
        assert sanitized == "/search-feature"

    def test_truncates_extremely_long_path(self) -> None:
        """異常入力の DoS 抑止: 上限長で切り詰める。"""
        long_path = "/" + ("a" * 5000)
        sanitized = _sanitize_audit_path(long_path)
        # 上限は実装内定数 (512); ここでは「短く切り詰まる」ことのみ確認
        assert len(sanitized) < len(long_path)
        assert sanitized.startswith("/aaa")


@pytest.mark.parametrize("key", sorted(_AUDIT_PATH_ALLOWED_QUERY_KEYS))
def test_allowed_keys_survive(key: str) -> None:
    """allowlist 各キーが単独で残ること (回帰防止)。"""
    sanitized = _sanitize_audit_path(f"/x?{key}=v")
    assert sanitized == f"/x?{key}=v"
