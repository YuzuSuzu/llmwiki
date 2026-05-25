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
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.requests import Request

from feature_locator.api.deps import AppContainer
from feature_locator.api.handlers import (
    admin as admin_handler,
)
from feature_locator.api.handlers import (
    ask as ask_handler,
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
    metrics as metrics_handler,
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
from feature_locator.api.middleware.metrics_acl_middleware import MetricsAclMiddleware
from feature_locator.api.middleware.metrics_timing_middleware import MetricsTimingMiddleware
from feature_locator.api.middleware.obo_middleware import OboMiddleware
from feature_locator.api.middleware.rate_limit_middleware import RateLimitMiddleware
from feature_locator.api.rate_limit import RateLimiter
from feature_locator.api.schemas.errors import ApiError, ErrorResponse
from feature_locator.api.sidechannel import DummyDelayMiddleware
from feature_locator.application.acl_service import build_acl_services
from feature_locator.application.admin.auth_services import build_auth_services
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.application.audit_service import build_audit_services
from feature_locator.application.impact_service import impact_service_from_engine
from feature_locator.application.llm.ask_service import (
    AskServiceConfig,
    AskServices,
    build_ask_services,
)
from feature_locator.application.search.search_service import search_service_from_engine
from feature_locator.config import Config, LlmConfig, load_config
from feature_locator.db.connection import (
    create_app_engine,
    create_audit_engine,
    get_default_db_path,
)
from feature_locator.domain.ports.llm_adapter import LlmAdapter
from feature_locator.infrastructure.llm import (
    AzureOpenAIAdapter,
    DisabledLlmAdapter,
    NullLlmAdapter,
)
from feature_locator.web.templating import setup_web

logger = logging.getLogger(__name__)

#: 既定の API タイトル。
DEFAULT_API_TITLE: str = "Feature Locator API"
#: 既定の API バージョン (03_api_design.md と整合)。
DEFAULT_API_VERSION: str = "0.3.0"


def _build_llm_adapter(llm_cfg: LlmConfig | None) -> LlmAdapter:
    """``LlmConfig`` に従って LlmAdapter 具象を選ぶ。

    - ``external``: ``NullLlmAdapter`` (サーバ側 LLM 呼出禁止、AC-05a)。
    - ``none``: ``DisabledLlmAdapter`` (R1-M-1、``LlmMode.NONE`` 分岐を有効化)。
    - ``embedded``: ``AzureOpenAIAdapter`` (環境変数 API キー必須)。
    - ``codex_cli``: ``CodexCliAdapter`` (T24-AD、``codex exec`` を subprocess
      で起動。OpenAI へ外部送信するため PoC / 非機密データ用途のみ)。
    - ``openai_api``: ``OpenAIApiAdapter`` (T24-BY、OpenAI 公式 API
      ``api.openai.com`` を直接 https 叩く。FL_OPENAI_API_KEY 環境変数必須)。

    Notes:
        各 mode で初期化に失敗した場合 (環境変数未設定 / 実行ファイル不在 等)
        は ``RuntimeError`` を握り潰し ``NullLlmAdapter`` にフォールバック
        する (起動を止めない fail-safe)。
    """
    if llm_cfg is None:
        return NullLlmAdapter()
    if llm_cfg.mode == "none":
        return DisabledLlmAdapter()
    if llm_cfg.mode == "codex_cli":
        try:
            # T24-AD: codex CLI 経由。
            # 遅延 import: 通常運用 (embedded/external) では codex_cli を
            # import せず、subprocess / shutil を読み込まない。
            from feature_locator.infrastructure.llm.codex_cli_adapter import (
                CodexCliAdapter,
            )

            return CodexCliAdapter()
        except RuntimeError as exc:
            logger.warning(
                "codex_cli init failed; falling back to external (Null)",
                extra={"error": str(exc)[:200]},
            )
            return NullLlmAdapter()
    if llm_cfg.mode == "openai_api":
        # T24-BY: OpenAI 公式 API 直叩き。FL_OPENAI_API_KEY が必須。
        # API key 未設定なら fail-fast せず Null にフォールバック (codex_cli
        # mode から切替えたユーザが key 未設定でも起動可能にする)。
        try:
            from feature_locator.infrastructure.llm.openai_api_adapter import (
                OpenAIApiAdapter,
            )

            return OpenAIApiAdapter(
                api_key_env=llm_cfg.openai_api_key_env,
                model=llm_cfg.openai_model,
            )
        except RuntimeError as exc:
            logger.warning(
                "openai_api init failed; falling back to external (Null)",
                extra={"error": str(exc)[:200]},
            )
            return NullLlmAdapter()
    if llm_cfg.mode != "embedded":
        return NullLlmAdapter()
    try:
        return AzureOpenAIAdapter(
            endpoint=llm_cfg.azure_endpoint,
            deployment=llm_cfg.azure_deployment,
            api_key_env=llm_cfg.azure_api_key_env,
        )
    except RuntimeError as exc:
        logger.warning(
            "embedded LLM init failed; falling back to external",
            extra={"error": str(exc)[:200]},
        )
        return NullLlmAdapter()


def _build_ask_services(
    *,
    llm_cfg: LlmConfig | None,
    search_service: Any,
    acl_query_service: Any,
    audit_service: Any,
    acl_enforce: bool = True,
    external_send_disabled: bool = False,
) -> AskServices:
    """``AskServices`` を組み立てる (T14 Phase 8)。

    R1-M-2 / R1-M-7: ``llm_cfg`` が None の場合は ``AskServiceConfig()``
    既定値をそのまま用いる (マジックナンバー / 重複保持を排除)。

    H-2: ``llm_cfg.min_response_latency_sec`` を ``AskServiceConfig`` に
    伝播させ、本番校正用 env (``FL_LLM_MIN_RESPONSE_LATENCY_SEC``) を
    AskService.timing padding まで届ける。

    T24-BW-1: ``external_send_disabled`` を AskService へ伝播し、
    kill-switch を起動できるようにする。
    """
    adapter = _build_llm_adapter(llm_cfg)
    if llm_cfg is None:
        cfg = AskServiceConfig()
    else:
        cfg = AskServiceConfig(
            timeout_sec=llm_cfg.timeout_sec,
            max_search_context=llm_cfg.max_search_context,
            min_latency_sec=llm_cfg.min_response_latency_sec,
        )
    return build_ask_services(
        llm_adapter=adapter,
        search_service=search_service,
        acl_query_service=acl_query_service,
        audit_service=audit_service,
        config=cfg,
        acl_enforce=acl_enforce,
        external_send_disabled=external_send_disabled,
    )


def _build_container(
    db_path: str,
    llm_cfg: LlmConfig | None = None,
    *,
    totp_required: bool = True,
    acl_enforce: bool = True,
    external_send_disabled: bool = False,
) -> AppContainer:
    """各サービスを 1 つの DB パスで束ねた ``AppContainer`` を作る。

    T24-M:
        以前は 6 個の service factory がそれぞれ ``create_app_engine`` を
        呼んでおり、同一 DB に対して engine が 6 個別生成されていた。
        本実装は 1 DB あたり 1 app_engine + 1 audit_engine だけを生成し、
        全 service factory に共有 engine を渡す (コネクションプール共有)。

        ``auth_services`` / ``acl_services`` / ``audit_services`` は
        ``build_*`` 系の engine-receiving builder を使う。これらは並列タスク J
        の領域であり ``*_from_db_path`` 自体は触れないが、AppContainer から
        直接 builder を呼ぶことで engine 共有が達成できる (パブリック API
        の範囲内)。
    """
    app_engine = create_app_engine(db_path)
    audit_engine = create_audit_engine(db_path)

    auth_services = build_auth_services(app_engine, totp_required=totp_required)
    acl_services = build_acl_services(app_engine)
    audit_services = build_audit_services(audit_engine)
    user_admin = UserAdminService.from_db_path(db_path, engine=app_engine)
    impact = impact_service_from_engine(
        app_engine,
        db_path=db_path,
        acl_query_service=acl_services.query_service,
    )
    search = search_service_from_engine(app_engine, db_path=db_path)
    rate_limiter = RateLimiter()
    ask_services = _build_ask_services(
        llm_cfg=llm_cfg,
        search_service=search,
        acl_query_service=acl_services.query_service,
        audit_service=audit_services.audit_service,
        acl_enforce=acl_enforce,
        external_send_disabled=external_send_disabled,
    )
    return AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=user_admin,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=db_path,
        ask_services=ask_services,
        app_engine=app_engine,
        audit_engine=audit_engine,
        acl_enforce=acl_enforce,
    )


