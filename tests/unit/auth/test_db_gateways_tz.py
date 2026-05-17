"""glue 層 ``db_gateways`` の datetime 復元タイムゾーン検証 (T24-D)。

旧 ``_UtcClock`` (T24-D 以前) は naive UTC を返していたため、DB には
オフセット無し ISO8601 文字列 (``2026-05-17T12:00:00``) で保存されている。
T24-D 以降の ``Clock.now()`` (aware UTC) と比較する際に
``TypeError: can't compare offset-naive and offset-aware datetimes`` が
発生しないよう、glue 層 ``_parse_utc_iso`` が naive を **UTC として**
aware 化することを担保する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from feature_locator.auth.db_gateways import _parse_utc_iso


def test_parse_utc_iso_naive_is_treated_as_utc() -> None:
    """オフセット無し ISO は UTC として aware 化される (後方互換)。"""
    dt = _parse_utc_iso("2026-05-17T12:00:00")
    assert dt.tzinfo is not None
    assert dt.utcoffset() == timedelta(0)
    assert dt == datetime(2026, 5, 17, 12, 0, 0, tzinfo=UTC)


def test_parse_utc_iso_offset_zero_kept() -> None:
    """オフセット ``+00:00`` 付き ISO はそのまま UTC aware で返る。"""
    dt = _parse_utc_iso("2026-05-17T12:00:00+00:00")
    assert dt == datetime(2026, 5, 17, 12, 0, 0, tzinfo=UTC)


def test_parse_utc_iso_non_utc_offset_normalized_to_utc() -> None:
    """非 UTC オフセット付き ISO は UTC へ正規化される。"""
    # 2026-05-17 21:00:00+09:00 == 2026-05-17 12:00:00 UTC
    dt = _parse_utc_iso("2026-05-17T21:00:00+09:00")
    assert dt == datetime(2026, 5, 17, 12, 0, 0, tzinfo=UTC)
    assert dt.utcoffset() == timedelta(0)


def test_parse_utc_iso_comparable_with_aware_clock_now() -> None:
    """旧 row (naive) と新 Clock (aware) を比較しても TypeError にならない。"""
    from feature_locator.application.admin.auth_services import _UtcClock

    legacy_naive_iso = "2026-05-17T12:00:00"
    expires_at = _parse_utc_iso(legacy_naive_iso)
    now = _UtcClock().now()
    # 比較で例外が出ない (両方 aware) ことを担保
    _ = expires_at <= now
    _ = expires_at > now


def test_parse_utc_iso_invalid_raises_value_error() -> None:
    """不正な ISO 文字列は ``ValueError`` を伝播する (フォールバック禁止)。"""
    with pytest.raises(ValueError):
        _parse_utc_iso("not-an-iso-date")
