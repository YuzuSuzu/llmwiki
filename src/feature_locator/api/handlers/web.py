"""Web UI HTML handler (T13 Phase 7 / FR-08 / FR-14 / FR-23)。

Jinja2 によるサーバサイドレンダリング。各エンドポイントは
``HTMLResponse`` を返す (TemplateResponse 経由)。

エンドポイント:
    - GET /                : / → /search or /login へ redirect
    - GET /login           : ログインフォーム
    - POST /login          : フォーム submit → 内部で authenticate → Cookie 発行 → /search redirect
    - GET /logout          : Cookie clear → /login redirect
    - GET /search          : 検索結果 (?q=...)
    - GET /impact/{feature_id}: 影響範囲
    - GET /folder          : フォルダ詳細 (?path=...)
    - GET /ui/admin/users     : 管理者ユーザ管理 (admin + 任意で step-up)
    - GET /ui/admin/audit-log : 監査ログ閲覧 (admin + step-up 必須)

設計方針:
    - application 層 service を ``Depends(get_*)`` で DI。
    - DB / SQL は直接触らない (import-linter ``no_raw_db_from_handlers`` 契約)。
    - 認証は middleware 経由で ``request.state.session`` に attach 済 (Cookie/Header)。
    - 未認証時は HTML レスポンスを返す前に 302 で /login へ redirect。
"""

from __future__ import annotations

import logging
from typing import Any, Final
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from feature_locator.api.constants import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
)
from feature_locator.api.deps import (
    get_ask_services,
    get_audit_services,
    get_auth_services,
    get_impact_service,
    get_search_service,
    get_user_admin_service,
)
from feature_locator.api.middleware.acl_middleware import ensure_visible_file_ids
from feature_locator.web.templating import get_templates

logger = logging.getLogger(__name__)
router = APIRouter(tags=["web"])

#: ログイン後のデフォルト遷移先。
DEFAULT_AFTER_LOGIN_PATH: Final[str] = "/search"

#: 未認証時の遷移先。
LOGIN_PATH: Final[str] = "/login"

#: セッション Cookie max-age (秒) — auth.py の値と同じ。
_COOKIE_MAX_AGE_SEC: Final[int] = 60 * 60


def _current_session(request: Request) -> Any | None:
    """middleware が attach した ``VerifiedSession`` を取得 (なければ None)。"""
    return getattr(request.state, "session", None)


def _current_csrf_token(request: Request) -> str:
    """現セッションに紐づいた平文 CSRF token を取得する (R2-C-3 / NFR-S-04)。

    Web UI 側は ``fl_csrf`` Cookie に平文 CSRF token を保持する
    (login 時に発行)。Cookie が無い / 未認証なら空文字を返し、
    template の ``meta`` タグも空のまま (HTMX 送信は AuthMiddleware で 403)。
    """
    if _current_session(request) is None:
        return ""
    return request.cookies.get(CSRF_COOKIE_NAME, "")


