"""``/metrics`` エンドポイントを IP allow-list で保護する middleware (T24-BK-b / TR-DB-15)。

``observability_dashboard.md`` §5 で「Prometheus サーバからのみアクセス可能にする」
ことを必須としているが、ネットワーク層 (Windows Defender Firewall) だけに依存すると
誤設定で全公開になりかねない。本 middleware はアプリ層でも IP 検査を行い、
**多層防御** を実現する。

設計判断:

- 環境変数 ``METRICS_ALLOWED_IPS`` をカンマ区切りで受け取る (例: ``127.0.0.1,192.168.1.50``)
- 環境変数未設定なら **localhost (127.0.0.1 / ::1) のみ許可** (safer default)
- ``X-Forwarded-For`` は **信頼しない** (送信元 IP のみで判定、reverse proxy 環境では
  proxy IP を allow-list に入れる必要がある — ``trusted_proxies`` middleware と統合は将来課題)
- allow-list 外からのアクセスは ``403 Forbidden`` + audit_log に記録

参照:
- ``doc/runbooks/observability_dashboard.md`` §5 セキュリティ
- ``src/feature_locator/api/handlers/metrics.py``
"""

from __future__ import annotations

import ipaddress
import logging
import os
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)


#: 環境変数で上書きされなかった場合の安全側既定 (localhost のみ)。
DEFAULT_ALLOWED_IPS: tuple[str, ...] = ("127.0.0.1", "::1")

#: 保護対象パス (前方一致)。
_PROTECTED_PATHS: tuple[str, ...] = ("/metrics",)


def _load_allowed_ips() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """``METRICS_ALLOWED_IPS`` 環境変数 or 既定から allow-list を組み立てる。

    各エントリは単一 IP (``127.0.0.1``) または CIDR (``192.168.1.0/24``) を受ける。
    パース失敗エントリは logger.warning でスキップ。
    """
    raw = os.getenv("METRICS_ALLOWED_IPS", "").strip()
    entries = [s.strip() for s in raw.split(",") if s.strip()] if raw else list(DEFAULT_ALLOWED_IPS)
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in entries:
        try:
            # 単一 IP は /32 (or /128) として扱う
            if "/" not in entry:
                ip_obj = ipaddress.ip_address(entry)
                if isinstance(ip_obj, ipaddress.IPv4Address):
                    networks.append(ipaddress.IPv4Network(f"{entry}/32"))
                else:
                    networks.append(ipaddress.IPv6Network(f"{entry}/128"))
            else:
                networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning(
                "metrics_acl: invalid allow-list entry, skipped",
                extra={"entry": entry},
            )
    return tuple(networks)


def _is_protected_path(path: str) -> bool:
    """保護対象パスかを判定 (前方一致)。"""
    return any(path == p or path.startswith(p + "/") for p in _PROTECTED_PATHS)


def _client_ip(request: Request) -> str | None:
    """``request.client.host`` を返す。X-Forwarded-For は信頼しない (S-Sec)。"""
    if request.client is None:
        return None
    return request.client.host


def _ip_in_allowlist(
    ip_str: str,
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    """IP が allow-list ネットワークのいずれかに含まれるか。"""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(ip in net for net in networks)


class MetricsAclMiddleware(BaseHTTPMiddleware):
    """``/metrics`` アクセス時に送信元 IP を allow-list で検査する middleware。

    auth_middleware より先に登録すれば、認証なしの ``/metrics`` でも IP 制限を
    強制できる (Prometheus は通常 token 認証を扱わないため、IP 制限が主防御線)。
    """

    def __init__(self, app: Callable[..., Awaitable[Response]]) -> None:
        super().__init__(app)
        self._allowed_networks = _load_allowed_ips()
        logger.info(
            "metrics_acl: middleware initialized",
            extra={
                "event": "metrics_acl.init",
                "allowed_count": len(self._allowed_networks),
                "from_env": bool(os.getenv("METRICS_ALLOWED_IPS")),
            },
        )

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not _is_protected_path(request.url.path):
            return await call_next(request)

        client_ip = _client_ip(request)
        if client_ip is None or not _ip_in_allowlist(client_ip, self._allowed_networks):
            logger.warning(
                "metrics_acl: blocked",
                extra={
                    "event": "metrics_acl.blocked",
                    "client_ip": client_ip or "unknown",
                    "path": request.url.path,
                },
            )
            return JSONResponse(
                status_code=403,
                content={
                    "error": "forbidden",
                    "message": "/metrics is restricted to allow-listed source IPs",
                },
            )

        return await call_next(request)


__all__ = [
    "MetricsAclMiddleware",
    "DEFAULT_ALLOWED_IPS",
    "_load_allowed_ips",  # テスト用
    "_ip_in_allowlist",   # テスト用
]
