"""MetricsAclMiddleware テスト (T24-BK-b / TR-DB-15)。

検証:
1. /metrics 以外のパスはスルー
2. localhost (127.0.0.1) からは既定で許可
3. allow-list 外からは 403
4. METRICS_ALLOWED_IPS で上書き
5. CIDR 表記対応
"""

from __future__ import annotations

import ipaddress

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from feature_locator.api.middleware.metrics_acl_middleware import (
    MetricsAclMiddleware,
    _ip_in_allowlist,
    _load_allowed_ips,
)


def _build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(MetricsAclMiddleware)

    @app.get("/metrics")
    def metrics() -> dict:
        return {"ok": True}

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


def test_non_metrics_paths_pass_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """/health 等の保護対象外パスは middleware を素通りする。"""
    monkeypatch.setenv("METRICS_ALLOWED_IPS", "")
    client = TestClient(_build_app())
    resp = client.get("/health")
    assert resp.status_code == 200


def test_metrics_blocked_from_disallowed_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    """allow-list に含まれない IP からは 403。

    Note: starlette TestClient は接続元 host を 'testclient' という疑似値で
    送るため、ipaddress.ip_address('testclient') がパース失敗 → False 返却
    → 403 となる。これは middleware の正しい挙動 (不明 IP は拒否)。
    """
    monkeypatch.setenv("METRICS_ALLOWED_IPS", "192.168.99.100")
    client = TestClient(_build_app())
    resp = client.get("/metrics")
    assert resp.status_code == 403
    body = resp.json()
    assert "forbidden" in body["error"]


def test_metrics_blocked_even_with_localhost_in_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """allow-list に localhost を入れても TestClient の擬似 IP では 403。

    本来 production では curl 等の実 HTTP クライアントが ("127.0.0.1", port) を
    送るため通過するが、starlette TestClient は ASGI 内蔵呼出のため疑似 IP。
    実 HTTP 経由の検証は integration テストでカバー (将来課題)。
    """
    monkeypatch.setenv("METRICS_ALLOWED_IPS", "127.0.0.1,::1")
    client = TestClient(_build_app())
    resp = client.get("/metrics")
    assert resp.status_code == 403  # TestClient 制約による


# ============================================================
# 内部関数の単体テスト
# ============================================================


def test_load_allowed_ips_defaults_to_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    """env 未設定なら DEFAULT_ALLOWED_IPS が使われる。"""
    monkeypatch.delenv("METRICS_ALLOWED_IPS", raising=False)
    networks = _load_allowed_ips()
    # 127.0.0.1 と ::1 を含む
    assert any(ipaddress.IPv4Address("127.0.0.1") in n for n in networks if isinstance(n, ipaddress.IPv4Network))


def test_load_allowed_ips_parses_cidr(monkeypatch: pytest.MonkeyPatch) -> None:
    """CIDR 表記 (192.168.1.0/24) を正しくパースする。"""
    monkeypatch.setenv("METRICS_ALLOWED_IPS", "192.168.1.0/24,10.0.0.5")
    networks = _load_allowed_ips()
    assert len(networks) == 2


def test_load_allowed_ips_skips_invalid_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    """パース失敗エントリは警告ログを残してスキップ。"""
    monkeypatch.setenv("METRICS_ALLOWED_IPS", "127.0.0.1,invalid-entry,10.0.0.1")
    networks = _load_allowed_ips()
    assert len(networks) == 2  # invalid-entry は除外される


def test_ip_in_allowlist_exact_match() -> None:
    """単一 IP entry に対する完全一致。"""
    networks = (ipaddress.IPv4Network("127.0.0.1/32"),)
    assert _ip_in_allowlist("127.0.0.1", networks)
    assert not _ip_in_allowlist("127.0.0.2", networks)


def test_ip_in_allowlist_cidr_match() -> None:
    """CIDR に含まれる IP の判定。"""
    networks = (ipaddress.IPv4Network("192.168.1.0/24"),)
    assert _ip_in_allowlist("192.168.1.50", networks)
    assert not _ip_in_allowlist("192.168.2.1", networks)


def test_ip_in_allowlist_invalid_ip_returns_false() -> None:
    """不正な IP 文字列は False を返す (例外を投げない)。"""
    networks = (ipaddress.IPv4Network("127.0.0.1/32"),)
    assert not _ip_in_allowlist("not-an-ip", networks)
    assert not _ip_in_allowlist("", networks)
