"""Prometheus /metrics エンドポイント (T24-BJ / TR-DB-8)。

管理者向け監視ダッシュボード (Grafana) のデータ源。Prometheus サーバが
scrape する。詳細は ``doc/runbooks/observability_dashboard.md`` 参照。

セキュリティ注記:
    本エンドポイントは ACL 情報・ファイル数・disk 容量を返す。**管理者 / 監視
    システム以外からアクセスさせない** ため、本エンドポイントは Web UI とは
    別経路 (内部 LAN / VPN / IP allow-list) でのみ到達可能にする運用を推奨する。
    認証は middleware で別途付与する想定。

参照:
    ``feature_locator.observability.metrics``
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from feature_locator.observability.metrics import collect_all, render_latest

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
def metrics_endpoint() -> Response:
    """Prometheus exposition format で全メトリクスを返す。

    リクエスト時にオンデマンド集計 (内部 TTL 60 秒キャッシュあり)。
    """
    collect_all()
    payload, content_type = render_latest()
    return Response(content=payload, media_type=content_type)


__all__ = ["router"]
