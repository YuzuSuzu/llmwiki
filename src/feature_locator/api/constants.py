"""API 層共通の定数 (T12 Phase 6)。

マジックナンバー定数化規約に従い、ヘッダ名 / Cookie 名 / 遅延量 /
TTL 等を 1 か所に集約する。

参照:
- doc/output/03_api_design.md v0.3 §2 (Headers / Cookies)
- doc/output/01_requirements.md v1.0 NFR-S-17
"""

from __future__ import annotations

from typing import Final

#: セッション Cookie 名。
SESSION_COOKIE_NAME: Final[str] = "fl_session"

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
