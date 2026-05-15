"""監査ログ middleware (T12 Phase 6 / NFR-S-13)。

全リクエスト完了時に ``AuditService.record_event`` を呼び、
``audit_log`` (hash chain) へ 1 行追加する。

設計:
    - 成功 (2xx/3xx) は ``allowed=True``、4xx 5xx は ``allowed=False``。
    - ``action`` は ``audit_log.CHECK`` 制約 (`initial_schema` で固定 enum)
      に合致する値のみ書込む。method + path から ``_resolve_action`` で
      推論する。推論不能 path (静的アセット / エラーページ等) は
      audit を skip する。
    - 元の HTTP method / path / status_code は ``metadata`` に保存し、
      トレーサビリティを確保。
    - resource_type / resource_id は path から推測 (best-effort、
      不明時は None)。
    - 例外発生時は middleware 自身で握り潰す (audit 失敗で API 全体を
      落とさない、NFR-R-01)。

参照:
    - doc/output/01_requirements.md v1.0 NFR-S-13
    - src/feature_locator/db/migrations/versions/20260514_0001_initial_schema.py
      (action CHECK 制約定義)
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import sqlalchemy.exc
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)

#: ``metadata.path`` に許可するクエリパラメータキー (H-5)。
#:
#: 監査ログ運用上 page / 件数 / 検索語が分かれば再現性は十分なので、これら
#: 以外 (``token`` / ``session_id`` / ``code`` 等の機密キー候補) はクエリ
#: 文字列ごと破棄する。フラグメント (``#`` 以降) も常に除去する。
_AUDIT_PATH_ALLOWED_QUERY_KEYS: frozenset[str] = frozenset(
    {
        "page",
        "page_size",
        "limit",
        "offset",
        "q",
        "cursor",
        "sort",
    }
)

#: ``metadata.path`` の最大長 (異常入力に対する DoS 対策)。
_AUDIT_PATH_MAX_LEN: int = 512


def _sanitize_audit_path(raw_path: str) -> str:
    """``metadata.path`` 用に URL を sanitize する (H-5 / NFR-S-13)。

    Rules:
        - フラグメント (``#`` 以降) は無条件で除去する。
        - クエリ文字列は ``_AUDIT_PATH_ALLOWED_QUERY_KEYS`` 以外のキーを
          すべて破棄する。値そのものはホワイトリストキーであっても再
          サニタイズせず、starlette が ``request.url.path`` に渡してきた
          そのままを残す (元から URL-decode 済)。
        - キーと値がペアにならない場合 (``?foo``) はキーのみ残らないよう
          捨てる。
        - 最大長 ``_AUDIT_PATH_MAX_LEN`` で切り詰める。

    Args:
        raw_path: ``request.url.path`` (絶対パス、クエリ未含む) または
            ``request.url.path + "?" + query`` 形式を許容。Middleware は
            通常 ``request.url.path`` のみを渡すため、クエリは別途
            ``request.url.query`` を結合してから呼出すこと。

    Returns:
        Sanitize 後の path 文字列 (クエリ付き or path のみ)。
    """
    # fragment は path 側にも query 側にも乗り得るが、サーバ受信時点で
    # starlette は fragment を持たない (RFC 7230)。念のため除去する。
    cleaned = raw_path.split("#", 1)[0]
    if "?" not in cleaned:
        return cleaned[:_AUDIT_PATH_MAX_LEN]

    path_part, _, query_part = cleaned.partition("?")
    if not query_part:
        return path_part[:_AUDIT_PATH_MAX_LEN]

    kept_pairs: list[str] = []
    for pair in query_part.split("&"):
        if not pair or "=" not in pair:
            continue
        key, _, value = pair.partition("=")
        if key in _AUDIT_PATH_ALLOWED_QUERY_KEYS:
            kept_pairs.append(f"{key}={value}")
    if not kept_pairs:
        return path_part[:_AUDIT_PATH_MAX_LEN]
    return f"{path_part}?{'&'.join(kept_pairs)}"[:_AUDIT_PATH_MAX_LEN]


#: 監査記録対象外 (ヘルスチェック / 静的アセット / エラーページ等)。
#:
#: これらは業務イベントではないため CHECK 制約に対応する enum 値を
#: 持たず、記録する意義も低い。前方一致 (`prefix + "/"`) または
#: 完全一致で判定する。
_AUDIT_SKIP_PATHS: tuple[str, ...] = (
    "/health",
    "/static",
    "/_errors",
    "/favicon.ico",
    "/openapi.json",
    "/docs",
    "/redoc",
)


def _should_skip(path: str) -> bool:
    """audit を skip する path か。"""
    for p in _AUDIT_SKIP_PATHS:
        if path == p or path.startswith(p + "/"):
            return True
    return False


def _resolve_action(method: str, path: str) -> str | None:
    """HTTP method + path から ``audit_log.action`` enum を推論する。

    Args:
        method: 大文字化済み HTTP method。
        path: ``request.url.path``。

    Returns:
        CHECK 制約合致 action 文字列。推論不能なら None (audit skip)。

    Notes:
        DB CHECK 制約に存在する値のみを返す。マッチしない path は
        None を返して呼出側で記録を skip する。
    """
    method = method.upper()

    # 認証系
    if method == "POST" and path in ("/login", "/auth/login"):
        return "login"
    if path in ("/logout", "/auth/logout"):
        return "logout"
    if path in ("/auth/totp/verify",):
        return "totp_verified"

    # 検索 / API
    if path.startswith("/search-feature") or path == "/search":
        return "search"
    if path.startswith("/similar-features"):
        return "similar_features"
    if path.startswith("/impact-analysis") or path.startswith("/impact"):
        return "impact_analysis"
    if path.startswith("/feature-projects"):
        return "feature_projects"
    if path.startswith("/folder-profile") or path.startswith("/folder"):
        return "folder_profile"
    if path.startswith("/evidence"):
        return "evidence"
    if path.startswith("/ask") or path.startswith("/api/v1/ask"):
        return "ask"
    if path.startswith("/copy-event") or path.startswith("/copy"):
        return "copy_event"

    # 管理者操作 (FR-34 step-up MFA 必須)
    if method == "POST" and path.startswith("/admin/users") and path.endswith("/disable"):
        return "admin_user_disable"
    if method == "POST" and path.startswith("/admin/users") and path.endswith("/totp/reset"):
        return "admin_totp_reset"
    if method == "POST" and path == "/admin/users":
        return "admin_user_add"
    if path.startswith("/admin/audit"):
        return "admin_audit_view"
    if path.startswith("/admin/dict"):
        return "dict_business_edit"

    # Wiki
    if path.startswith("/wiki"):
        return "wiki_view"

    # 推論不能 → 記録 skip
    return None


class AuditMiddleware(BaseHTTPMiddleware):
    """レスポンス送信前に audit_log へ 1 行追記する middleware。"""

    def __init__(self, app: Any) -> None:
        """初期化。"""
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """call_next → audit 書込 (失敗しても応答は返す)。"""
        response = await call_next(request)
        path = request.url.path
        if _should_skip(path):
            return response

        action = _resolve_action(request.method, path)
        if action is None:
            return response

        container = getattr(request.app.state, "container", None)
        if container is None:
            return response

        try:
            session = getattr(request.state, "session", None)
            user_id = session.user.user_id if session else None
            allowed = response.status_code < 400
            obo_flag = bool(getattr(request.state, "obo", False))
            # H-5: クエリ文字列を allowlist で sanitize し、機密 token /
            # session_id / OAuth code 等が audit_log に残らないようにする。
            raw_query = request.url.query or ""
            path_with_query = f"{path}?{raw_query}" if raw_query else path
            sanitized_path = _sanitize_audit_path(path_with_query)
            metadata: dict[str, str] = {
                "status_code": str(response.status_code),
                "method": request.method.upper(),
                "path": sanitized_path,
            }
            if obo_flag:
                metadata["obo"] = "1"
            container.audit_services.audit_service.record_event(
                action=action,
                user_id=user_id,
                resource_type=None,
                resource_id=None,
                allowed=allowed,
                query=None,
                metadata=metadata,
            )
        except (sqlalchemy.exc.SQLAlchemyError, RuntimeError, ValueError, LookupError):
            # 監査記録の失敗で API 応答を落とさない (NFR-R-01)。例外型を絞り、
            # 想定外の例外は再投擲して可視化する (Major-T12-3 緩和)。
            logger.exception("audit middleware write failed (non-fatal)")
        return response


__all__ = [
    "_AUDIT_PATH_ALLOWED_QUERY_KEYS",
    "_AUDIT_SKIP_PATHS",
    "AuditMiddleware",
    "_resolve_action",
    "_sanitize_audit_path",
    "_should_skip",
]
