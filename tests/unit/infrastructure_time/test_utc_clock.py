"""``infrastructure.time.utc_clock`` の単体テスト (T24-J、Issue P1 #1/#2)。

観点:
    1. ``UtcClock.now()`` は **tz-aware UTC** を返す (本番 Clock 契約)
    2. ``aware_utc_now()`` は ``UtcClock().now()`` と等価
    3. ``ensure_aware_utc`` が naive (UTC 解釈) を aware UTC に変換する
    4. 既に aware の datetime は UTC に正規化される (異 tz 入力)
    5. ``ensure_aware_utc`` が ``datetime`` 以外を拒否する (TypeError)
    6. 旧名 (``application.admin.auth_services._UtcClock`` /
       ``application.acl_service._UtcClock``) が新 ``UtcClock`` の alias であること
       (重複定義解消、後方互換)
    7. ``monotonic()`` は単調増加 (パラメタライズなし、最小契約)
    8. ``datetime.now(TZ).astimezone(UTC)`` 等価の往復が壊れない
       (Asia/Tokyo / UTC / America/New_York パラメタライズ)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from feature_locator.infrastructure.time.utc_clock import (
    UtcClock,
    aware_utc_now,
    ensure_aware_utc,
)

# ---------------------------------------------------------------------------
# 観点 1-2: 本番 Clock 契約
# ---------------------------------------------------------------------------


def test_utc_clock_now_returns_tz_aware_utc() -> None:
    """``UtcClock().now()`` は tz-aware UTC を返す (本番契約、T24-D/T24-J)。"""
    clock = UtcClock()
    now = clock.now()
    assert now.tzinfo is not None, "production clock must return tz-aware datetime"
    assert now.utcoffset() == timedelta(0), "production clock must be UTC offset"


def test_aware_utc_now_is_equivalent_to_clock_now() -> None:
    """``aware_utc_now()`` と ``UtcClock().now()`` は同型の値 (aware UTC)。"""
    a = aware_utc_now()
    b = UtcClock().now()
    assert a.tzinfo == b.tzinfo == UTC
    # 数 ms 以内の差で一致
    assert abs((b - a).total_seconds()) < 1.0


# ---------------------------------------------------------------------------
# 観点 3-4: ensure_aware_utc の正規化
# ---------------------------------------------------------------------------


def test_ensure_aware_utc_promotes_naive_as_utc() -> None:
    """naive datetime は UTC として解釈され aware に昇格する。"""
    naive = datetime(2026, 5, 17, 10, 0, 0)
    aware = ensure_aware_utc(naive)
    assert aware.tzinfo == UTC
    assert aware.replace(tzinfo=None) == naive  # 値は変えない


@pytest.mark.parametrize(
    "tz_name",
    ["Asia/Tokyo", "UTC", "America/New_York", "Europe/London", "Pacific/Honolulu"],
)
def test_ensure_aware_utc_normalizes_other_tz_to_utc(tz_name: str) -> None:
    """既に aware の datetime は UTC に変換される (異 tz 入力でも常に UTC)。"""
    tz = ZoneInfo(tz_name)
    local = datetime(2026, 5, 17, 10, 0, 0, tzinfo=tz)
    aware = ensure_aware_utc(local)
    assert aware.tzinfo == UTC
    # epoch (絶対時刻) は変わらない
    assert aware.timestamp() == local.timestamp()


def test_ensure_aware_utc_rejects_non_datetime() -> None:
    """``datetime`` 以外を渡すと ``TypeError``。"""
    with pytest.raises(TypeError):
        ensure_aware_utc("2026-05-17T10:00:00+00:00")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ensure_aware_utc(123456789)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 観点 5: aware-naive 比較で TypeError が出ないことの保証
# (本 PR の主要動機: 連結時の middleware crash 防止)
# ---------------------------------------------------------------------------


def test_aware_naive_subtraction_without_normalize_raises() -> None:
    """**前提テスト**: 正規化しないと aware - naive は TypeError を吐く。"""
    aware = datetime.now(UTC)
    naive = datetime.now(UTC).replace(tzinfo=None)
    with pytest.raises(TypeError):
        _ = aware - naive


def test_ensure_aware_utc_makes_subtraction_safe() -> None:
    """``ensure_aware_utc`` 経由なら aware/naive 混在でも減算が安全に行える。"""
    aware = datetime.now(UTC)
    naive = aware.replace(tzinfo=None) - timedelta(seconds=10)
    delta = ensure_aware_utc(aware) - ensure_aware_utc(naive)
    assert delta == timedelta(seconds=10)


# ---------------------------------------------------------------------------
# 観点 6: 後方互換 (旧名 alias)
# ---------------------------------------------------------------------------


def test_legacy_alias_auth_services_utc_clock_is_unified() -> None:
    """``application.admin.auth_services._UtcClock`` は ``UtcClock`` の alias。"""
    from feature_locator.application.admin.auth_services import _UtcClock as Auth

    assert Auth is UtcClock


def test_legacy_alias_acl_service_utc_clock_is_unified() -> None:
    """``application.acl_service._UtcClock`` は ``UtcClock`` の alias (T24-J 集約)。"""
    from feature_locator.application.acl_service import _UtcClock as Acl

    assert Acl is UtcClock


# ---------------------------------------------------------------------------
# 観点 7: monotonic
# ---------------------------------------------------------------------------


def test_utc_clock_monotonic_increases() -> None:
    """``monotonic()`` は単調増加 (最小契約)。"""
    clock = UtcClock()
    t1 = clock.monotonic()
    t2 = clock.monotonic()
    assert t2 >= t1


# ---------------------------------------------------------------------------
# 観点 8: 7 箇所 (T24-J 対象) の helper が aware UTC を返す回帰
# ---------------------------------------------------------------------------


def test_application_wiki_service_helper_returns_aware_utc() -> None:
    """``application.wiki_service._utc_now`` は aware UTC を返す (T24-J)。"""
    from feature_locator.application.wiki_service import _utc_now

    now = _utc_now()
    assert now.tzinfo == UTC


def test_application_hardening_service_helper_returns_aware_utc() -> None:
    """``application.hardening_service._utc_now`` は aware UTC を返す (T24-J)。"""
    from feature_locator.application.hardening_service import _utc_now

    now = _utc_now()
    assert now.tzinfo == UTC


def test_infrastructure_audit_hash_chain_helper_returns_aware_utc() -> None:
    """``infrastructure.audit.hash_chain._utc_now`` は aware UTC を返す (T24-J)。"""
    from feature_locator.infrastructure.audit.hash_chain import _utc_now

    now = _utc_now()
    assert now.tzinfo == UTC


def test_infrastructure_audit_anchor_sync_helper_returns_aware_utc() -> None:
    """``infrastructure.audit.anchor_sync._utc_now`` は aware UTC を返す (T24-J)。"""
    from feature_locator.infrastructure.audit.anchor_sync import _utc_now

    now = _utc_now()
    assert now.tzinfo == UTC


def test_infrastructure_acl_ntfs_provider_helper_returns_aware_utc() -> None:
    """``infrastructure.acl.ntfs_acl_provider._utcnow`` は aware UTC を返す (T24-J)。"""
    from feature_locator.infrastructure.acl.ntfs_acl_provider import _utcnow

    now = _utcnow()
    assert now.tzinfo == UTC


def test_infrastructure_acl_fake_provider_helper_returns_aware_utc() -> None:
    """``infrastructure.acl.fake_acl_provider._utcnow`` は aware UTC を返す (T24-J)。"""
    from feature_locator.infrastructure.acl.fake_acl_provider import _utcnow

    now = _utcnow()
    assert now.tzinfo == UTC
