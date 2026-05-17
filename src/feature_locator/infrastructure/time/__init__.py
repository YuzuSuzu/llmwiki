"""時刻ユーティリティ (T24-J Phase: aware UTC 統一)。

本パッケージは `Clock` Port (``domain/ports/clock.py``) の本番実装と
naive/aware datetime の境界正規化ヘルパを 1 箇所に集約する。

参照:
- doc/output/55_t24h_source_audit_report.md P1 #1/#2
- doc/output/56_t24j_aware_utc_unification.md
"""

from feature_locator.infrastructure.time.utc_clock import (
    UtcClock,
    aware_utc_now,
    ensure_aware_utc,
)

__all__ = [
    "UtcClock",
    "aware_utc_now",
    "ensure_aware_utc",
]