def _base_context(
    request: Request,
    *,
    page_title: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """全ページ共通の render context を生成する (R2-C-3)。

    ``csrf_token`` / ``current_user`` / ``totp_required`` を必ず注入し、
    各ハンドラの記載漏れを防ぐ。``extra`` は呼出側の追加キー。
    """
    session = _current_session(request)
    # T24-AA: login.html.j2 が TOTP 欄表示を切替えるため totp_required を注入。
    # container 未設定 (テスト等) のときは安全側 (True) にフォールバック。
    container = getattr(request.app.state, "container", None)
    totp_required = True
    if container is not None:
        auth = getattr(container, "auth_services", None)
        if auth is not None and hasattr(auth, "authentication"):
            totp_required = bool(
                getattr(auth.authentication, "totp_required", True)
            )
    ctx: dict[str, Any] = {
        "request": request,
        "page_title": page_title,
        "current_user": _user_view(session),
        "csrf_token": _current_csrf_token(request),
        "totp_required": totp_required,
    }
    if extra:
        ctx.update(extra)
    return ctx


def _user_view(session: Any | None) -> dict[str, Any] | None:
    """テンプレ用に user 情報を辞書化する。

    T22-B (R2-N-3): ``role`` / ``can_view_audit`` を露出し、sidenav 等で
    audit_viewer 向けの限定メニュー表示判定に使う。
    """
    if session is None:
        return None
    user = session.user
    role = getattr(user, "role", None)
    role_str = role.value if hasattr(role, "value") else (str(role) if role else "general")
    return {
        "user_id": int(user.user_id),
        "username": str(user.username),
        "display_name": getattr(user, "display_name", None),
        "is_admin": bool(user.is_admin),
        "role": role_str,
        "can_view_audit": bool(getattr(user, "can_view_audit", user.is_admin)),
        "step_up_verified": session.session.step_up_verified_at is not None,
    }


def _redirect_to_login(next_path: str | None = None) -> RedirectResponse:
    """``/login`` への redirect (302) を返す。

    ``next_path`` には ``?q=...`` 等の query を含む URL が渡されうるため、
    ``urlencode`` で escape し ``?next=...`` を生成する (Major-T13-3 / Minor-T13-8)。
    Open redirect 防止のためローカル絶対パスのみ許可する。
    """
    target = LOGIN_PATH
    if next_path:
        if next_path.startswith("/") and not next_path.startswith("//"):
            target = f"{LOGIN_PATH}?{urlencode({'next': next_path})}"
    return RedirectResponse(url=target, status_code=302)


# ----------------------------------------------------------------------
# / (root)
# ----------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> Response:
    """ルート: 認証済なら /search、未認証なら /login。"""
    if _current_session(request) is None:
        return RedirectResponse(url=LOGIN_PATH, status_code=302)
    return RedirectResponse(url=DEFAULT_AFTER_LOGIN_PATH, status_code=302)


# ----------------------------------------------------------------------
# /login
# ----------------------------------------------------------------------


@router.get("/login", response_class=HTMLResponse)
def login_form(
    request: Request,
    next: str | None = Query(default=None, max_length=2048),
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """ログインフォームを表示。

    既に認証済なら直接 redirect。
    """
    if _current_session(request) is not None:
        return RedirectResponse(url=DEFAULT_AFTER_LOGIN_PATH, status_code=302)
    context = _base_context(
        request,
        page_title="サインイン",
        extra={
            "next_path": next or DEFAULT_AFTER_LOGIN_PATH,
            "error_message": None,
            "username_prefill": "",
        },
    )
    return templates.TemplateResponse(request, "pages/login.html.j2", context)


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    response: Response,
    username: str = Form(..., min_length=1, max_length=64),
    password: str = Form(..., min_length=1, max_length=256),
    # TOTP は空 (1st factor pass 後の MFA) 又は 6 桁数字。pattern で軽い検証 (Major-T12-5)。
    totp_code: str = Form(default="", max_length=16, pattern=r"^(|\d{6})$"),
    next: str = Form(default=DEFAULT_AFTER_LOGIN_PATH, max_length=2048),
    auth_services: Any = Depends(get_auth_services),
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """ログイン form submit → 認証 → Cookie 発行 → 302 redirect。

    認証失敗時はフォームを再表示 (200) しエラーメッセージを表示する。
    """
    client = request.client
    ip_address = client.host if client else None
    user_agent = request.headers.get("user-agent")
    code = totp_code.strip() or None
    result = auth_services.authentication.authenticate(
        username,
        password,
        code,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if (
        not result.ok
        or result.session is None
        or result.plaintext_token is None
        or result.user is None
    ):
        logger.info(
            "web login failed",
            extra={"reason": str(getattr(result, "reason", "unknown"))},
        )
        context = _base_context(
            request,
            page_title="サインイン",
            extra={
                "next_path": next,
                "error_message": "ユーザ ID / パスワード / TOTP のいずれかが正しくありません",
                "username_prefill": username,
            },
        )
        # 認証失敗時は 401 を返してフォーム再表示
        return templates.TemplateResponse(request, "pages/login.html.j2", context, status_code=401)

    cookie_value = f"{result.session.session_id}.{result.plaintext_token}"
    is_safe = next.startswith("/") and not next.startswith("//")
    safe_next = next if is_safe else DEFAULT_AFTER_LOGIN_PATH
    redirect = RedirectResponse(url=safe_next, status_code=302)
    # ``secure`` / ``samesite`` は ``FL_COOKIE_SECURE`` 環境変数で制御 (NFR-S-04)。
    redirect.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_value,
        max_age=_COOKIE_MAX_AGE_SEC,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        path="/",
    )
    # R2-C-3: CSRF token をセッションと紐づけて Cookie 発行 (NFR-S-04)。
    # HttpOnly **でない** Cookie に平文 CSRF token を保存 — HTMX configRequest
    # が meta タグ ``csrf-token`` (テンプレ render 時に Cookie から注入) を
    # 読み出して ``X-CSRF-Token`` ヘッダに乗せる。AuthMiddleware 側で
    # ヘッダ SHA-256 が DB 保存 hash と一致するかを検証する。
    if result.plaintext_csrf is not None:
        redirect.set_cookie(
            key=CSRF_COOKIE_NAME,
            value=result.plaintext_csrf,
            max_age=_COOKIE_MAX_AGE_SEC,
            httponly=False,  # JS / template から読み出す必要があるため
            secure=COOKIE_SECURE,
            samesite=COOKIE_SAMESITE,
            path="/",
        )
    return redirect


@router.get("/logout", response_class=HTMLResponse)
def logout(
    request: Request,
    auth_services: Any = Depends(get_auth_services),
) -> Response:
    """セッションを破棄し /login へ redirect。"""
    session = _current_session(request)
    if session is not None:
        try:
            auth_services.authentication.logout(session.session.session_id)
        except (ValueError, LookupError):
            logger.exception("logout failed (non-fatal)")
    redirect = RedirectResponse(url=LOGIN_PATH, status_code=302)
    redirect.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    # R2-C-3: CSRF Cookie もセッション破棄時にクリアする。
    redirect.delete_cookie(key=CSRF_COOKIE_NAME, path="/")
    return redirect


# ----------------------------------------------------------------------
# /search
# ----------------------------------------------------------------------


@router.get("/search", response_class=HTMLResponse)
async def search_page(
    request: Request,
    q: str = Query(default="", max_length=512),
    limit: int = Query(default=20, ge=1, le=100),
    templates: Jinja2Templates = Depends(get_templates),
    search_service: Any = Depends(get_search_service),
) -> Response:
    """検索結果画面。

    Notes:
        - 認証必須。未認証は /login へ redirect。
        - ``q`` が空の場合は結果なしの空テンプレを表示。
    """
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path=f"/search?q={q}" if q else "/search")

    hits: list[dict[str, Any]] = []
    file_hits: list[dict[str, Any]] = []
    body_hits: list[dict[str, Any]] = []
    total = 0
    error_message: str | None = None
    if q.strip():
        try:
            visible = await ensure_visible_file_ids(request)
        except (RuntimeError, ValueError):
            logger.exception("ACL visibility resolution failed")
            visible = set()
        try:
            raw_hits = search_service.search(q, limit=limit, offset=0, visible_file_ids=visible)
            total = search_service.total_matching(q, visible_file_ids=visible)
            hits = [
                {
                    "feature_id": int(h.feature_id),
                    "canonical_name": str(h.canonical_name),
                    "score": float(h.score),
                    "file_count": int(h.file_count),
                    "project_labels": list(h.project_labels),
                    "snippet": h.snippet,
                }
                for h in raw_hits
            ]
        except (LookupError, ValueError) as exc:
            logger.warning("search failed: %s", exc)
            error_message = "検索処理でエラーが発生しました"
        # T24-AF: features にヒットしなくても、ファイル/フォルダ名にマッチした
        # 結果を返したい。features 検索とは独立に SearchService.search_files
        # を呼んで file_hits も context に追加する。
        try:
            raw_file_hits = search_service.search_files(
                q, limit=50, visible_file_ids=visible
            )
            file_hits = [
                {
                    "file_id": int(fh.file_id),
                    "source_path": fh.source_path,
                    "file_name": fh.file_name,
                    "folder_label": fh.folder_label,
                    "match_in": fh.match_in,
                }
                for fh in raw_file_hits
            ]
        except (LookupError, ValueError) as exc:
            logger.warning("search_files failed: %s", exc)

        # T24-AS: 本文 FTS5 (body_fts trigram) で Office / Markdown / TXT 等の
        # **中身** にもヒットさせる。trigram の特性上、query が 2 文字以下だと
        # ヒット数が爆発するため 3 文字以上のみ受け付ける。
        if len(q.strip()) >= 3:
            try:
                raw_body_hits = search_service.search_bodies(
                    q, limit=30, visible_file_ids=visible
                )
                body_hits = [
                    {
                        "file_id": int(bh.file_id),
                        "source_path": bh.source_path,
                        "file_name": bh.file_name,
                        "folder_label": bh.folder_label,
                        "snippet": bh.snippet,
                        "modified_at": bh.modified_at,
                    }
                    for bh in raw_body_hits
                ]
            except (LookupError, ValueError) as exc:
                logger.warning("search_bodies failed: %s", exc)

    context = _base_context(
        request,
        page_title="検索結果",
        extra={
            "query": q,
            "hits": hits,
            "file_hits": file_hits,
            "body_hits": body_hits,
            "total": total,
            "error_message": error_message,
            "active_nav": "search",
        },
    )
    # T24-AC: HTMX 経由 (facet 変更等) の場合は結果リストの partial のみを返す。
    # ``hx-target="#search-results"`` + 既定 ``hx-swap="innerHTML"`` により
    # 中身が差し替えられる。これをしないとフルページ HTML が結果欄に
    # 重複挿入される (右下に「機能検索」ページ全体がもう一つ表示される) バグ。
    if request.headers.get("HX-Request") == "true":
        return templates.TemplateResponse(
            request, "partials/search_results.html.j2", context
        )
    return templates.TemplateResponse(request, "pages/search.html.j2", context)


# ----------------------------------------------------------------------
# /impact/{feature_id}
# ----------------------------------------------------------------------


@router.get("/impact/{feature_id}", response_class=HTMLResponse)
def impact_page(
    request: Request,
    feature_id: int = Path(..., ge=1),
    templates: Jinja2Templates = Depends(get_templates),
    impact_service: Any = Depends(get_impact_service),
) -> Response:
    """影響範囲調査画面。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path=f"/impact/{feature_id}")

    requesting_sid = getattr(session.user, "sid", None)
    report: dict[str, Any] | None = None
    error_message: str | None = None
    try:
        raw = impact_service.analyze(feature_id, requesting_sid=requesting_sid)
        # ``ImpactReport`` (domain.models.similarity) は frozen dataclass。
        # 属性名は ``co_occurring`` (アンダースコア付き) であるため、テンプレ向け
        # 互換キー ``cooccurring`` に rename して dict 化する (Major-T13-2 修正)。
        report = {
            "feature_id": int(raw.feature_id),
            "feature_name": str(raw.feature_name),
            "cooccurring": list(raw.co_occurring),
            "categorized": dict(raw.categorized),
            "archived": list(raw.archived),
            "confidence": float(raw.meta.get("confidence", 0.0) or 0.0),
        }
    except LookupError:
        logger.info("impact: feature not found", extra={"feature_id": feature_id})
        error_message = "対象の機能が見つかりません"
    except (RuntimeError, ValueError):
        logger.exception("impact analyze failed")
        error_message = "影響範囲調査でエラーが発生しました"

    context = _base_context(
        request,
        page_title="影響範囲調査",
        extra={
            "feature_id": feature_id,
            "report": report,
            "error_message": error_message,
            "active_nav": "impact",
        },
    )
    return templates.TemplateResponse(request, "pages/impact.html.j2", context)


# ----------------------------------------------------------------------
# /folder
# ----------------------------------------------------------------------


@router.get("/folder", response_class=HTMLResponse)
def folder_page(
    request: Request,
    path: str = Query(default="", max_length=4096),
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """フォルダ詳細画面 (T11/T13 連携、現状は path 表示のみ)。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path="/folder")
    context = _base_context(
        request,
        page_title="フォルダ",
        extra={"folder_path": path, "active_nav": "folder"},
    )
    return templates.TemplateResponse(request, "pages/folder.html.j2", context)


