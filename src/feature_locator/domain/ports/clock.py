"""Clock Port (ADR-017、テスト決定論性)。

実時間待ちのテストを排除するため、Clock を Port 化。
本番: SystemClock (datetime.utcnow)
テスト: FakeClock (手動進行)
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """時刻 Port。"""

    def now(self) -> datetime:
        """現在時刻 (UTC) を返す。"""
        ...

    def monotonic(self) -> float:
        """単調増加クロック (パフォーマンス計測用、秒精度)。"""
        ...
