"""``RateLimiter`` 単体テスト (T12 Phase 6 / NFR-S-17)。"""

from __future__ import annotations

import pytest

from feature_locator.api.rate_limit import RateLimiter


class _FakeClock:
    """テスト用 monotonic clock。"""

    def __init__(self, *, start: float = 1000.0) -> None:
        self.t = start

    def monotonic(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


def test_burst_then_deny() -> None:
    """burst を消費したあとは拒否される。"""
    clock = _FakeClock()
    limiter = RateLimiter(burst=3, refill_per_sec=0.0, clock=clock)
    for _ in range(3):
        assert limiter.allow(
            user_key="u", ip_key="127.0.0.1", session_key="s"
        )
    assert not limiter.allow(
        user_key="u", ip_key="127.0.0.1", session_key="s"
    )


def test_refill_recovers_capacity() -> None:
    """時間経過で補充される。"""
    clock = _FakeClock()
    limiter = RateLimiter(burst=2, refill_per_sec=1.0, clock=clock)
    for _ in range(2):
        assert limiter.allow(user_key="u", ip_key="i", session_key="s")
    assert not limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(2.0)
    assert limiter.allow(user_key="u", ip_key="i", session_key="s")


def test_independent_axes_isolated() -> None:
    """3 軸はそれぞれ独立に動く。"""
    clock = _FakeClock()
    limiter = RateLimiter(burst=2, refill_per_sec=0.0, clock=clock)
    # user_a 消費
    for _ in range(2):
        assert limiter.allow(
            user_key="user_a", ip_key="ip_a", session_key="sess_a"
        )
    # user_b は別軸 (user) なので OK だが ip_a と sess_a が消費済 → 拒否
    # → 3 軸 AND の特性確認
    assert not limiter.allow(
        user_key="user_b", ip_key="ip_a", session_key="sess_a"
    )


def test_any_axis_exhaustion_denies_request() -> None:
    """1 軸が枯渇すれば AND 全体は拒否。"""
    clock = _FakeClock()
    limiter = RateLimiter(burst=1, refill_per_sec=0.0, clock=clock)
    # 共有 IP を 1 回消費
    assert limiter.allow(user_key="u1", ip_key="shared", session_key="s1")
    # 別 user / session でも IP 軸が枯渇しているので拒否
    assert not limiter.allow(
        user_key="u2", ip_key="shared", session_key="s2"
    )


def test_reset_clears_buckets() -> None:
    """``reset`` で内部状態がクリアされる。"""
    clock = _FakeClock()
    limiter = RateLimiter(burst=1, refill_per_sec=0.0, clock=clock)
    assert limiter.allow(user_key="u", ip_key="i", session_key="s")
    assert not limiter.allow(user_key="u", ip_key="i", session_key="s")
    limiter.reset()
    assert limiter.allow(user_key="u", ip_key="i", session_key="s")


def test_invalid_burst_rejected() -> None:
    """min_delay 等の不正値はエラーにすべき (今回は burst を許容)。"""
    # burst が 0 でも作れる (実用上は意味なし、防御テストのみ)
    clock = _FakeClock()
    limiter = RateLimiter(burst=0, refill_per_sec=0.0, clock=clock)
    assert not limiter.allow(user_key="u", ip_key="i", session_key="s")
    with pytest.raises(TypeError):
        # type-check 上は通すが、float() 不可な値を渡すと TypeError
        RateLimiter(burst=object(), refill_per_sec=0.0, clock=clock)  # type: ignore[arg-type]