# ----------------------------------------------------------------------
# /ask (T14 Phase 8)
# ----------------------------------------------------------------------

#: ask フォームの最大文字数 (API schema と整合)。
_ASK_MAX_QUESTION_LEN: Final[int] = 1000


def _resolve_llm_mode(ask_services: Any | None) -> str:
    """ask_services から現在の LLM モード文字列を取り出す。"""
    if ask_services is None:
        return "none"
    try:
        return str(ask_services.ask_service.mode.value)
    except (AttributeError, ValueError):
        return "external"


@router.get("/ask", response_class=HTMLResponse)
def ask_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
    ask_services: Any = Depends(get_ask_services),
) -> Response:
    """自然言語問い合わせ画面 (T14 Phase 8)。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path="/ask")
    context = _base_context(
        request,
        page_title="質問 (LLM)",
        extra={
            "llm_mode": _resolve_llm_mode(ask_services),
            "response": None,
            "active_nav": "ask",
        },
    )
    return templates.TemplateResponse(request, "pages/ask.html.j2", context)


@router.post("/ask", response_class=HTMLResponse)
async def ask_submit(
    request: Request,
    question: str = Form(..., min_length=1, max_length=_ASK_MAX_QUESTION_LEN),
    templates: Jinja2Templates = Depends(get_templates),
    ask_services: Any = Depends(get_ask_services),
) -> Response:
    """HTMX submit → 部分テンプレ ``partials/llm_response.html.j2`` を返す。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path="/ask")
    if ask_services is None or session.user.sid is None:
        # partials は base 継承しないため request/csrf 最小キーのみ
        ctx = {
            "request": request,
            "response": {"status": "not_available"},
            "csrf_token": _current_csrf_token(request),
        }
        return templates.TemplateResponse(
            request, "partials/llm_response.html.j2", ctx
        )

    try:
        report = await ask_services.ask_service.ask(
            question,
            requesting_sid=str(session.user.sid),
            user_id=int(session.user.user_id),
        )
    except (RuntimeError, ValueError):
        logger.exception("web /ask failed")
        ctx = {"request": request, "response": {"status": "error"}}
        return templates.TemplateResponse(
            request, "partials/llm_response.html.j2", ctx
        )

    response_view: dict[str, Any] = {"status": report.status}
    if report.response is not None:
        response_view["answer"] = report.response.answer
        response_view["model"] = report.response.model
        response_view["latency_ms"] = int(report.response.latency_ms)
    # T24-BR: no_results 時は reason を answer 相当として渡す (UI で表示)
    if report.status == "no_results" and report.reason:
        response_view["answer"] = report.reason
        response_view["no_results"] = True
    response_view["sources"] = [
        {
            "feature_id": int(s.get("feature_id", 0) or 0),
            "canonical_name": str(s.get("canonical_name", "")),
            "file_count": int(s.get("file_count", 0) or 0),
            "project_labels": list(s.get("project_labels") or []),
        }
        for s in report.sources
        if isinstance(s.get("feature_id"), int)
    ]
    return templates.TemplateResponse(
        request,
        "partials/llm_response.html.j2",
        {"request": request, "response": response_view},
    )


