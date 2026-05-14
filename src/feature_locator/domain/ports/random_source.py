"""RandomSource Port (ADR-017)。

cursor のランダム化トークンや、サイドチャネル正規化のための dummy delay 用。
"""

from __future__ import annotations

from typing import Protocol


class RandomSource(Protocol):
    """乱数 Port。"""

    def bytes(self, n: int) -> bytes:
        """暗号学的乱数バイト列。"""
        ...

    def uniform(self, low: float, high: float) -> float:
        """[low, high] の一様分布乱数。"""
        ...
