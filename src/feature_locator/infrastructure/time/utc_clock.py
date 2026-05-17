"""tz-aware UTC `Clock` 実装 + naive↔aware 境界正規化ヘルパ (T24-J)。

本モジュールは ``Clock`` Port (``feature_locator.domain.ports.clock``)
の **唯一** の本番実装を提供する。従来 ``application/admin/auth_services.py``
と ``application/acl_service.py`` に重複定義されていた ``_UtcClock`` を
ここに集約し、tz-aware UTC で統一する (T24-J、Issue P1 #1/#2)。

何故 aware UTC か:
    naive (tz=None) datetime の ``.timestamp()`` は POSIX 仕様で
    「ローカルタイムとして解釈」されるため、JST 環境では UTC 基準の
    外部 TOTP authenticator と 9 時間ずれて常に拒否される不具合があった
    (T24-D で auth 側のみ修正)。本 PR (T24-J) で 7 箇所の残存 naive UTC
    を一掃する。

境界正規化:
    SQLite ``CURRENT_TIMESTAMP`` は naive ISO 文字列 (``YYYY-MM-DD HH:MM:SS``)
    を返すため、過去 DB レコードからパースした datetime は naive のまま。
    本モジュールの ``ensure_aware_utc`` は naive datetime を **UTC として
    解釈** して aware に変換する defensive helper を提供する (T24-D
    `_parse_utc_iso` パターンの一般化)。

参照:
- doc/output/55_t24h_source_audit_report.md P1 #1/#2
- doc/output/54_t24d_totp_timezone_fix.md (auth 側の先行修正)
- doc/output/56_t24j_aware_utc_unification.md (本 PR レポート)
"""

from __future__ import annotations

import time
from datetime import UTC, datetime


def aware_utc_now() -> datetime:
    """**tz-aware UTC** で現在時刻を返す (T24-J 標準)。

    Returns:
        ``datetime`` (tzinfo == UTC)。

    Notes:
        Python 3.12+ では ``datetime.utcnow()`` が deprecated。本関数は
        ``datetime.now(UTC)`` を呼び、Python 3.11 と 3.12 双方で
        DeprecationWarning を出さずに **常に aware UTC** を返す。
    """
    return datetime.now(UTC)


def ensure_aware_utc(value: datetime) -> datetime:
    """naive datetime を **UTC として解釈** して aware に変換する。

    既に aware の場合は **UTC に変換** して返す (タイムゾーン横断時の
    比較を安全にするため)。

    Args:
        value: tz-naive または tz-aware の ``datetime``。

    Returns:
        ``datetime`` (tzinfo == UTC、常に aware)。

    Raises:
        TypeError: ``value`` が ``datetime`` でない場合。

    Notes:
        本 helper は ``L1BitmapCache`` / ``L2AclCache`` の TTL 判定や、
        既存 DB に保存された naive UTC ISO 文字列をパースした後に呼び、
        ``clock.now()`` (aware UTC) との減算で TypeError が出るのを防ぐ。
    """
    if not isinstance(value, datetime):
        raise TypeError(
            f"ensure_aware_utc expected datetime, got {type(value).__name__}"
        )
    if value.tzinfo is None:
        # naive を UTC として解釈 (T24-D 既存パターンと整合)
        return value.replace(tzinfo=UTC)
    # 既に aware: UTC に正規化
    return value.astimezone(UTC)


class UtcClock:
    """``datetime.now(UTC)`` ベースの ``Clock`` Port 実装 (本番、T24-J 集約版)。

    Notes:
        従来 ``application/admin/auth_services._UtcClock`` (T24-D で aware 化済)
        および ``application/acl_service._UtcClock`` (naive のまま放置) に
        重複定義されていたが、本クラスに集約。
        全 caller (auth/acl/hash_chain/audit anchor/wiki/hardening/acl provider)
        は本クラス経由で時刻を取得する。
    """

    def now(self) -> datetime:
        """現在時刻を **tz-aware UTC** で返す。"""
        return aware_utc_now()

    def monotonic(self) -> float:
        """単調増加クロック (秒、パフォーマンス計測用)。"""
        return time.monotonic()
