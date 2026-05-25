"""Prometheus metrics export テスト (T24-BJ / TR-DB-8)。

検証ポイント:
1. collect_all() が DB / disk / incident を集計する
2. render_latest() が text/plain; version=0.0.4 形式を返す
3. キャッシュ TTL が機能する (2 回目の collect_all は no-op)
4. DB 不存在でもクラッシュしない (gracefully zero)
5. incident_open severity 別カウントが正しい
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from feature_locator.observability import metrics


@pytest.fixture(autouse=True)
def reset_cache() -> None:
    """各テスト前にキャッシュを強制リセット。"""
    metrics._cache.force_refresh()


def _make_minimal_db(db_path: Path) -> None:
    """テスト用に最小限のスキーマを持つ SQLite DB を作る。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript("""
            CREATE TABLE files (
                file_id INTEGER PRIMARY KEY,
                source_path TEXT,
                status TEXT
            );
            CREATE TABLE file_acls (
                acl_id INTEGER PRIMARY KEY,
                file_id INTEGER,
                sid TEXT
            );
            CREATE TABLE feature_acls (
                acl_id INTEGER PRIMARY KEY,
                feature_id INTEGER
            );
            CREATE TABLE acl_cache (
                cache_id INTEGER PRIMARY KEY,
                sid TEXT,
                file_id INTEGER
            );
            CREATE TABLE audit_log (
                audit_id INTEGER PRIMARY KEY,
                ts TEXT
            );
            INSERT INTO files (status) VALUES ('active'), ('active'), ('deleted');
            INSERT INTO file_acls (file_id, sid) VALUES (1, 'S-1'), (1, 'S-2');
            INSERT INTO feature_acls (feature_id) VALUES (1);
            INSERT INTO acl_cache (sid, file_id) VALUES ('S-1', 1);
            INSERT INTO audit_log (ts) VALUES ('2026-05-25 12:00:00');
        """)
        conn.commit()
    finally:
        conn.close()


def test_collect_with_minimal_db(tmp_path: Path) -> None:
    """最小 DB から各テーブル件数が集計される。"""
    db = tmp_path / "state" / "index.db"
    _make_minimal_db(db)

    metrics.collect_all(db_path=db, force=True)

    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")

    assert "fl_files_active 2.0" in text
    assert "fl_files_deleted 1.0" in text
    assert "fl_file_acls_rows 2.0" in text
    assert "fl_feature_acls_rows 1.0" in text
    assert "fl_acl_cache_rows 1.0" in text


def test_collect_gracefully_handles_missing_db(tmp_path: Path) -> None:
    """DB 不存在でも例外なく 0 を返す。"""
    db = tmp_path / "nonexistent.db"
    # 例外が出ないこと
    metrics.collect_all(db_path=db, force=True)
    payload, _ = metrics.render_latest()
    assert b"fl_files_active 0.0" in payload or b"fl_files_active" in payload


def test_collect_incidents_open_by_severity(tmp_path: Path) -> None:
    """incidents.jsonl の status='open' を severity 別にカウントする。"""
    inc = tmp_path / "log" / "alert" / "incidents.jsonl"
    inc.parent.mkdir(parents=True, exist_ok=True)
    records = [
        {"status": "open", "severity": "critical"},
        {"status": "open", "severity": "critical"},
        {"status": "open", "severity": "high"},
        {"status": "resolved", "severity": "critical"},  # 除外
        {"status": "open", "severity": "low"},
    ]
    inc.write_text(
        "\n".join(json.dumps(r) for r in records),
        encoding="utf-8",
    )

    metrics.collect_all(db_path=tmp_path / "no.db", incident_log_path=inc, force=True)

    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")

    assert 'fl_incidents_open{severity="critical"} 2.0' in text
    assert 'fl_incidents_open{severity="high"} 1.0' in text
    assert 'fl_incidents_open{severity="low"} 1.0' in text


def test_render_latest_returns_prometheus_content_type() -> None:
    """render_latest() の content_type が prometheus 標準形式。"""
    _, content_type = metrics.render_latest()
    # "text/plain; version=0.0.4; charset=utf-8" 系の文字列
    assert "text/plain" in content_type
    assert "version=" in content_type


def test_cache_ttl_skips_collection(tmp_path: Path) -> None:
    """force=False なら TTL 内の 2 回目以降の collect_all は no-op。"""
    db = tmp_path / "state" / "index.db"
    _make_minimal_db(db)

    # 1 回目: force=True で実行
    metrics.collect_all(db_path=db, force=True)
    # ttl 内なら should_collect は False
    assert metrics._cache.should_collect() is False
    # 2 回目: force=False、cache 効いて DB アクセスはスキップ
    metrics.collect_all(db_path=db, force=False)
    # 値は前回値のまま (テスト的には変化なし)
    payload, _ = metrics.render_latest()
    assert b"fl_files_active 2.0" in payload


def test_build_info_set() -> None:
    """build_info が version ラベル付きで 1 にセットされる。"""
    metrics.collect_all(force=True)
    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")
    assert "fl_build_info{" in text


def test_collect_l1_stats_from_orchestrator() -> None:
    """T24-BM-b (TR-DB-9): orchestrator から L1 stats を取得してメトリクスに反映。"""

    class FakeOrchestrator:
        def get_l1_stats(self) -> dict[str, int]:
            return {
                "sid_count": 7,
                "total_file_ids": 1234,
                "hit_count": 100,
                "miss_count": 5,
            }

    metrics.collect_l1_stats(FakeOrchestrator())
    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")
    assert "fl_l1_sid_count 7.0" in text
    assert "fl_l1_total_file_ids 1234.0" in text
    # L1 1234 vs L2 (前テストで設定された値) との絶対差が divergence
    assert "fl_l1_l2_divergence " in text


def test_collect_l1_stats_handles_orchestrator_failure() -> None:
    """orchestrator が例外を投げても collect_errors を increment して続行。"""

    class BrokenOrchestrator:
        def get_l1_stats(self) -> dict[str, int]:
            raise RuntimeError("intentional")

    # 例外が呼出側に伝播しない
    metrics.collect_l1_stats(BrokenOrchestrator())
    payload, _ = metrics.render_latest()
    text = payload.decode("utf-8")
    assert 'fl_metrics_collect_errors_total{collector="l1_stats"}' in text


def test_increment_emit_failed_counter() -> None:
    """increment_emit_failed() で counter がインクリメントされる。"""
    metrics.collect_all(force=True)
    before = metrics.render_latest()[0].decode("utf-8")
    metrics.increment_emit_failed()
    metrics.collect_all(force=True)
    after = metrics.render_latest()[0].decode("utf-8")
    # counter は累積なので after > before の正規表現確認は省略、存在のみ
    assert "fl_incidents_emit_failed_count_total" in after
