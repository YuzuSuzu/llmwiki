"""Clock Port (ADR-017、テスト決定論性)。

実時間待ちのテストを排除するため、Clock を Port 化。
本番: ``_UtcClock`` (``datetime.now(UTC)``、tz-aware UTC)
テスト: ``FakeClock`` (手動進行、naive でも aware でも可)

Notes:
    本番実装は **tz-aware UTC** を返す (T24-D / Issue #2)。tz-naive datetime
    の ``.timestamp()`` は POSIX 仕様で「ローカルタイムとして解釈」されるため、
    JST 環境では UTC ベースの外部 authenticator アプリの TOTP と
    9 時間ずれて常に拒否される不具合があった。
    既存テストの ``FakeClock`` は naive で返す実装が残るが、これを
    受け取る ``TotpService`` 側で UTC 解釈を強制する defensive コードを
    持つため、aware/naive いずれでも整合する。
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """時刻 Port。

    本番実装 (``_UtcClock``) は **tz-aware UTC** を返すこと。
    テスト Fake は naive でも可だが、TOTP 等 UTC を要求する経路では
    呼出先が UTC として解釈する。
    """

    def now(self) -> datetime:
        """現在時刻 (UTC) を返す。本番実装は tz-aware UTC を返すこと。"""
        ...

    def monotonic(self) -> float:
        """単調増加クロック (パフォーマンス計測用、秒精度)。"""
        ...
