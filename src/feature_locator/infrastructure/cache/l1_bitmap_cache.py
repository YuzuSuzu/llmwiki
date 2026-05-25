"""L1 Bitmap キャッシュ (T15 Phase 9b、ADR-005、Round 2 DR M-8 でチューニング)。

pyroaring ``BitMap`` を SID 別の可視 file_id 集合キャッシュとして保持する。

- TTL: ``L1_TTL_SECONDS`` (5 分)
- LRU: ``L1_MAX_SIDS`` (既定 500 SID、約 500MB 上限目安、NFR-P-04)
- thundering herd 抑制: ``asyncio.Lock`` + inflight dedupe (spike_05 継承)
- ``Clock`` Port 注入 (ADR-017 テスト決定論性)

Round 2 DR M-8: L1_MAX_SIDS を 100 → 500 に拡張。本番想定 1,000 SID の
ホット集合 (Zipf 上位 50%) を L1 に常駐させ、NFR-P-04 (>95%) を満たすため。
環境変数 ``FL_L1_MAX_SIDS`` で実行時オーバライド可能 (運用調整用)。

参照:
- doc/output/04_architecture.md v0.4 §11
- doc/output/41_t21_dr_round2.md M-8
- tests/spikes/spike_05_l1_cold_start.py / spike_08_l1_bitmap_capacity.py
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from pyroaring import BitMap  # type: ignore[import-not-found]

from feature_locator.domain.ports.clock import Clock
from feature_locator.infrastructure.time.utc_clock import ensure_aware_utc

logger = logging.getLogger(__name__)

#: L1 TTL (秒)、ADR-005 既定 5 分。
L1_TTL_SECONDS: int = 300


def _resolve_default_max_sids() -> int:
    """Round 2 DR M-8: 環境変数 ``FL_L1_MAX_SIDS`` で実行時オーバライド可能。

    既定値 500 は spike_08_l1_bitmap_capacity の RSS 計測に基づく安全圏 (~500MB)。
    """
    raw = os.environ.get("FL_L1_MAX_SIDS")
    if not raw:
        return 500
    try:
        v = int(raw)
        if v <= 0:
            raise ValueError
        return v
    except (TypeError, ValueError):
        logger.warning(
            "invalid FL_L1_MAX_SIDS=%r, fall back to 500 (Round 2 M-8)", raw
        )
        return 500


#: L1 に同居する SID 数の上限 (LRU)、NFR-P-04 メモリ目安 ~500MB。
#: Round 2 M-8: 100 → 500 に拡張。1000 SID 環境ではホット集合の大半を L1 に保持できる。
L1_MAX_SIDS: int = _resolve_default_max_sids()


@dataclass(frozen=True)
class _L1Entry:
    """L1 1 エントリ (BitMap + 投入時刻)。"""

    bitmap: BitMap
    inserted_at: datetime


class L1BitmapCache:
    """SID → BitMap LRU + TTL + inflight dedupe。

    Notes:
        ``get_or_build`` は非同期。ビルド本体は呼出側から ``build_fn`` で
        渡す (依存逆転)。同一 SID の重複ビルド要求は dedupe される。
    """

    def __init__(
        self,
        *,
        clock: Clock,
        ttl_seconds: int = L1_TTL_SECONDS,
        max_sids: int = L1_MAX_SIDS,
    ) -> None:
        """初期化。

        Args:
            clock: ``Clock`` Port 注入 (テスト決定論性)。
            ttl_seconds: 個別エントリの寿命 (秒)。
            max_sids: LRU 上限 (SID 単位)。
        """
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if max_sids <= 0:
            raise ValueError("max_sids must be positive")
        self._clock = clock
        self._ttl = timedelta(seconds=ttl_seconds)
        self._max_sids = max_sids
        self._store: OrderedDict[str, _L1Entry] = OrderedDict()
        self._inflight: dict[str, asyncio.Future[BitMap]] = {}
        self._lock = asyncio.Lock()
        self.dedupe_count: int = 0
        self.evict_count: int = 0
        self.hit_count: int = 0
        self.miss_count: int = 0

    def _is_fresh(self, entry: _L1Entry) -> bool:
        """TTL 内なら ``True``。

        T24-J: 本番 Clock は aware UTC を返すが、テスト ``FakeClock`` が
        naive datetime を返す既存実装も許容するため、
        ``ensure_aware_utc`` で両辺を統一する (aware/naive 比較 TypeError 防止)。
        """
        now_aware = ensure_aware_utc(self._clock.now())
        inserted_aware = ensure_aware_utc(entry.inserted_at)
        return now_aware - inserted_aware < self._ttl

    def get_visible_file_ids(self, sid: str) -> BitMap | None:
        """LRU + TTL の同期検索 (ビルドはしない)。"""
        entry = self._store.get(sid)
        if entry is None:
            self.miss_count += 1
            return None
        if not self._is_fresh(entry):
            # TTL 切れは即時 evict し miss 扱い (Major-T15-3、size() / LRU の精度向上)。
            self._store.pop(sid, None)
            self.miss_count += 1
            self.evict_count += 1
            return None
        # LRU 最新化
        self._store.move_to_end(sid)
        self.hit_count += 1
        return entry.bitmap

    def put(self, sid: str, bitmap: BitMap) -> None:
        """エントリ投入 (LRU 上限超過時は古い側を 1 件 evict)。"""
        now = self._clock.now()
        self._store[sid] = _L1Entry(bitmap=bitmap, inserted_at=now)
        self._store.move_to_end(sid)
        while len(self._store) > self._max_sids:
            self._store.popitem(last=False)
            self.evict_count += 1

    def invalidate(self, sid: str) -> bool:
        """指定 SID を即時削除する。

        Returns:
            実際に削除された場合 ``True``。
        """
        return self._store.pop(sid, None) is not None

    def invalidate_all(self) -> int:
        """全エントリを削除して件数を返す。"""
        n = len(self._store)
        self._store.clear()
        return n

    def size(self) -> int:
        """現在の格納 SID 数。"""
        return len(self._store)

    def total_file_ids(self) -> int:
        """全 SID にまたがる BitMap 内の累積 file_id 件数 (T24-BM-b)。

        L1↔L2 divergence メトリクス (TR-DB-9) の入力。BitMap の `len()` は
        含まれる file_id 数を返すため、これを全 SID で SUM する。

        Notes:
            TTL 切れエントリは含めない。スレッドセーフではないため、
            観測系から呼ぶ場合は race を許容する (前回値で十分)。
        """
        return sum(len(e.bitmap) for e in self._store.values())

    async def get_or_build(
        self,
        sid: str,
        build_fn: Callable[[str], Awaitable[BitMap]],
    ) -> BitMap:
        """SID 用 BitMap を取得。無ければ ``build_fn`` でビルドし put する。

        thundering herd 抑制: 同一 SID の重複呼出は inflight Future を共有。

        Args:
            sid: 対象 SID。
            build_fn: ``async (sid) -> BitMap``、L2/L3 から再構築する関数。

        Returns:
            可視 file_id を保持した ``BitMap``。
        """
        cached = self.get_visible_file_ids(sid)
        if cached is not None:
            return cached

        build_owner = False
        fut_to_wait: asyncio.Future[BitMap]
        async with self._lock:
            # double-check (lock 取得中に他コルーチンが入れた可能性)
            cached2 = self.get_visible_file_ids(sid)
            if cached2 is not None:
                return cached2
            existing = self._inflight.get(sid)
            if existing is not None:
                self.dedupe_count += 1
                fut_to_wait = existing
            else:
                loop = asyncio.get_event_loop()
                fut_to_wait = loop.create_future()
                self._inflight[sid] = fut_to_wait
                build_owner = True

        if not build_owner:
            # dedupe: 既存 Future の結果を待つ
            return await fut_to_wait

        # 自分がビルドオーナ
        try:
            bm = await build_fn(sid)
            self.put(sid, bm)
            fut_to_wait.set_result(bm)
            return bm
        except Exception as exc:
            if not fut_to_wait.done():
                fut_to_wait.set_exception(exc)
            raise
        finally:
            async with self._lock:
                self._inflight.pop(sid, None)
