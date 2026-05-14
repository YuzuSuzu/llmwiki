"""ACL 単体テスト 共通 fixtures (T15 Phase 9b)。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest


class FakeClock:
    """テスト用 Clock (手動で進める、ADR-017)。"""

    def __init__(self, start: datetime | None = None) -> None:
        """Args: start: 初期時刻、未指定なら 2026-01-01 00:00。"""
        self._now = start or datetime(2026, 1, 1, 0, 0, 0)

    def now(self) -> datetime:
        """現在時刻 (固定 / 手動進行)。"""
        return self._now

    def monotonic(self) -> float:
        """単調増加 (秒)、now を秒換算。"""
        return self._now.timestamp()

    def advance(self, seconds: float) -> None:
        """``seconds`` 秒だけ前進させる。"""
        self._now += timedelta(seconds=seconds)


@pytest.fixture
def fake_clock() -> FakeClock:
    """新しい ``FakeClock`` を返す。"""
    return FakeClock()
