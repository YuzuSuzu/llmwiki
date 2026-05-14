"""API 層共通の定数 (T12 Phase 6)。

マジックナンバー定数化規約に従い、ヘッダ名 / Cookie 名 / 遅延量 /
TTL 等を 1 か所に集約する。

参照:
- doc/output/03_api_design.md v0.3 §2 (Headers / Cookies)
- doc/output/01_requirements.md v1.0 NFR-S-17, NFR-S-04
"""

from __future__ import annotations

import os
from typing import Final


def _bool_env(name: str, default: bool) -> bool:
    """環境変数を真偽値として解釈する (``"1"``/``"true"``/``"yes"`` 系を True)。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


#: セッション Cookie 名。
SESSION_COOKIE_NAME: Final[str] = "fl_session"

#: セッション Cookie の ``Secure`` 属性 (本番 HTTPS で True、開発/テストで False)。
#:
#: 環境変数 ``FL_COOKIE_SECURE`` (``1``/``true``/``yes``/``on`` で True) で制御する。
#: 既定値は False (互換 / 開発用)。NFR-S-04 / NFR-S-14 の前提。
COOKIE_SECURE: Final[bool] = _bool_env("FL_COOKIE_SECURE", default=False)

#: セッション Cookie の ``SameSite`` 属性。
COOKIE_SAMESITE: Final[str] = "strict"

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
