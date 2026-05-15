"""NFR-O-06: audit queue throughput > 100 events/sec 検証 (T21、Round 1 DR 修正版)。

シナリオ:
    1. ``AuditService.record_event`` を hash chain 連結で N 件記録
    2. PRAGMA synchronous / journal_mode を計測結果に記録 (C-4)
    3. 経過時間から throughput (events/sec) を計算
    4. > 100 events/sec を assert (NFR-O-06)

C-4 / N-4 対応:
    - 計測冒頭で SQLite PRAGMA をログ出力し、レポート JSON にも添付
      (本番 UNC + synchronous=FULL の性能保証は別途必要、と明示)。
    - ``apply_migrations`` を helpers から import し、重複定義を撤去 (N-4)。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from feature_locator.application.audit_service import audit_services_from_db_path
from feature_locator.db.connection import create_app_engine
from tests.benchmark.helpers import (
    apply_migrations,
    collect_environment_metadata,
    get_active_profile,
    write_metrics,
)

logger = logging.getLogger(__name__)

#: NFR-O-06 audit queue throughput 下限 (events/sec)。
NFR_O_06_THROUGHPUT_MIN: float = 100.0


def _log_sqlite_pragmas(db_path: Path) -> dict[str, str | int | None]:
    """C-4 対応: 本番昇格判定材料として PRAGMA を収集・ログ出力する。"""
    engine = create_app_engine(str(db_path))
    out: dict[str, str | int | None] = {}
    with engine.connect() as conn:
        for key in ("journal_mode", "synchronous", "page_size", "busy_timeout"):
            try:
                value = conn.execute(text(f"PRAGMA {key}")).scalar()
                out[key] = value if value is None else str(value)
            except Exception as exc:  # pragma: no cover - 異常時のみ
                logger.warning("PRAGMA %s failed: %s", key, exc)
                out[key] = None
    logger.info("audit benchmark sqlite pragmas: %s", out)
    return out


@pytest.mark.slow
def test_audit_throughput(tmp_path: Path, project_root: Path) -> None:
    """``AuditService.record_event`` の throughput が NFR-O-06 を満たす。"""
    profile = get_active_profile()
    n_events = max(500, profile.request_count)

    db_path = tmp_path / "audit_bench.db"
    apply_migrations(db_path, project_root)  # N-4: helpers 共通化
    pragmas = _log_sqlite_pragmas(db_path)
    services = audit_services_from_db_path(db_path)

    t0 = time.perf_counter()
    for i in range(n_events):
        services.audit_service.record_event(
            action="search",
            user_id=None,
            resource_type="feature",
            resource_id=i % 1_000,
            allowed=True,
            query=f"bench_q_{i}",
            metadata={"i": i, "profile": profile.name},
        )
    elapsed_sec = time.perf_counter() - t0

    throughput = n_events / max(elapsed_sec, 1e-6)
    payload = {
        "nfr_id": "NFR-O-06",
        "limit_throughput_min_eps": NFR_O_06_THROUGHPUT_MIN,
        "events": n_events,
        "elapsed_sec": round(elapsed_sec, 3),
        "throughput_eps": round(throughput, 2),
        "sqlite_pragma": pragmas,
        "environment": collect_environment_metadata(),
        "warnings": [
            "local_nvme_ssd_measurement: 本番 UNC パス + synchronous=FULL では "
            "I/O latency が 10〜100 倍に増大しうる。T22 初週に本番経路で再計測必須。"
        ],
        "pass": throughput > NFR_O_06_THROUGHPUT_MIN,
    }
    write_metrics("NFR-O-06_audit_throughput", profile, payload)

    logger.info(
        "audit throughput: %.2f events/sec (events=%d elapsed=%.2fs pragmas=%s)",
        throughput,
        n_events,
        elapsed_sec,
        pragmas,
    )

    result = services.audit_service.verify_integrity()
    assert result.ok, (
        f"audit chain integrity violated: "
        f"first_broken={result.first_broken_audit_id} "
        f"reason={result.error_message}"
    )

    assert throughput > NFR_O_06_THROUGHPUT_MIN, (
        f"NFR-O-06 violated: throughput={throughput:.2f} events/sec "
        f"(limit > {NFR_O_06_THROUGHPUT_MIN})"
    )