def _install_exception_handlers(app: FastAPI) -> None:
    """``ApiError`` を統一 JSON レスポンスにマップする。"""

    @app.exception_handler(ApiError)
    async def _handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        """``ApiError`` 系を ``ErrorResponse`` に正規化。"""
        body = ErrorResponse(code=exc.code, message=exc.message, detail=exc.detail).model_dump()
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

    DB パス解決順 (T24-W で簡素化):
        1. ``db_path`` 引数 (CLI ``--db`` / テスト注入)
        2. ``get_default_db_path()`` (= 環境変数 ``FEATURE_LOCATOR_DB_PATH``
           または ``DEFAULT_DB_PATH`` = cwd 起点 ``state/index.db``)

        旧実装は ``config.config_path.parent + "/state/index.db"`` を暗黙推定
        していたが、config を ``state/`` 配下に置いた場合 ``state/state/index.db``
        となる二重化バグがあった (T24-W)。CLI 他コマンド (scan/daily/user-add)
        と整合させるため config からの DB 推定は撤廃。明示が必要なら ``--db``
        または環境変数を使う。
    """
    resolved_db = db_path or get_default_db_path()
    if container is None:
        llm_cfg = config.llm if config is not None else None
        # T24-AA: config 未指定でも PoC 既定値と整合させるため False に揃える
        # (config に明示があればそれを優先)。production では --config で
        # auth.totp_required: true を明示する運用とする (NFR-S-04)。
        totp_required = (
            config.auth.totp_required if config is not None else False
        )
        # T24-AG: 同様に acl_enforce も PoC 既定 False に揃える。
        acl_enforce = (
            config.auth.acl_enforce if config is not None else False
        )
        # T24-BW-1: safety.external_send_disabled (kill-switch)
        external_send_disabled = (
            config.safety.external_send_disabled if config is not None else False
        )
        container = _build_container(
            resolved_db,
            llm_cfg=llm_cfg,
            totp_required=totp_required,
            acl_enforce=acl_enforce,
            external_send_disabled=external_send_disabled,
        )

    app = FastAPI(title=title, version=version)
    app.state.container = container

    # middleware 登録 (add_middleware は最後に追加したものが「最外側」になる)
    # T24-BK-b: MetricsAclMiddleware は最外側に近い位置で /metrics への IP 制限
    # を強制する (AuthMiddleware が /metrics を PUBLIC_PATHS で通すため、
    # 認証なし path の IP 制限が必要)
    # T24-BL: MetricsTimingMiddleware は最外側に配置 (全 middleware を含む計測)
    app.add_middleware(AuthMiddleware)
    app.add_middleware(MetricsAclMiddleware)
    app.add_middleware(MetricsTimingMiddleware)
    app.add_middleware(OboMiddleware)
    app.add_middleware(AclMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(DummyDelayMiddleware)
    app.add_middleware(AuditMiddleware)

    # routes
    app.include_router(health_handler.router)
    app.include_router(metrics_handler.router)  # T24-BJ: /metrics for Prometheus
    app.include_router(auth_handler.router)
    app.include_router(search_handler.router)
    app.include_router(similarity_handler.router)
    app.include_router(admin_handler.router)
    app.include_router(audit_handler.router)
    app.include_router(ask_handler.router)

    # T13 Phase 7: Web UI (Jinja2 templates + /static mount + web router)
    setup_web(app)

    _install_exception_handlers(app)
    return app


#: 本番昇格時に必須となる環境変数 (R2-C-1)。
#:
#: ``FL_ENV=production`` 起動時に 1 つでも未設定なら ``RuntimeError`` で
#: 起動を拒否する (Cookie 平文網路漏洩 / cursor cross-worker 422 /
#: TOTP secret 同マシン他プロセス復号 のリスクを未然に止める)。
_PRODUCTION_REQUIRED_ENVS: tuple[tuple[str, str], ...] = (
    # (env name, 期待値の説明)
    ("FL_COOKIE_SECURE", "1 / true / yes / on (Cookie secure 属性を有効化)"),
    ("FL_REQUIRE_CURSOR_SECRET", "1 / true / yes / on (cursor secret の必須化)"),
    ("FL_CURSOR_SECRET", "32+ 桁の HMAC 鍵 (cursor 署名)"),
    ("FL_DPAPI_ENTROPY", "DPAPI 追加 entropy (TOTP secret 復号防御)"),
)

#: 本番判定に用いる ``FL_ENV`` 値 (大文字小文字無視)。
_PRODUCTION_ENV_VALUES: frozenset[str] = frozenset({"prod", "production"})


def _is_truthy_env(name: str) -> bool:
    """環境変数を真偽値として解釈する (本番ガード専用、constants 非依存)。"""
    raw = os.environ.get(name)
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _require_production_envs() -> None:
    """``FL_ENV=production`` 時に必須環境変数の充足を検証する (R2-C-1)。

    Raises:
        RuntimeError: 必須環境変数が 1 つでも未設定 / 偽値の場合。
            欠落キーを ``message`` に列挙し運用者の修正を支援する。
    """
    missing: list[str] = []
    for name, expectation in _PRODUCTION_REQUIRED_ENVS:
        if name in {"FL_COOKIE_SECURE", "FL_REQUIRE_CURSOR_SECRET"}:
            ok = _is_truthy_env(name)
        else:
            ok = bool(os.environ.get(name))
        if not ok:
            missing.append(f"{name} ({expectation})")
    if missing:
        details = "; ".join(missing)
        raise RuntimeError(
            f"FL_ENV=production requires the following environment variables: {details}"
        )


def _require_production_dpapi() -> None:
    """``FL_ENV=production`` 時に DPAPI provider が利用可能なことを検証する (R2-M-2)。

    pywin32 不在 / ``FakeCredentialProvider`` フォールバック中の状態で
    本番起動した場合、TOTP secret が静的 XOR キー (``feature_locator_
    test_dpapi_key__``) で「暗号化」されて DB に書かれてしまう。これを
    防ぐため、本番では実 DPAPI が必須であることを起動時に強制する。

    Raises:
        RuntimeError: pywin32 不在 or ``DpapiCredentialProvider`` の初期化失敗。
    """
    # 遅延 import: 非 Windows / dev 起動を妨げないため。
    from feature_locator.application.admin.user_admin_service import (
        _default_totp_secret_storage,
    )
    from feature_locator.infrastructure.credential.dpapi_provider import (
        _PYWIN32_CRYPT_AVAILABLE,
        DpapiCredentialProvider,
        FakeCredentialProvider,
    )

    if not _PYWIN32_CRYPT_AVAILABLE:
        raise RuntimeError(
            "FL_ENV=production requires pywin32 (win32crypt) to be installed; "
            "FakeCredentialProvider would otherwise wrap TOTP secrets with a "
            "static XOR key. Install pywin32 and retry."
        )
    storage = _default_totp_secret_storage()
    provider = getattr(storage, "_provider", None)
    if isinstance(provider, FakeCredentialProvider):
        raise RuntimeError(
            "FL_ENV=production refuses FakeCredentialProvider; "
            "ensure DpapiCredentialProvider is available."
        )
    if not isinstance(provider, DpapiCredentialProvider):
        raise RuntimeError(
            "FL_ENV=production requires DpapiCredentialProvider; "
            f"got: {type(provider).__name__}"
        )


def create_default_app() -> FastAPI:
    """環境変数 ``FL_CONFIG_PATH`` (or ``FL_DB_PATH``) を読み込んで起動する。

    Raises:
        RuntimeError: ``FL_ENV=production`` で必須環境変数が未設定の場合
            (R2-C-1 本番昇格ガード)、または DPAPI provider が利用不能で
            ``FakeCredentialProvider`` フォールバックが検知された場合
            (R2-M-2)。
    """
    env_name = os.environ.get("FL_ENV", "").strip().lower()
    if env_name in _PRODUCTION_ENV_VALUES:
        _require_production_envs()
        _require_production_dpapi()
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