# ----------------------------------------------------------------------
# /ui/admin/users
# ----------------------------------------------------------------------


@router.get("/ui/admin/users", response_class=HTMLResponse)
def admin_users_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
    user_admin: Any = Depends(get_user_admin_service),
) -> Response:
    """管理者ユーザ管理画面 (admin 必須、step-up 未完了時はモーダル表示)。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path="/ui/admin/users")
    if not session.user.is_admin:
        context = _base_context(
            request,
            page_title="アクセス拒否",
            extra={
                "error_code": 403,
                "error_message": "管理者ロールが必要です",
            },
        )
        return templates.TemplateResponse(
            request, "pages/errors/403.html.j2", context, status_code=403
        )

    step_up_ok = session.session.step_up_verified_at is not None
    users: list[dict[str, Any]] = []
    if step_up_ok:
        try:
            raw_users = user_admin.list_users(include_disabled=True)
            users = [_admin_user_to_view(u) for u in raw_users]
        except (RuntimeError, ValueError):
            logger.exception("list_users failed")

    context = _base_context(
        request,
        page_title="管理 - ユーザ",
        extra={
            "users": users,
            "step_up_required": not step_up_ok,
            "active_nav": "admin",
        },
    )
    return templates.TemplateResponse(request, "pages/admin/users.html.j2", context)


@router.get("/ui/admin/audit-log", response_class=HTMLResponse)
def admin_audit_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
    audit_services: Any = Depends(get_audit_services),
) -> Response:
    """監査ログ閲覧 (admin OR audit_viewer + step-up 必須、T22-B)。"""
    session = _current_session(request)
    if session is None:
        return _redirect_to_login(next_path="/ui/admin/audit-log")
    # T22-B (R2-N-3): admin に加えて audit_viewer ロールも閲覧可。
    if not session.user.can_view_audit:
        return templates.TemplateResponse(
            request,
            "pages/errors/403.html.j2",
            _base_context(
                request,
                page_title="アクセス拒否",
                extra={
                    "error_code": 403,
                    "error_message": "監査ロール (管理者または audit_viewer) が必要です",
                },
            ),
            status_code=403,
        )
    step_up_ok = session.session.step_up_verified_at is not None
    if not step_up_ok:
        return templates.TemplateResponse(
            request,
            "pages/admin/audit_log.html.j2",
            _base_context(
                request,
                page_title="監査ログ",
                extra={
                    "audit_entries": [],
                    "step_up_required": True,
                    "active_nav": "admin",
                },
            ),
        )
    # 監査ログ取得は T20 で本実装、ここでは直近 50 件 (verifier 経由)
    entries: list[dict[str, Any]] = []
    try:
        verifier = getattr(audit_services, "verifier", None)
        if verifier is not None and hasattr(verifier, "recent"):
            entries = list(verifier.recent(limit=50))
    except (RuntimeError, ValueError):
        logger.exception("audit fetch failed")
    return templates.TemplateResponse(
        request,
        "pages/admin/audit_log.html.j2",
        _base_context(
            request,
            page_title="監査ログ",
            extra={
                "audit_entries": entries,
                "step_up_required": False,
                "active_nav": "admin",
            },
        ),
    )


def _admin_user_to_view(user: Any) -> dict[str, Any]:
    """``User`` → テンプレ表示用 dict。"""
    status = user.status
    status_str = status.value if hasattr(status, "value") else str(status)
    sid = getattr(user, "sid", None) or ""
    sid_mask = _mask_sid(sid)
    return {
        "user_id": int(user.user_id),
        "username": str(user.username),
        "display_name": getattr(user, "display_name", None) or "",
        "sid_masked": sid_mask,
        "status": status_str,
        "is_admin": bool(user.is_admin),
        "created_at": str(getattr(user, "created_at", "")),
    }


def _mask_sid(sid: str) -> str:
    """SID の RID 部分を伏字化する (``S-1-5-21-...-1234`` → ``S-1-5-21-...-***``)。"""
    if not sid:
        return ""
    parts = sid.split("-")
    if len(parts) <= 3:
        return sid
    parts[-1] = "***"
    return "-".join(parts)


# ----------------------------------------------------------------------
# エラーページ (将来 exception handler から呼ぶ)
# ----------------------------------------------------------------------


@router.get("/_errors/403", response_class=HTMLResponse, include_in_schema=False)
def error_403(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """403 エラーページ (テスト / プレビュー用)。"""
    return templates.TemplateResponse(
        request,
        "pages/errors/403.html.j2",
        _base_context(
            request,
            page_title="アクセス拒否",
            extra={
                "error_code": 403,
                "error_message": "アクセスが拒否されました",
            },
        ),
        status_code=403,
    )


@router.get("/_errors/404", response_class=HTMLResponse, include_in_schema=False)
def error_404(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """404 エラーページ。"""
    return templates.TemplateResponse(
        request,
        "pages/errors/404.html.j2",
        _base_context(
            request,
            page_title="ページが見つかりません",
            extra={
                "error_code": 404,
                "error_message": "ページが見つかりません",
            },
        ),
        status_code=404,
    )


@router.get("/_errors/500", response_class=HTMLResponse, include_in_schema=False)
def error_500(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates),
) -> Response:
    """500 エラーページ。"""
    return templates.TemplateResponse(
        request,
        "pages/errors/500.html.j2",
        _base_context(
            request,
            page_title="サーバエラー",
            extra={
                "error_code": 500,
                "error_message": "内部エラーが発生しました",
            },
        ),
        status_code=500,
    )


__all__ = ["router"]
