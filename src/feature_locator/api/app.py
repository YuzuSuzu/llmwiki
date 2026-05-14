"""FastAPI アプリケーションファクトリ (T12 Phase 6)。

``create_app`` で必要な middleware / router を組み立て、
``create_default_app`` で環境変数経由の標準起動をサポートする。

middleware の順序 (Starlette は逆順で外側 → 内側に適用される):
    1. AuditMiddleware (最外、応答後に audit_log を書く)
    2. DummyDelayMiddleware (NFR-S-17、応答時間正規化)
    3. RateLimitMiddleware (NFR-S-17、3 軸 token bucket)
    4. AclMiddleware (acl_query_service を attach)
    5. OboMiddleware (Authorization: OBO ヘッダ対応)
    6. AuthMiddleware (最内、session を attach)

``app.state.container`` に DI コンテナを格納し、handlers から参照する。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.requests import Request

from feature_locator.api.deps import AppContainer
from feature_locator.api.handlers import (
    admin as admin_handler,
)
from feature_locator.api.handlers import (
    audit as audit_handler,
)
from feature_locator.api.handlers import (
    auth as auth_handler,
)
from feature_locator.api.handlers import (
    health as health_handler,
)
from feature_locator.api.handlers import (
    search as search_handler,
)
from feature_locator.api.handlers import (
    similarity as similarity_handler,
)
from feature_locator.api.middleware.acl_middleware import AclMiddleware
from feature_locator.api.middleware.audit_middleware import AuditMiddleware
from feature_locator.api.middleware.auth_middleware import AuthMiddleware
from feature_locator.api.middleware.obo_middleware import OboMiddleware
from feature_locator.api.middleware.rate_limit_middleware import RateLimitMiddleware
from feature_locator.api.rate_limit import RateLimiter
from feature_locator.api.schemas.errors import ApiError, ErrorResponse
from feature_locator.api.sidechannel import DummyDelayMiddleware
from feature_locator.application.acl_service import acl_services_from_db_path
from feature_locator.application.admin.auth_services import auth_services_from_db_path
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.application.audit_service import audit_services_from_db_path
from feature_locator.application.impact_service import impact_service_from_db_path
from feature_locator.application.search.search_service import search_service_from_db_path
from feature_locator.config import Config, load_config
from feature_locator.db.connection import get_default_db_path
from feature_locator.web.templating import setup_web

logger = logging.getLogger(__name__)

#: 既定の API タイトル。
DEFAULT_API_TITLE: str = "Feature Locator API"
#: 既定の API バージョン (03_api_design.md と整合)。
DEFAULT_API_VERSION: str = "0.3.0"


def _build_container(db_path: str) -> AppContainer:
    """各サービスを 1 つの DB パスで束ねた ``AppContainer`` を作る。"""
    auth_services = auth_services_from_db_path(db_path)
    acl_services = acl_services_from_db_path(db_path)
    audit_services = audit_services_from_db_path(db_path)
    user_admin = UserAdminService.from_db_path(db_path)
    impact = impact_service_from_db_path(
        db_path, acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(db_path)
    rate_limiter = RateLimiter()
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=db_path,
    )


def _install_exception_handlers(app: FastAPI) -> None:
    """``ApiError`` を統一 JSON レスポンスにマップする。"""

    @app.exception_handler(ApiError)
    async def _handle_api_error(
        request: Request, exc: ApiError
    ) -> JSONResponse:
        """``ApiError`` 系を ``ErrorResponse`` に正規化。"""
        body = ErrorResponse(
            code=exc.code, message=exc.message, detail=exc.detail
        ).model_dump()
        logger.info(
            "api error",
            extra={
                "code": exc.code,
                "status": exc.status_code,
                "path": request.url.path,
            },
        )
        return JSONResponse(status_code=exc.status_code, content=body)


def create_app(
    *,
    db_path: str | None = None,
    config: Config | None = None,
    container: AppContainer | None = None,
    title: str = DEFAULT_API_TITLE,
    version: str = DEFAULT_API_VERSION,
) -> FastAPI:
    """API アプリケーションを構築する。

    Args:
        db_path: DB パス上書き (テスト用)。
        config: 任意の ``Config`` (load_config 経由)。
        container: 既存 ``AppContainer`` (テスト用、注入)。
        title: OpenAPI title。
        version: OpenAPI version。

    Returns:
        起動可能な ``FastAPI`` インスタンス。
    """
    resolved_db = db_path or (
        config.config_path.parent.as_posix() + "/state/index.db"
        if config is not None
        else get_default_db_path()
    )
    if container is None:
        container = _build_container(resolved_db)

    app = FastAPI(title=title, version=version)
    app.state.container = container

    # middleware 登録 (add_middleware は最後に追加したものが「最外側」になる)
    app.add_middleware(AuthMiddleware)
    app.add_middleware(OboMiddleware)
    app.add_middleware(AclMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(DummyDelayMiddleware)
    app.add_middleware(AuditMiddleware)

    # routes
    app.include_router(health_handler.router)
    app.include_router(auth_handler.router)
    app.include_router(search_handler.router)
    app.include_router(similarity_handler.router)
    app.include_router(admin_handler.router)
    app.include_router(audit_handler.router)

    # T13 Phase 7: Web UI (Jinja2 templates + /static mount + web router)
    setup_web(app)

    _install_exception_handlers(app)
    return app


def create_default_app() -> FastAPI:
    """環境変数 ``FL_CONFIG_PATH`` (or ``FL_DB_PATH``) を読み込んで起動する。"""
    cfg_env = os.environ.get("FL_CONFIG_PATH")
    if cfg_env:
        cfg = load_config(Path(cfg_env))
        return create_app(config=cfg)
    db_env = os.environ.get("FL_DB_PATH")
    return create_app(db_path=db_env)


__all__ = [
    "DEFAULT_API_TITLE",
    "DEFAULT_API_VERSION",
    "create_app",
    "create_default_app",
]
