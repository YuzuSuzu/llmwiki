"""L1/L2 cache の aware/naive 後方互換テスト (T24-J)。

本テストは「DB に過去に保存された naive UTC タイムスタンプ」と
「本番 ``UtcClock`` が返す aware UTC」が混在しても TTL 判定が
TypeError を吐かないことを保証する (Issue P1 #1 の本丸)。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from pyroaring import BitMap  # type: ignore[import-not-found]

from feature_locator.db.raw.acl_repo import AclCacheRecord
from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache
from feature_locator.infrastructure.cache.l2_acl_cache import L2AclCache
from feature_locator.infrastructure.time.utc_clock import UtcClock


@dataclass
class _FakeClockAware:
    """aware UTC を返す Fake (本番 Clock 同型)。"""

    fixed: datetime

    def now(self) -> datetime:
        return self.fixed

    def monotonic(self) -> float:
        return 0.0


@dataclass
class _FakeClockNaive:
    """naive UTC を返す Fake (旧テスト互換)。"""

    fixed: datetime

    def now(self) -> datetime:
        return self.fixed

    def monotonic(self) -> float:
        return 0.0


# ---------------------------------------------------------------------------
# L1: aware clock + naive inserted_at (DB レガシー想定はないが、防御的に確認)
# ---------------------------------------------------------------------------


def test_l1_aware_clock_with_naive_inserted_at_does_not_raise() -> None:
    """aware UTC clock と naive inserted_at が混在しても TTL 判定が壊れない。

    実運用では ``L1BitmapCache.put`` が ``clock.now()`` で inserted_at を
    セットするため通常は同型だが、外部からテスト fixture が naive を
    注入するケース (FakeClock) でも _is_fresh が TypeError を出さないこと
    を保証する。
    """
    aware_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
    naive_inserted = datetime(2026, 5, 17, 9, 59, 0)  # 60 sec ago, naive UTC
    clock = _FakeClockAware(fixed=aware_now)
    cache = L1BitmapCache(clock=clock, ttl_seconds=300, max_sids=10)

    # 内部状態を直接操作: naive inserted_at を持つエントリを差し込み
    from feature_locator.infrastructure.cache.l1_bitmap_cache import _L1Entry

    cache._store["S-1-5-21-X"] = _L1Entry(
        bitmap=BitMap([1, 2, 3]), inserted_at=naive_inserted
    )

    # aware - naive で TypeError が出たら本テストは失敗する
    result = cache.get_visible_file_ids("S-1-5-21-X")
    assert result is not None  # TTL 内 (60s < 300s)


def test_l1_aware_clock_with_naive_inserted_at_expired() -> None:
    """naive inserted_at が TTL を超えていれば miss を返す (aware/naive 混在でも整合)。"""
    aware_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
    naive_inserted = datetime(2026, 5, 17, 9, 0, 0)  # 1 hour ago
    clock = _FakeClockAware(fixed=aware_now)
    cache = L1BitmapCache(clock=clock, ttl_seconds=300, max_sids=10)

    from feature_locator.infrastructure.cache.l1_bitmap_cache import _L1Entry

    cache._store["S-1-5-21-Y"] = _L1Entry(
        bitmap=BitMap([1]), inserted_at=naive_inserted
    )

    result = cache.get_visible_file_ids("S-1-5-21-Y")
    assert result is None  # TTL 切れ (3600s > 300s)


def test_l1_naive_clock_with_aware_inserted_at_does_not_raise() -> None:
    """逆パターン: naive clock + aware inserted_at でも壊れない (対称性確認)。"""
    naive_now = datetime(2026, 5, 17, 10, 0, 0)
    aware_inserted = datetime(2026, 5, 17, 9, 59, 0, tzinfo=UTC)
    clock = _FakeClockNaive(fixed=naive_now)
    cache = L1BitmapCache(clock=clock, ttl_seconds=300, max_sids=10)

    from feature_locator.infrastructure.cache.l1_bitmap_cache import _L1Entry

    cache._store["S-1-5-21-Z"] = _L1Entry(
        bitmap=BitMap([1]), inserted_at=aware_inserted
    )

    result = cache.get_visible_file_ids("S-1-5-21-Z")
    assert result is not None  # 1 min ago, fresh


def test_l1_production_clock_round_trip() -> None:
    """本番 ``UtcClock`` を注入した L1 cache が put → get で fresh を返す
    (実本番経路の最小確認)。"""
    cache = L1BitmapCache(clock=UtcClock(), ttl_seconds=300, max_sids=10)
    cache.put("S-1-5-21-PRD", BitMap([10, 20, 30]))
    got = cache.get_visible_file_ids("S-1-5-21-PRD")
    assert got is not None
    assert list(got) == [10, 20, 30]


# ---------------------------------------------------------------------------
# L2: aware clock + DB から返る naive ISO 文字列
# ---------------------------------------------------------------------------


def _make_l2_record(evaluated_at: str, can_read: bool = True) -> AclCacheRecord:
    """AclCacheRecord を生成 (cache_id / file_id / sid は固定)。"""
    return AclCacheRecord(
        cache_id=1,
        sid="S-1-5-21-X",
        file_id=100,
        can_read=can_read,
        evaluated_at=evaluated_at,
    )


def test_l2_aware_clock_with_naive_db_string_does_not_raise() -> None:
    """SQLite ``CURRENT_TIMESTAMP`` 由来の naive ISO 文字列を aware clock と
    比較しても TypeError が出ない (Issue P1 #1 本丸)。"""
    aware_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
    gw = MagicMock()
    gw.lookup_acl_cache.return_value = {
        100: _make_l2_record("2026-05-17 09:59:00", can_read=True)  # SQLite 形式
    }
    cache = L2AclCache(gw, clock=_FakeClockAware(fixed=aware_now), ttl_seconds=900)

    # aware - naive で TypeError が出たら本テストは失敗
    result = cache.lookup("S-1-5-21-X", 100)
    assert result is True  # TTL 内 (60s < 900s)


def test_l2_aware_clock_with_aware_db_string_iso_offset() -> None:
    """新形式 (aware UTC ISO) も同様に動く (T24-J 以降の新規 row)。"""
    aware_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
    gw = MagicMock()
    gw.lookup_acl_cache.return_value = {
        100: _make_l2_record("2026-05-17T09:59:00+00:00", can_read=True)
    }
    cache = L2AclCache(gw, clock=_FakeClockAware(fixed=aware_now), ttl_seconds=900)

    result = cache.lookup("S-1-5-21-X", 100)
    assert result is True


def test_l2_expired_with_naive_db_string() -> None:
    """naive DB 文字列が TTL を超えていれば miss を返す (TypeError なし)。"""
    aware_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
    gw = MagicMock()
    gw.lookup_acl_cache.return_value = {
        100: _make_l2_record("2026-05-17 08:00:00", can_read=True)  # 2 hr ago
    }
    cache = L2AclCache(gw, clock=_FakeClockAware(fixed=aware_now), ttl_seconds=900)

    result = cache.lookup("S-1-5-21-X", 100)
    assert result is None  # TTL 切れ


@pytest.mark.parametrize(
    "tz_name", ["Asia/Tokyo", "UTC", "America/New_York"]
)
def test_l2_tz_parametrized_does_not_raise(tz_name: str) -> None:
    """サーバ wall clock が任意 TZ の場合でも L2 TTL 判定が aware UTC に正規化される。"""
    from zoneinfo import ZoneInfo

    local_now = datetime(2026, 5, 17, 10, 0, 0, tzinfo=ZoneInfo(tz_name))
    aware_utc_now = local_now.astimezone(UTC)
    # naive DB 値は UTC 解釈される: local TZ から見ても矛盾しないよう、
    # 「now の 1 分前 (UTC)」を naive 文字列にする
    evaluated = (aware_utc_now - timedelta(minutes=1)).replace(tzinfo=None)
    naive_iso = evaluated.isoformat(timespec="seconds").replace("T", " ")

    gw = MagicMock()
    gw.lookup_acl_cache.return_value = {100: _make_l2_record(naive_iso)}
    cache = L2AclCache(
        gw, clock=_FakeClockAware(fixed=aware_utc_now), ttl_seconds=900
    )
    result = cache.lookup("S-1-5-21-X", 100)
    assert result is True  # 1 min ago, fresh in 900s TTL
