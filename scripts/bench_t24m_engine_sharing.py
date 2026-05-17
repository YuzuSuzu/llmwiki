"""T24-M Engine 共有化のベンチマーク。

改修前 (各 service が個別に ``create_app_engine``) と
改修後 (AppContainer が 1 engine を全 service に共有) の
AppContainer 起動時間 + daily 全体の擬似実行時間を測定する。

実行:
    PYTHONUTF8=1 .venv/Scripts/python scripts/bench_t24m_engine_sharing.py
"""

from __future__ import annotations

import json
import os
import statistics
import tempfile
import time
from collections.abc import Callable
from pathlib import Path


def _make_tmp_db() -> str:
    """ベンチ用に空 sqlite ファイルを用意する。"""
    tmpdir = Path(tempfile.mkdtemp(prefix="t24m_bench_"))
    return str(tmpdir / "index.db")


def _bench(label: str, fn: Callable[[], None], *, rounds: int = 5) -> dict[str, float]:
    """1 関数を ``rounds`` 回計測して min / median / mean を返す。"""
    samples: list[float] = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - t0)
    return {
        "label": label,
        "min_sec": round(min(samples), 6),
        "median_sec": round(statistics.median(samples), 6),
        "mean_sec": round(statistics.mean(samples), 6),
        "rounds": rounds,
    }


def _build_container_old(db_path: str) -> None:
    """改修前相当: 各 service が個別に ``create_app_engine`` を呼ぶ。"""
    from feature_locator.application.acl_service import acl_services_from_db_path
    from feature_locator.application.admin.auth_services import (
        auth_services_from_db_path,
    )
    from feature_locator.application.admin.user_admin_service import UserAdminService
    from feature_locator.application.audit_service import audit_services_from_db_path
    from feature_locator.application.impact_service import impact_service_from_db_path
    from feature_locator.application.search.search_service import (
        search_service_from_db_path,
    )

    auth = auth_services_from_db_path(db_path)
    acl = acl_services_from_db_path(db_path)
    audit = audit_services_from_db_path(db_path)
    UserAdminService.from_db_path(db_path)
    impact_service_from_db_path(db_path, acl_query_service=acl.query_service)
    search_service_from_db_path(db_path)
    _ = auth  # keep ref
    _ = audit


def _build_container_new(db_path: str) -> None:
    """改修後: AppContainer が 1 engine を共有する。"""
    from feature_locator.api.app import _build_container

    _build_container(db_path)


def _daily_phase_old(db_path: str) -> None:
    """改修前相当: phase ごとに ``from_config_path`` を 6 回呼ぶ (config も 6 回 load)。"""
    from feature_locator.application.converter_service import ConverterService
    from feature_locator.application.extractor_service import ExtractorService
    from feature_locator.application.scanner_service import ScannerService
    from feature_locator.application.similarity_service import SimilarityService
    from feature_locator.application.wiki_service import WikiService

    cfg_path = Path("config/default.yaml").resolve()

    # 6 phase 分の service factory 呼び出し (run_once() は重いので除外)。
    # 「engine 生成 + config パース」のオーバヘッドだけを純粋に測る。
    ScannerService.from_config_path(cfg_path, db_path=db_path)
    ConverterService.from_config_path(cfg_path, db_path=db_path)
    ExtractorService.from_config_path(cfg_path, db_path=db_path)
    ExtractorService.from_config_path(cfg_path, db_path=db_path)  # index
    SimilarityService.from_config_path(cfg_path, db_path=db_path)
    WikiService.from_config_path(cfg_path, db_path=db_path)


def _daily_phase_new(db_path: str) -> None:
    """改修後: 1 度だけ Config + Engine を作って 6 phase の factory を回す。"""
    from feature_locator.application.converter_service import ConverterService
    from feature_locator.application.extractor_service import ExtractorService
    from feature_locator.application.scanner_service import ScannerService
    from feature_locator.application.similarity_service import SimilarityService
    from feature_locator.application.wiki_service import WikiService
    from feature_locator.config import load_config
    from feature_locator.db.connection import create_app_engine

    cfg_path = Path("config/default.yaml").resolve()
    cfg = load_config(cfg_path)
    engine = create_app_engine(db_path)

    ScannerService.from_engine(cfg, engine, db_path=db_path)
    ConverterService.from_engine(cfg, engine, db_path=db_path)
    ExtractorService.from_engine(cfg, engine, db_path=db_path)
    ExtractorService.from_engine(cfg, engine, db_path=db_path)
    SimilarityService.from_engine(cfg, engine, db_path=db_path)
    WikiService.from_engine(cfg, engine, db_path=db_path)


def main() -> None:
    """ベンチを順番に実行して JSON を出力する。"""
    os.environ.setdefault("PYTHONUTF8", "1")

    # AppContainer 起動
    db1 = _make_tmp_db()
    db2 = _make_tmp_db()

    # ウォームアップ (import + JIT-like effects)
    _build_container_old(db1)
    _build_container_new(db2)

    container_old = _bench(
        "container_build_old (per-service engine)",
        lambda: _build_container_old(_make_tmp_db()),
    )
    container_new = _bench(
        "container_build_new (shared engine)",
        lambda: _build_container_new(_make_tmp_db()),
    )

    # daily phase factory loop
    db3 = _make_tmp_db()
    db4 = _make_tmp_db()
    _daily_phase_old(db3)
    _daily_phase_new(db4)

    daily_old = _bench(
        "daily_phase_factory_old (config*6 + engine*6)",
        lambda: _daily_phase_old(_make_tmp_db()),
    )
    daily_new = _bench(
        "daily_phase_factory_new (config*1 + engine*1)",
        lambda: _daily_phase_new(_make_tmp_db()),
    )

    result = {
        "container": {
            "old": container_old,
            "new": container_new,
            "speedup_x": round(container_old["median_sec"] / container_new["median_sec"], 2),
        },
        "daily_phase_factory": {
            "old": daily_old,
            "new": daily_new,
            "speedup_x": round(daily_old["median_sec"] / daily_new["median_sec"], 2),
        },
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
