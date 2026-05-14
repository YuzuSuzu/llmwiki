"""Spike 04: ネットワーク断シミュレーション + サーキットブレーカ (ローカル PoC).

目的:
    UNC ルート 1 つ停止時の他ルート継続性とサーキットブレーカ動作検証 (NFR-R-07/08).
    FakeBackend で socket.timeout を発生させ、状態遷移を assert する.

合格基準:
    - 連続 3 失敗で open へ遷移 (30 秒以内)
    - 60 秒後に half-open へ自動遷移
    - half-open で 1 回成功すれば closed へ復帰
"""

from __future__ import annotations

import logging
import socket
import time
from dataclasses import dataclass, field
from enum import Enum

import pytest


logger = logging.getLogger(__name__)


pytestmark = [pytest.mark.spike]


class CircuitState(Enum):
    """サーキットブレーカの状態."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class FakeBackend:
    """N 回呼び出し後に socket.timeout を発生する fake.

    Attributes:
        fail_after: 何回呼ばれた後から失敗を始めるか.
        recover_after: 失敗開始後、何回経過したら成功に戻るか.
    """

    def __init__(self, fail_after: int = 0, recover_after: int | None = None) -> None:
        self.fail_after = fail_after
        self.recover_after = recover_after
        self.call_count = 0
        self.fail_count = 0

    def call(self) -> str:
        """模擬呼出. fail_after 後は socket.timeout を raise."""
        self.call_count += 1
        if self.call_count <= self.fail_after:
            return "ok"
        if self.recover_after is not None and self.fail_count >= self.recover_after:
            return "ok"
        self.fail_count += 1
        raise TimeoutError("simulated network partition")


@dataclass
class CircuitBreaker:
    """3 状態サーキットブレーカ.

    Attributes:
        failure_threshold: 連続失敗回数で open へ遷移.
        recovery_timeout: open → half_open までの秒数.
        state: 現状態.
        consecutive_failures: 連続失敗カウンタ.
        opened_at: open になった clock 値.
        transitions: 状態遷移ログ.
    """

    failure_threshold: int = 3
    recovery_timeout: float = 60.0
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    opened_at: float | None = None
    transitions: list[tuple[float, CircuitState, CircuitState]] = field(
        default_factory=list
    )

    def call(self, backend: FakeBackend, now: float) -> str:
        """ガードしながら backend.call() を実行."""
        # OPEN 中で recovery_timeout 経過したら HALF_OPEN へ
        if self.state == CircuitState.OPEN:
            assert self.opened_at is not None
            if now - self.opened_at >= self.recovery_timeout:
                self._transition(CircuitState.HALF_OPEN, now)
            else:
                raise RuntimeError("circuit open")

        try:
            result = backend.call()
        except (TimeoutError, socket.timeout) as exc:
            self.consecutive_failures += 1
            if (
                self.state == CircuitState.CLOSED
                and self.consecutive_failures >= self.failure_threshold
            ):
                self.opened_at = now
                self._transition(CircuitState.OPEN, now)
            elif self.state == CircuitState.HALF_OPEN:
                self.opened_at = now
                self._transition(CircuitState.OPEN, now)
            raise exc
        else:
            if self.state == CircuitState.HALF_OPEN:
                self._transition(CircuitState.CLOSED, now)
            self.consecutive_failures = 0
            return result

    def _transition(self, new_state: CircuitState, now: float) -> None:
        old = self.state
        self.state = new_state
        self.transitions.append((now, old, new_state))
        logger.info("circuit %s → %s at t=%.2f", old.value, new_state.value, now)


def test_circuit_breaker_opens_after_3_failures(fake_clock, write_verdict) -> None:
    """連続 3 失敗で OPEN 状態へ遷移することを検証."""
    backend = FakeBackend(fail_after=0)
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60.0)

    open_at: float | None = None
    for i in range(5):
        fake_clock.advance(1.0)
        try:
            cb.call(backend, now=fake_clock.now())
        except (TimeoutError, socket.timeout):
            pass
        except RuntimeError:
            open_at = fake_clock.now()
            break

    assert cb.state == CircuitState.OPEN, (
        f"3 失敗後に OPEN を期待: actual={cb.state}"
    )
    assert cb.consecutive_failures >= 3
    elapsed_to_open = (cb.opened_at or 0) - 1.0  # 初回呼出時刻
    assert elapsed_to_open <= 30.0, (
        f"open までに {elapsed_to_open}s かかった (上限 30s)"
    )

    write_verdict(
        spike_id="04_open",
        verdict="pass",
        metrics={
            "failures_to_open": cb.consecutive_failures,
            "elapsed_to_open_sec": elapsed_to_open,
            "transitions": len(cb.transitions),
        },
        threshold={"failures_to_open": 3, "operator": "=="},
        rationale=f"連続 3 失敗で OPEN, elapsed={elapsed_to_open:.1f}s",
    )


def test_circuit_breaker_recovers_after_timeout(fake_clock, write_verdict) -> None:
    """recovery_timeout 経過後に HALF_OPEN → 成功で CLOSED へ復帰することを検証."""
    backend = FakeBackend(fail_after=0, recover_after=3)
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60.0)

    # 3 失敗で OPEN
    for _ in range(3):
        fake_clock.advance(1.0)
        try:
            cb.call(backend, now=fake_clock.now())
        except TimeoutError:
            pass
    assert cb.state == CircuitState.OPEN

    # recovery_timeout 経過させる
    fake_clock.advance(61.0)
    # 成功するはず (recover_after=3 既に到達)
    result = cb.call(backend, now=fake_clock.now())

    assert result == "ok"
    assert cb.state == CircuitState.CLOSED
    # 状態遷移ログ: CLOSED → OPEN → HALF_OPEN → CLOSED
    state_path = [t[2] for t in cb.transitions]
    assert state_path == [
        CircuitState.OPEN,
        CircuitState.HALF_OPEN,
        CircuitState.CLOSED,
    ], f"unexpected transition path: {state_path}"

    write_verdict(
        spike_id="04_recover",
        verdict="pass",
        metrics={
            "final_state": cb.state.value,
            "transitions": [t[2].value for t in cb.transitions],
        },
        threshold={"recovery_timeout_sec": 60, "operator": "<="},
        rationale="60 秒タイムアウト後に half_open → closed へ復帰成功",
    )


def test_circuit_breaker_does_not_open_with_intermittent_failures(
    fake_clock, write_verdict
) -> None:
    """失敗が断続的 (連続でない) なら OPEN にならないことを検証."""
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60.0)

    # 失敗 → 成功 → 失敗 → 成功 のパターン (連続でない)
    sequence = [False, True, False, True, False, True]
    for ok in sequence:
        fake_clock.advance(1.0)
        backend = FakeBackend(fail_after=10 if ok else 0)
        try:
            cb.call(backend, now=fake_clock.now())
        except TimeoutError:
            pass

    assert cb.state == CircuitState.CLOSED, "断続失敗で OPEN しないはず"
    write_verdict(
        spike_id="04_intermittent",
        verdict="pass",
        metrics={"final_state": cb.state.value},
        threshold={"final_state": "closed", "operator": "=="},
        rationale="断続失敗は OPEN を発火させない",
    )
