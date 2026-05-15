"""API 層共通の定数 (T12 Phase 6)。

マジックナンバー定数化規約に従い、ヘッダ名 / Cookie 名 / 遅延量 /
TTL 等を 1 か所に集約する。

参照:
- doc/output/03_api_design.md v0.3 §2 (Headers / Cookies)
- doc/output/01_requirements.md v1.0 NFR-S-17, NFR-S-04
"""

from __future__ import annotations

import logging
import os
from typing import Final, Literal

logger = logging.getLogger(__name__)


def _bool_env(name: str, default: bool) -> bool:
    """環境変数を真偽値として解釈する (``"1"``/``"true"``/``"yes"`` 系を True)。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _is_production() -> bool:
    """``FL_ENV`` から本番判定する (``production`` / ``prod`` を本番扱い)。"""
    raw = os.environ.get("FL_ENV", "")
    return raw.strip().lower() in {"production", "prod"}


def _resolve_cookie_secure() -> bool:
    """Cookie ``secure`` 属性を解決する (H-3: 本番強制)。

    Rule:
        - ``FL_ENV=production`` 時は **常に True を強制**。
          ``FL_COOKIE_SECURE`` が未設定 / falsy で来ても True を返す。
          ただし本番で明示的に falsy 指定 (``FL_COOKIE_SECURE=0`` 等) を
          検知した場合は WARN ログを出す (運用ミス可視化、起動拒否は
          ``api/app.py`` の本番ガードで対応済)。
        - 非本番 (``FL_ENV`` 未設定 / dev / test) は ``FL_COOKIE_SECURE``
          を忠実に解釈する。既定値は False (HTTP localhost 開発互換)。

    Returns:
        本番強制または env 解釈に基づく ``secure`` 属性の boolean。
    """
    raw_env = os.environ.get("FL_COOKIE_SECURE")
    env_value = _bool_env("FL_COOKIE_SECURE", default=False)
    if _is_production():
        # H-3: 本番では secure=False の明示指定を WARN で残しつつ True を強制。
        if raw_env is not None and not env_value:
            logger.warning(
                "FL_COOKIE_SECURE=%s is ignored under FL_ENV=production; "
                "cookie secure attribute is forced to True (H-3).",
                raw_env,
            )
        return True
    return env_value


#: セッション Cookie 名。
SESSION_COOKIE_NAME: Final[str] = "fl_session"

#: CSRF token を保持する Cookie 名 (R2-C-3 / NFR-S-04)。
#:
#: 平文 CSRF token を HttpOnly **でない** Cookie に保存し、HTMX/Web UI が
#: meta タグから読み出して ``X-CSRF-Token`` ヘッダに乗せる Double Submit
#: Cookie 方式の補助に用いる。SameSite=strict + Secure (本番) により
#: cross-site から読み取れず、本物の CSRF 攻撃を抑止する。
#: 主検証は ``X-CSRF-Token`` ヘッダの SHA-256 が DB 保存 hash と一致する
#: ことであり、本 Cookie は埋め込み配信用 (HttpOnly 不要)。
CSRF_COOKIE_NAME: Final[str] = "fl_csrf"

#: セッション Cookie の ``Secure`` 属性 (本番 HTTPS で True、開発/テストで False)。
#:
#: H-3: ``FL_ENV=production`` 時は ``FL_COOKIE_SECURE`` の値に関わらず
#: ``True`` を強制する (production で平文 HTTP に流せないことを保証)。
#: 非本番では環境変数 ``FL_COOKIE_SECURE`` (``1``/``true``/``yes``/``on``
#: で True) を忠実に解釈し、開発時の HTTP localhost 互換を維持する。
COOKIE_SECURE: Final[bool] = _resolve_cookie_secure()

#: セッション Cookie の ``SameSite`` 属性 (H-6 で Literal 型化)。
#:
#: starlette の ``Response.set_cookie`` は ``samesite: Literal["lax",
#: "strict", "none"] | None`` を要求する。文字列定数を ``Literal``
#: で固定し、mypy strict の型互換性エラー (``str`` への generic 退避)
#: を解消する。
COOKIE_SAMESITE: Final[Literal["lax", "strict", "none"]] = "strict"

#: bearer token を運ぶカスタムヘッダ (XHR / CLI 兼用)。
SESSION_TOKEN_HEADER: Final[str] = "X-FL-Token"

#: CSRF ヘッダ名 (Cookie session 利用時の必須ヘッダ)。
CSRF_HEADER: Final[str] = "X-CSRF-Token"

#: OBO 認証ヘッダ (FR-18、Codex CLI 連携)。
OBO_HEADER: Final[str] = "Authorization"
#: OBO scheme プレフィックス。
OBO_SCHEME: Final[str] = "OBO"

#: ダミー遅延 (ms) — NFR-S-17 タイミング攻撃対策。
DUMMY_DELAY_MS: Final[int] = 50

#: cursor pagination TTL (秒)。
CURSOR_TTL_SEC: Final[int] = 300

#: レートリミット (per user × ip × session) の rps バースト。
RATE_LIMIT_DEFAULT_BURST: Final[int] = 30
#: バケット 1 秒あたり補充トークン量。
RATE_LIMIT_DEFAULT_REFILL_PER_SEC: Final[float] = 5.0

__all__ = [
    "COOKIE_SAMESITE",
    "COOKIE_SECURE",
    "CSRF_COOKIE_NAME",
    "CSRF_HEADER",
    "CURSOR_TTL_SEC",
    "DUMMY_DELAY_MS",
    "OBO_HEADER",
    "OBO_SCHEME",
    "RATE_LIMIT_DEFAULT_BURST",
    "RATE_LIMIT_DEFAULT_REFILL_PER_SEC",
    "SESSION_COOKIE_NAME",
    "SESSION_TOKEN_HEADER",
]
