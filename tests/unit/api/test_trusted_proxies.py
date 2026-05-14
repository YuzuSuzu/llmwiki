"""``FL_TRUSTED_PROXIES`` 経由の X-Forwarded-For パーステスト (R2-m-1 / NFR-S-17)。

``_resolve_client_ip`` は信頼境界 (``request.client.host`` が
``FL_TRUSTED_PROXIES`` に登録されている場合のみ) XFF を採用する。
攻撃者が任意プロキシから XFF を偽装しても rate limit がバイパスされない
仕様を担保する。
"""

from __future__ import annotations

from typing import cast

import pytest
from starlette.datastructures import Headers
from starlette.requests import Request

from feature_locator.api.middleware.rate_limit_middleware import _resolve_client_ip


def _make_request(
    *, client_host: str, xff: str | None = None
) -> Request:
    """``Request`` の最小モックを ASGI scope から組み立てる。"""
    headers: list[tuple[bytes, bytes]] = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("ascii")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
        "client": (client_host, 0),
    }
    request = Request(scope=cast(dict, scope))
    # Starlette は scope から ``Headers`` を遅延構築するため明示的にも検証
    assert isinstance(request.headers, Headers)
    return request


class TestResolveClientIp:
    """rate limit 用 IP 解決の挙動。"""

    def test_no_xff_uses_client_host(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """XFF 無しなら ``request.client.host`` を採用。"""
        monkeypatch.delenv("FL_TRUSTED_PROXIES", raising=False)
        request = _make_request(client_host="1.2.3.4")
        assert _resolve_client_ip(request) == "1.2.3.4"

    def test_xff_ignored_when_no_trusted_proxies(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``FL_TRUSTED_PROXIES`` 未設定なら XFF を無視 (安全側)。"""
        monkeypatch.delenv("FL_TRUSTED_PROXIES", raising=False)
        request = _make_request(client_host="1.2.3.4", xff="9.9.9.9")
        assert _resolve_client_ip(request) == "1.2.3.4"

    def test_xff_adopted_when_client_is_trusted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """信頼プロキシ経由の場合のみ XFF 左端 IP を採用。"""
        monkeypatch.setenv("FL_TRUSTED_PROXIES", "10.0.0.1,10.0.0.2")
        request = _make_request(
            client_host="10.0.0.1", xff="203.0.113.5, 10.0.0.1"
        )
        assert _resolve_client_ip(request) == "203.0.113.5"

    def test_xff_ignored_when_client_not_in_trusted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """信頼境界外からの XFF はバイパスを許さない (偽装防御)。"""
        monkeypatch.setenv("FL_TRUSTED_PROXIES", "10.0.0.1")
        request = _make_request(client_host="9.9.9.9", xff="1.2.3.4")
        assert _resolve_client_ip(request) == "9.9.9.9"

    def test_xff_with_whitespace_trimmed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """XFF 左端の余分な空白は trim される。"""
        monkeypatch.setenv("FL_TRUSTED_PROXIES", "10.0.0.1")
        request = _make_request(
            client_host="10.0.0.1", xff="  198.51.100.7  , 10.0.0.1"
        )
        assert _resolve_client_ip(request) == "198.51.100.7"

    def test_empty_trusted_proxies_string_acts_as_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """空文字列 env は ``frozenset()`` 扱いで XFF を採用しない。"""
        monkeypatch.setenv("FL_TRUSTED_PROXIES", "")
        request = _make_request(client_host="1.2.3.4", xff="9.9.9.9")
        assert _resolve_client_ip(request) == "1.2.3.4"

    def test_fallback_when_client_host_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``request.client`` 無しでも 0.0.0.0 fallback で例外なく解決する。"""
        monkeypatch.delenv("FL_TRUSTED_PROXIES", raising=False)
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "client": None,
        }
        request = Request(scope=cast(dict, scope))
        assert _resolve_client_ip(request) == "0.0.0.0"  # noqa: S104
