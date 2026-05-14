"""L1BitmapCache 単体テスト (T15 Phase 9b)。

検証項目:
- TTL 切れで miss 扱い
- LRU 上限超過で古い側 evict
- thundering herd: 同一 SID の build dedupe
- Clock 注入で時刻決定論性
"""

from __future__ import annotations

import asyncio

import pytest
from pyroaring import BitMap

from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache

from .conftest import FakeClock


def test_put_then_get_returns_bitmap(fake_clock: FakeClock) -> None:
    """put 直後の get は同じ BitMap を返す。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    bm = BitMap([1, 2, 3])
    cache.put("S-1", bm)
    assert cache.get_visible_file_ids("S-1") == bm
    assert cache.hit_count == 1
    assert cache.miss_count == 0


def test_get_miss_when_absent(fake_clock: FakeClock) -> None:
    """未登録 SID は None。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    assert cache.get_visible_file_ids("S-99") is None
    assert cache.miss_count == 1


def test_ttl_expiry_returns_none(fake_clock: FakeClock) -> None:
    """TTL を超過すると None。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=10, max_sids=10)
    cache.put("S-1", BitMap([7]))
    fake_clock.advance(11)
    assert cache.get_visible_file_ids("S-1") is None


def test_lru_evicts_oldest(fake_clock: FakeClock) -> None:
    """max_sids 超過で最も古い SID が evict。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=2)
    cache.put("S-1", BitMap([1]))
    cache.put("S-2", BitMap([2]))
    cache.put("S-3", BitMap([3]))  # S-1 が evict されるはず
    assert cache.get_visible_file_ids("S-1") is None
    assert cache.get_visible_file_ids("S-2") is not None
    assert cache.get_visible_file_ids("S-3") is not None
    assert cache.evict_count == 1


def test_lru_recency_updates_on_get(fake_clock: FakeClock) -> None:
    """get で LRU 位置が最新化される。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=2)
    cache.put("S-1", BitMap([1]))
    cache.put("S-2", BitMap([2]))
    cache.get_visible_file_ids("S-1")  # S-1 を最新化
    cache.put("S-3", BitMap([3]))  # S-2 が evict
    assert cache.get_visible_file_ids("S-1") is not None
    assert cache.get_visible_file_ids("S-2") is None


def test_invalidate_removes_entry(fake_clock: FakeClock) -> None:
    """invalidate で 1 件削除。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    cache.put("S-1", BitMap([1]))
    assert cache.invalidate("S-1") is True
    assert cache.invalidate("S-1") is False  # 2 回目は False


def test_invalidate_all_clears(fake_clock: FakeClock) -> None:
    """invalidate_all で全削除。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    cache.put("S-1", BitMap([1]))
    cache.put("S-2", BitMap([2]))
    assert cache.invalidate_all() == 2
    assert cache.size() == 0


def test_invalid_ttl_raises(fake_clock: FakeClock) -> None:
    """ttl_seconds<=0 は ValueError。"""
    with pytest.raises(ValueError):
        L1BitmapCache(clock=fake_clock, ttl_seconds=0)
    with pytest.raises(ValueError):
        L1BitmapCache(clock=fake_clock, max_sids=0)


@pytest.mark.asyncio
async def test_get_or_build_calls_build_fn_once(fake_clock: FakeClock) -> None:
    """get_or_build はキャッシュ無しなら build_fn を呼び、put する。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    calls: list[str] = []

    async def builder(sid: str) -> BitMap:
        calls.append(sid)
        return BitMap([sid_int(sid)])

    bm = await cache.get_or_build("S-1", builder)
    assert 1 in bm
    bm2 = await cache.get_or_build("S-1", builder)  # 2 回目はキャッシュヒット
    assert bm == bm2
    assert calls == ["S-1"]  # build_fn は 1 回のみ


@pytest.mark.asyncio
async def test_get_or_build_dedupes_concurrent(fake_clock: FakeClock) -> None:
    """同時 100 リクエスト中、同一 SID は build_fn 1 回のみ (thundering herd)。"""
    cache = L1BitmapCache(clock=fake_clock, ttl_seconds=300, max_sids=10)
    build_calls = 0

    async def slow_builder(sid: str) -> BitMap:
        nonlocal build_calls
        build_calls += 1
        await asyncio.sleep(0.05)
        return BitMap([99])

    results = await asyncio.gather(
        *(cache.get_or_build("S-1", slow_builder) for _ in range(50))
    )
    assert all(99 in bm for bm in results)
    assert build_calls == 1
    assert cache.dedupe_count >= 1


def sid_int(sid: str) -> int:
    """``S-N`` -> int (テストヘルパ)。"""
    return int(sid.split("-")[-1])
