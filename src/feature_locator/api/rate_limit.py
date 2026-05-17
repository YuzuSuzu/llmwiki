"""トークンバケットによるレート制限 (T12 Phase 6 + T24-N TTL eviction)。

3 軸 (user_id × ip × session_id) で AND 制約。
全軸が許容している場合のみ許可、いずれかが超過したら 429。

設計判断:
    PoC 用に in-memory 実装。本番では Redis 等に置き換え (T22)。
    monotonic 時計を ``Clock`` Port 経由で受けるので決定論テスト可能。

T24-N (memory leak 対策):
    user_key × ip_key × session_key の組合せで bucket が永続蓄積される
    問題に対し、以下 2 段階の eviction を導入する:

    1. **TTL idle eviction**: ``BUCKET_TTL_SEC`` (既定 300 秒) 以上
       アクセスがない bucket を削除する。``_take()`` 呼び出し時に
       ``GC_PROBABILITY`` (既定 1/100) の確率で全スキャンする。
    2. **Capacity LRU eviction**: bucket 件数が ``MAX_BUCKETS``
       (既定 10,000) を超えたら ``last_seen`` が古い順に削除する
       (削減目標 = ``MAX_BUCKETS * 0.9`` 件まで縮小)。

    threading.Timer や別スレッドは使わず、決定論テスト容易性を優先する。
    GC は ``_lock`` の中で実行され、並列 ``allow`` との race-free が保証される。

参照:
- doc/output/01_requirements.md v1.0 NFR-S-17
- doc/output/55_t24h_source_audit_report.md P2 #1
- doc/output/57_t24n_rate_limit_ttl.md (本 PR レポート)
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass

from feature_locator.api.constants import (
    RATE_LIMIT_DEFAULT_BURST,
    RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
)

logger = logging.getLogger(__name__)

#: bucket idle TTL (秒)。これより長くアクセスのない bucket は GC で削除される。
#: 既定 300 秒 (5 分) = NFR-S-17 でカバーしたい "1 分以内の burst" の十分外側。
DEFAULT_BUCKET_TTL_SEC: float = 300.0

#: bucket 件数上限。超過時は LRU で MAX_BUCKETS * RETAIN_RATIO まで削減する。
DEFAULT_MAX_BUCKETS: int = 10_000

#: capacity eviction 後に残す比率 (削減目標)。
#: 1.0 を割ったら eviction loop を抑えるため十分小さく取る。
_CAPACITY_RETAIN_RATIO: float = 0.9

#: 確率的 GC trigger 分母。``_take`` 呼び出し 1 回ごとに ``1/GC_PROBABILITY_INV``
#: の確率で全スキャン idle eviction を行う。
DEFAULT_GC_PROBABILITY_INV: int = 100


@dataclass
class _Bucket:
    """単一軸のトークンバケット (T24-N: ``last_seen`` 追加)。"""

    tokens: float
    last_refill: float
    last_seen: float


class RateLimiter:
    """3 軸トークンバケット (NFR-S-17) + TTL eviction (T24-N)。

    全軸 (``user`` / ``ip`` / ``session``) を AND で評価する。
    1 つでも枯渇すれば拒否、許可時は全軸からトークンを 1 ずつ減算する。

    Memory 管理:
        ``_take`` 呼び出しごとに ``last_seen`` を更新し、確率的 GC で
        ``bucket_ttl_sec`` を超えた idle bucket を削除する。さらに
        bucket 件数が ``max_buckets`` を超えたら LRU で縮小する。

    Thread safety:
        全変更操作は ``_lock`` 保護下で行う。GC も同 lock の中で実行され、
        ``_take`` / ``allow`` と並列実行されてもデータ競合が起きない。
    """

    def __init__(
        self,
        *,
        burst: int = RATE_LIMIT_DEFAULT_BURST,
        refill_per_sec: float = RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
        clock: object | None = None,
        bucket_ttl_sec: float = DEFAULT_BUCKET_TTL_SEC,
        max_buckets: int = DEFAULT_MAX_BUCKETS,
        gc_probability_inv: int = DEFAULT_GC_PROBABILITY_INV,
        rng: random.Random | None = None,
    ) -> None:
        """初期化。

        Args:
            burst: バケット容量 (一気に流せる req 数)。
            refill_per_sec: 1 秒あたりの補充量。
            clock: ``monotonic`` 属性を持つ任意の clock (テスト用)。
            bucket_ttl_sec: idle bucket の TTL (秒)。
            max_buckets: bucket 数上限。超過したら LRU eviction。
            gc_probability_inv: 確率的 GC の分母。``_take`` 1 回あたり
                ``1/N`` の確率で idle eviction する。
                0 以下を指定すると GC trigger は無効化される (テスト用)。
            rng: 確率判定用 RNG (テストで決定論化するため DI 可能)。

        Raises:
            ValueError: ``bucket_ttl_sec`` が負、``max_buckets`` が 1 未満。
        """
        if bucket_ttl_sec < 0:
            raise ValueError(f"bucket_ttl_sec must be >= 0, got {bucket_ttl_sec}")
        if max_buckets < 1:
            raise ValueError(f"max_buckets must be >= 1, got {max_buckets}")
        self._burst = float(burst)
        self._refill = float(refill_per_sec)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], _Bucket] = {}
        self._bucket_ttl_sec = float(bucket_ttl_sec)
        self._max_buckets = int(max_buckets)
        self._gc_probability_inv = int(gc_probability_inv)
        # ruff S311 抑止: rate limit GC trigger は暗号用途ではなく、確率的負荷分散用。
        self._rng = rng if rng is not None else random.Random()  # noqa: S311
        # メトリクス
        self._eviction_count_total: int = 0

    # ------------------------------------------------------------------
    # public API (既存互換)
    # ------------------------------------------------------------------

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
                    self._maybe_gc(now)
                    return False
            self._maybe_gc(now)
            return True

    def reset(self) -> None:
        """全バケットをクリアする (テスト用)。"""
        with self._lock:
            self._buckets.clear()
            self._eviction_count_total = 0

    # ------------------------------------------------------------------
    # public 監視 API (T24-N)
    # ------------------------------------------------------------------

    def bucket_count(self) -> int:
        """現在保持中の bucket 件数を返す (監視・テスト用)。"""
        with self._lock:
            return len(self._buckets)

    def eviction_count(self) -> int:
        """累積 eviction 件数を返す (監視・テスト用)。"""
        with self._lock:
            return self._eviction_count_total

    def evict_idle_now(self) -> int:
        """idle eviction を即時実行する (運用 / テスト用)。

        Returns:
            削除した bucket 数。
        """
        now = self._now()
        with self._lock:
            return self._evict_idle_locked(now)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> float:
        """monotonic 秒。"""
        if self._clock is not None and hasattr(self._clock, "monotonic"):
            return float(self._clock.monotonic())
        return time.monotonic()

    def _take(self, axis: str, key: str, *, now: float) -> bool:
        """1 軸からトークンを 1 取得する。成功で True。

        Note:
            ``last_seen`` を毎回更新するため、生き続けている bucket は
            idle eviction の対象にならない (LRU 制約の対象にはなる)。
        """
        full_key = (axis, key)
        bucket = self._buckets.get(full_key)
        if bucket is None:
            bucket = _Bucket(tokens=self._burst, last_refill=now, last_seen=now)
            self._buckets[full_key] = bucket
        else:
            bucket.last_seen = now
        elapsed = max(0.0, now - bucket.last_refill)
        bucket.tokens = min(self._burst, bucket.tokens + elapsed * self._refill)
        bucket.last_refill = now
        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True

    def _maybe_gc(self, now: float) -> None:
        """必要なら idle eviction → capacity eviction の順で実行する。

        ``_lock`` 保持中に呼ばれることを想定。

        順序選択の理由:
            先に idle eviction を試すことで、まず非アクティブ bucket を
            削除し、それで bucket 数が ``max_buckets`` 以下に収まれば
            O(N log N) の capacity eviction を回避できる。両方走るのは
            短期間に多数の bucket を生成して埋め尽くす最悪ケースのみ。
        """
        # idle eviction は確率的 trigger (低コストの線形スキャン)。
        if self._gc_probability_inv > 0:
            # randrange(N) == 0 で 1/N 確率
            if self._rng.randrange(self._gc_probability_inv) == 0:
                self._evict_idle_locked(now)
        # capacity eviction は idle 後でもなお超過していたら強制実行 (上限ガード)。
        if len(self._buckets) > self._max_buckets:
            self._evict_capacity_locked(now)

    def _evict_idle_locked(self, now: float) -> int:
        """idle bucket を削除する。``_lock`` 保持中に呼ぶこと。

        Returns:
            削除件数。
        """
        ttl = self._bucket_ttl_sec
        threshold = now - ttl
        # dict をイテレートしながら削除できないので一旦キーを集める。
        # strict less than: ``last_seen < threshold`` を使うことで、
        # TTL=0 や、たった今 ``_take`` で touch した bucket
        # (``last_seen == now``) を誤削除しないことを保証する。
        stale_keys = [
            k for k, b in self._buckets.items() if b.last_seen < threshold
        ]
        for k in stale_keys:
            del self._buckets[k]
        evicted = len(stale_keys)
        if evicted > 0:
            self._eviction_count_total += evicted
            logger.info(
                "rate_limit.bucket_eviction",
                extra={
                    "event": "rate_limit.bucket_eviction",
                    "evicted": evicted,
                    "remaining": len(self._buckets),
                    "reason": "idle",
                    "ttl_sec": ttl,
                },
            )
        return evicted

    def _evict_capacity_locked(self, now: float) -> int:
        """LRU で bucket 数を ``max_buckets * RETAIN_RATIO`` まで縮小する。

        ``_lock`` 保持中に呼ぶこと。

        Returns:
            削除件数。
        """
        target = max(1, int(self._max_buckets * _CAPACITY_RETAIN_RATIO))
        current = len(self._buckets)
        if current <= target:
            return 0
        to_remove = current - target
        # last_seen 昇順 (古い順) に並べて先頭 to_remove 件を削除
        sorted_items = sorted(
            self._buckets.items(), key=lambda kv: kv[1].last_seen
        )
        victims = sorted_items[:to_remove]
        for k, _b in victims:
            del self._buckets[k]
        evicted = len(victims)
        self._eviction_count_total += evicted
        logger.info(
            "rate_limit.bucket_eviction",
            extra={
                "event": "rate_limit.bucket_eviction",
                "evicted": evicted,
                "remaining": len(self._buckets),
                "reason": "capacity",
                "max_buckets": self._max_buckets,
            },
        )
        return evicted


__all__ = [
    "DEFAULT_BUCKET_TTL_SEC",
    "DEFAULT_GC_PROBABILITY_INV",
    "DEFAULT_MAX_BUCKETS",
    "RateLimiter",
]
