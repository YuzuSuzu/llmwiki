"""トークンバケットによるレート制限 (T12 Phase 6)。

3 軸 (user_id × ip × session_id) で AND 制約。
全軸が許容している場合のみ許可、いずれかが超過したら 429。

設計判断:
    PoC 用に in-memory 実装。本番では Redis 等に置き換え (T22)。
    monotonic 時計を ``Clock`` Port 経由で受けるので決定論テスト可能。

参照:
- doc/output/01_requirements.md v1.0 NFR-S-17
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from feature_locator.api.constants import (
    RATE_LIMIT_DEFAULT_BURST,
    RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
)


@dataclass
class _Bucket:
    """単一軸のトークンバケット。"""

    tokens: float
    last_refill: float


class RateLimiter:
    """3 軸トークンバケット (NFR-S-17)。

    全軸 (``user`` / ``ip`` / ``session``) を AND で評価する。
    1 つでも枯渇すれば拒否、許可時は全軸からトークンを 1 ずつ減算する。
    """

    def __init__(
        self,
        *,
        burst: int = RATE_LIMIT_DEFAULT_BURST,
        refill_per_sec: float = RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
        clock: object | None = None,
    ) -> None:
        """初期化。

        Args:
            burst: バケット容量 (一気に流せる req 数)。
            refill_per_sec: 1 秒あたりの補充量。
            clock: ``monotonic`` 属性を持つ任意の clock (テスト用)。
        """
        self._burst = float(burst)
        self._refill = float(refill_per_sec)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], _Bucket] = {}

    def _now(self) -> float:
        """monotonic 秒。"""
        if self._clock is not None and hasattr(self._clock, "monotonic"):
            return float(self._clock.monotonic())
        return time.monotonic()

    def _take(self, axis: str, key: str, *, now: float) -> bool:
        """1 軸からトークンを 1 取得する。成功で True。"""
        full_key = (axis, key)
        bucket = self._buckets.get(full_key)
        if bucket is None:
            bucket = _Bucket(tokens=self._burst, last_refill=now)
            self._buckets[full_key] = bucket
        elapsed = max(0.0, now - bucket.last_refill)
        bucket.tokens = min(self._burst, bucket.tokens + elapsed * self._refill)
        bucket.last_refill = now
        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True

    def allow(
        self,
        *,
        user_key: str,
        ip_key: str,
        session_key: str,
    ) -> bool:
        """3 軸 AND で許可判定する。

        Args:
            user_key: ユーザ識別子 (anonymous は ``"anon"`` 等)。
            ip_key: クライアント IP。
            session_key: セッション ID (Cookie 不在時は ``"none"``)。

        Returns:
            許可なら True。1 つでも超過していたら False。
        """
        now = self._now()
        with self._lock:
            # AND: 全軸 OK でないと許可しない (peek してから消費する)
            # ピーク用に 3 つを連続消費 → どれか失敗したら巻き戻し
            consumed: list[tuple[str, str]] = []
            for axis, key in (
                ("user", user_key),
                ("ip", ip_key),
                ("session", session_key),
            ):
                if self._take(axis, key, now=now):
                    consumed.append((axis, key))
                else:
                    # 失敗時は既消費分を 1 戻す
                    for caxis, ckey in consumed:
                        b = self._buckets.get((caxis, ckey))
                        if b is not None:
                            b.tokens = min(self._burst, b.tokens + 1.0)
                    return False
            return True

    def reset(self) -> None:
        """全バケットをクリアする (テスト用)。"""
        with self._lock:
            self._buckets.clear()


__all__ = ["RateLimiter"]
