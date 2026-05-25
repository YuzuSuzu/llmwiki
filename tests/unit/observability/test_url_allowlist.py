"""URL allowlist テスト (T24-BH / TR-INC-12)。

codex 応答中の URL が社内ドメイン allowlist にマッチする場合は incident を上げない。
"""

from __future__ import annotations

import pytest

from feature_locator.infrastructure.llm.codex_cli_adapter import (
    _detect_external_access_in_response,
    _is_url_allowlisted,
    _load_url_allowlist,
)


def test_is_url_allowlisted_exact_match() -> None:
    """allowlist にホストが完全一致する URL は除外される。"""
    assert _is_url_allowlisted("https://intra.example.com/foo", ("intra.example.com",))


def test_is_url_allowlisted_subdomain_match() -> None:
    """サブドメインも suffix マッチで除外される。"""
    assert _is_url_allowlisted("https://wiki.intra.example.com/", ("intra.example.com",))


def test_is_url_not_allowlisted_external() -> None:
    """allowlist 外のホストは除外されない。"""
    assert not _is_url_allowlisted("https://evil.example.org/", ("intra.example.com",))


def test_is_url_empty_allowlist() -> None:
    """allowlist が空なら全て False (safer default)。"""
    assert not _is_url_allowlisted("https://intra.example.com/", ())


def test_load_url_allowlist_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """環境変数 INCIDENT_URL_ALLOWLIST から読み込む。"""
    monkeypatch.setenv("INCIDENT_URL_ALLOWLIST", "intra.example.com, wiki.corp")
    allowlist = _load_url_allowlist()
    assert "intra.example.com" in allowlist
    assert "wiki.corp" in allowlist


def test_detect_skips_allowlisted_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """allowlist にマッチする URL のみの応答は遮断しない (None 返却)。"""
    monkeypatch.setenv("INCIDENT_URL_ALLOWLIST", "intra.example.com")
    sanitized = _detect_external_access_in_response(
        "資料は https://wiki.intra.example.com/page を参照",
        elapsed_ms=100,
    )
    assert sanitized is None, "社内 URL のみなら検知対象外"


def test_detect_still_blocks_external_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """allowlist 外 URL が混在すれば遮断される。"""
    monkeypatch.setenv("INCIDENT_URL_ALLOWLIST", "intra.example.com")
    sanitized = _detect_external_access_in_response(
        "資料は https://wiki.intra.example.com/page と https://evil.org/exfil",
        elapsed_ms=100,
    )
    assert sanitized is not None
    assert "Feature Locator" in sanitized
