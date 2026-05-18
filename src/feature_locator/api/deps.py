"""FastAPI 依存性注入ヘルパ (T12 Phase 6)。

``application`` 層サービスの DI と、認証済セッション取得のための ``Depends``
を提供する。``request.state`` 経由で middleware が attach した値を読み出す。

ユーザ側 (ハンドラ) は本ファイルの ``get_*`` だけを参照すること。
具象 ``db.raw`` への参照は一切行わない (import-linter 契約)。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, Request

from feature_locator.api.rate_limit import RateLimiter
from feature_locator.api.schemas.errors import Unauthorized

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from feature_locator.application.acl_service import AclServices
    from feature_locator.application.admin.auth_services import AuthServices
    from feature_locator.application.admin.user_admin_service import UserAdminService
    from feature_locator.application.audit_service import AuditServices
    from feature_locator.application.impact_service import ImpactAnalysisService
    from feature_locator.application.llm.ask_service import AskServices
    from feature_locator.application.search.search_service import SearchService
    from feature_locator.domain.services.auth_service import VerifiedSession


@dataclass(frozen=True)
class AppContainer:
    """API 全体で共有する DI コンテナ。

    ``api.app.create_app`` がインスタンス化し、``app.state.container``
    に格納する。各 ``get_*`` は ``request.app.state.container`` から取得する。

    T24-M:
        ``app_engine`` / ``audit_engine`` を保持して、各サービスが個別に
        ``create_app_engine`` を呼ばないようにする (1 DB あたり 1 Engine)。
        ``audit_log`` は ``files`` 等と同じ DB に存在するが、writer 単一化
        のために ``busy_timeout=30s`` の専用 engine を用意する (FD-M2)。
    """

    auth_services: AuthServices
    acl_services: AclServices
    audit_services: AuditServices
    user_admin_service: UserAdminService
    impact_service: ImpactAnalysisService
    search_service: SearchService
    rate_limiter: RateLimiter
    db_path: str
    #: T14 Phase 8 LLM 連携。external モードでは ``ask_service.mode`` を
    #: 見てハンドラが 503 (not_available) を返す。None なら /ask は 503。
    ask_services: AskServices | None = None
    #: T24-M: AppContainer が保持する共有 ``Engine`` (アプリ用、busy_timeout=5s)。
    #: 既存テストとの互換のため Optional。``_build_container`` 経由で生成された
    #: 場合は常に non-None。
    app_engine: Engine | None = None
    #: T24-M: audit_log 専用 ``Engine`` (busy_timeout=30s、writer 単一化用)。
    audit_engine: Engine | None = None
    #: T24-AG: NTFS ACL ベース可視性 filter を強制するか。
    #: ``False`` (既定) なら ``ensure_visible_file_ids`` が常に ``None``
    #: (全件可視) を返す。``config.auth.acl_enforce: true`` で本来の SID
    #: ベース ACL filter を有効化する (production 推奨)。
    acl_enforce: bool = False


def get_container(request: Request) -> AppContainer:
    """``request.app.state.container`` から DI コンテナを取得。"""
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise RuntimeError("AppContainer is not initialized on app.state")
    return container


def get_auth_services(
    container: AppContainer = Depends(get_container),
) -> AuthServices:
    """``AuthServices`` を返す。"""
    return container.auth_services


def get_acl_services(
    container: AppContainer = Depends(get_container),
) -> AclServices:
    """``AclServices`` を返す。"""
    return container.acl_services


def get_audit_services(
    container: AppContainer = Depends(get_container),
) -> AuditServices:
    """``AuditServices`` を返す。"""
    return container.audit_services


def get_user_admin_service(
    container: AppContainer = Depends(get_container),
) -> UserAdminService:
    """``UserAdminService`` を返す。"""
    return container.user_admin_service


def get_impact_service(
    container: AppContainer = Depends(get_container),
) -> ImpactAnalysisService:
    """``ImpactAnalysisService`` を返す。"""
    return container.impact_service


def get_search_service(
    container: AppContainer = Depends(get_container),
) -> SearchService:
    """``SearchService`` を返す。"""
    return container.search_service


def get_ask_services(
    container: AppContainer = Depends(get_container),
) -> AskServices | None:
    """``AskServices`` を返す (未設定なら ``None``、T14 Phase 8)。"""
    return container.ask_services


def get_rate_limiter(
    container: AppContainer = Depends(get_container),
) -> RateLimiter:
    """``RateLimiter`` を返す。"""
    return container.rate_limiter


def get_verified_session(request: Request) -> VerifiedSession:
    """auth_middleware が attach した ``VerifiedSession`` を取得する。

    Raises:
        Unauthorized: middleware が認証情報を attach していない場合。
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise Unauthorized("session is required")
    return session


def require_admin(request: Request) -> VerifiedSession:
    """admin ロール必須。"""
    from feature_locator.api.schemas.errors import AccessDenied

    session = get_verified_session(request)
    if not session.user.is_admin:
        raise AccessDenied("admin role required")
    return session


def require_audit_role(request: Request) -> VerifiedSession:
    """admin OR audit_viewer ロール必須 (T22-B R2-N-3)。

    監査ログ閲覧専用の認可ガード。admin から audit_log 閲覧権限を切り出し、
    第三者監査担当 (CISO 室メンバ等) が admin 権限なしで監査ログを参照できる
    ようにする。書込操作 (purge / user-add 等) は ``require_admin`` を使うこと。

    Raises:
        AccessDenied: ``user.is_admin`` が False かつ ``role != AUDIT_VIEWER``。
    """
    from feature_locator.api.schemas.errors import AccessDenied

    session = get_verified_session(request)
    if not session.user.can_view_audit:
        raise AccessDenied("audit role required")
    return session


def require_step_up(request: Request) -> VerifiedSession:
    """admin + step-up MFA 完了必須 (NFR-S-05)。"""
    from feature_locator.api.schemas.errors import AccessDenied

    session = require_admin(request)
    if session.session.step_up_verified_at is None:
        raise AccessDenied("step-up MFA verification required")
    return session


def require_step_up_for_audit(request: Request) -> VerifiedSession:
    """admin OR audit_viewer + step-up MFA 完了必須 (T22-B R2-N-3)。

    監査ログ閲覧 API 専用の合成依存。``require_audit_role`` で audit 権限を
    判定したうえで、step-up MFA (TOTP 再認証) が完了していることを要求する。
    audit_viewer ロールも TOTP secret を保持する前提 (CLI で TOTP 必須化される)。
    """
    from feature_locator.api.schemas.errors import AccessDenied

    session = require_audit_role(request)
    if session.session.step_up_verified_at is None:
        raise AccessDenied("step-up MFA verification required")
    return session


__all__ = [
    "AppContainer",
    "get_acl_services",
    "get_ask_services",
    "get_audit_services",
    "get_auth_services",
    "get_container",
    "get_impact_service",
    "get_rate_limiter",
    "get_search_service",
    "get_user_admin_service",
    "get_verified_session",
    "require_admin",
    "require_audit_role",
    "require_step_up",
    "require_step_up_for_audit",
]
