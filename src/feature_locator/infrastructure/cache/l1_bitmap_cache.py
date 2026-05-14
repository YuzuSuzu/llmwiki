"""L1 Bitmap キャッシュ (T15 Phase 9b、ADR-005)。

pyroaring ``BitMap`` を SID 別の可視 file_id 集合キャッシュとして保持する。

- TTL: ``L1_TTL_SECONDS`` (5 分)
- LRU: ``L1_MAX_SIDS`` (100 SID、約 100MB 上限目安、NFR-P-04)
- thundering herd 抑制: ``asyncio.Lock`` + inflight dedupe (spike_05 継承)
- ``Clock`` Port 注入 (ADR-017 テスト決定論性)

参照:
- doc/output/04_architecture.md v0.4 §11
- tests/spikes/spike_05_l1_cold_start.py / spike_08_l1_bitmap_capacity.py
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from pyroaring import BitMap  # type: ignore[import-not-found]

from feature_locator.domain.ports.clock import Clock

logger = logging.getLogger(__name__)

#: L1 TTL (秒)、ADR-005 既定 5 分。
L1_TTL_SECONDS: int = 300

#: L1 に同居する SID 数の上限 (LRU)、NFR-P-04 メモリ目安 100MB。
L1_MAX_SIDS: int = 100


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
        """TTL 内なら ``True``。"""
        return self._clock.now() - entry.inserted_at < self._ttl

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
