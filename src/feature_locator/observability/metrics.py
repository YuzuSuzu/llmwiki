"""Prometheus メトリクス export (T24-BJ / TR-DB-8)。

管理者 (運用担当) 向け監視ダッシュボード (Grafana) のデータ源。
``/metrics`` エンドポイントから Prometheus サーバが scrape する。

メトリクス分類:

1. **ACL** (検索結果 0 件症状の早期検知):
   - ``fl_file_acls_rows`` / ``fl_feature_acls_rows`` / ``fl_acl_cache_rows``
   - ``fl_l1_l2_divergence`` (L1 BitMap vs L2 acl_cache の乖離)
2. **DB** (破損 / 容量 / 同期状態):
   - ``fl_db_file_bytes`` / ``fl_wal_file_bytes`` / ``fl_body_fts_bytes``
   - ``fl_files_active`` / ``fl_files_deleted``
3. **Audit** (改竄検知 / 沈黙監視):
   - ``fl_audit_log_last_ts_seconds`` (last_ts unix epoch)
   - ``fl_audit_chain_verified_count_total``
4. **Capacity** (ディスク):
   - ``fl_disk_free_bytes{drive}`` / ``fl_disk_total_bytes{drive}``
5. **Incident** (異常検知の二次サマリ):
   - ``fl_incidents_open{severity}``
   - ``fl_incidents_emit_failed_total``
6. **Build info** (バージョン追跡):
   - ``fl_build_info{version}`` (常に 1)

設計判断:

- メトリクス収集は **本リクエスト時にオンデマンド集計** (1 分 TTL キャッシュ)。
  ``Prometheus`` の scrape 間隔 (既定 15 秒〜1 分) で十分頻度がカバーされる。
- ``SQLite`` への直接アクセスは read-only コネクションを使用。
- 集計失敗時は **メトリクス側の例外を握りつぶし、0 を返す** (監視を壊さない設計)。

参照:
- ``doc/runbooks/observability_dashboard.md`` (本実装の運用 Runbook)
- ``doc/runbooks/incident_logging.md`` §9.2 TR-DB-8 (TR-INC-8 と関連)
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    generate_latest,
)

logger = logging.getLogger(__name__)


#: メトリクスキャッシュ TTL (秒)。Prometheus scrape 間隔以下で十分。
_CACHE_TTL_SEC: float = 60.0


# ============================================================
# Registry + Metric 定義
# ============================================================

#: feature_locator 専用 registry (デフォルト registry を汚さない)
REGISTRY: CollectorRegistry = CollectorRegistry()

# --- ACL 関連 ---
_metric_file_acls_rows = Gauge(
    "fl_file_acls_rows",
    "Number of rows in file_acls (NTFS ACE → DB sync)",
    registry=REGISTRY,
)
_metric_feature_acls_rows = Gauge(
    "fl_feature_acls_rows",
    "Number of rows in feature_acls (derived from file_acls × feature_mentions)",
    registry=REGISTRY,
)
_metric_acl_cache_rows = Gauge(
    "fl_acl_cache_rows",
    "Number of rows in L2 acl_cache",
    registry=REGISTRY,
)
# NOTE (M1, T24-BJ DR Round 1): L1 BitMap 取得 API が未実装 (TR-DB-9) のため、
# 本メトリクスは silent zero で alert を黙らせるリスクがある。実 API が出来るまで
# 登録しない。Grafana 側 panel id=12 も「Not Implemented」表示に切替済。
# 復活時は: _metric_l1_l2_divergence = Gauge("fl_l1_l2_divergence", ..., REGISTRY)

# --- DB / Files ---
_metric_db_file_bytes = Gauge(
    "fl_db_file_bytes",
    "Size of state/index.db file in bytes",
    registry=REGISTRY,
)
_metric_wal_file_bytes = Gauge(
    "fl_wal_file_bytes",
    "Size of state/index.db-wal file in bytes (WAL checkpoint health)",
    registry=REGISTRY,
)
_metric_body_fts_bytes = Gauge(
    "fl_body_fts_bytes",
    "Approximate size of body_fts virtual table in bytes (dbstat)",
    registry=REGISTRY,
)
_metric_files_active = Gauge(
    "fl_files_active",
    "Number of files with status='active'",
    registry=REGISTRY,
)
_metric_files_deleted = Gauge(
    "fl_files_deleted",
    "Number of files with status='deleted' (logical delete)",
    registry=REGISTRY,
)

# --- Audit ---
_metric_audit_log_last_ts = Gauge(
    "fl_audit_log_last_ts_seconds",
    "Unix epoch of the most recent audit_log entry (silence detection)",
    registry=REGISTRY,
)
_metric_audit_chain_verified = Counter(
    "fl_audit_chain_verified_count",
    "Total count of audit_log hash chain verification runs",
    registry=REGISTRY,
)

# --- Capacity (disk) ---
_metric_disk_free_bytes = Gauge(
    "fl_disk_free_bytes",
    "Free disk space in bytes",
    labelnames=("drive",),
    registry=REGISTRY,
)
_metric_disk_total_bytes = Gauge(
    "fl_disk_total_bytes",
    "Total disk space in bytes",
    labelnames=("drive",),
    registry=REGISTRY,
)

# --- Incident ---
_metric_incidents_open = Gauge(
    "fl_incidents_open",
    "Number of open incidents by severity",
    labelnames=("severity",),
    registry=REGISTRY,
)
_metric_incidents_emit_failed = Counter(
    "fl_incidents_emit_failed_count",
    "Total count of incident emit failures (incident sink health)",
    registry=REGISTRY,
)

# --- Build info ---
_metric_build_info = Gauge(
    "fl_build_info",
    "Build / version info (always 1)",
    labelnames=("version",),
    registry=REGISTRY,
)

# --- Self-health (M3: collector 失敗で silent stale を防ぐ) ---
_metric_collect_errors = Counter(
    "fl_metrics_collect_errors",
    "Total errors during metrics collection (silent stale prevention)",
    labelnames=("collector",),
    registry=REGISTRY,
)


# ============================================================
# Cache
# ============================================================


class _MetricsCache:
    """集計結果を TTL 付きでキャッシュ (multi-scrape の DB 負荷を抑制)。"""

    def __init__(self, ttl_sec: float = _CACHE_TTL_SEC) -> None:
        self._ttl = ttl_sec
        self._last_collected: float = 0.0
        self._lock = threading.Lock()

    def should_collect(self) -> bool:
        """前回収集から TTL 経過していれば True。"""
        now = time.monotonic()
        with self._lock:
            if now - self._last_collected >= self._ttl:
                self._last_collected = now
                return True
            return False

    def force_refresh(self) -> None:
        """次回 should_collect を必ず True にする (テスト用)。"""
        with self._lock:
            self._last_collected = 0.0

    def touch(self) -> None:
        """M4 (DR Round 1): cache タイムスタンプを現在に更新 (force=True 経路用、public API)。"""
        with self._lock:
            self._last_collected = time.monotonic()


_cache: _MetricsCache = _MetricsCache()


# ============================================================
# Collectors (オンデマンド集計)
# ============================================================


def _collect_db_metrics(db_path: Path) -> None:
    """DB ファイル + テーブル件数の集計。

    ``sqlite3`` の read-only コネクションを使い、メイン DB の write を妨げない。
    集計失敗時は例外を握りつぶし、メトリクスは前回値のまま (or 0)。
    """
    try:
        if db_path.exists():
            _metric_db_file_bytes.set(db_path.stat().st_size)
        wal_path = db_path.with_suffix(db_path.suffix + "-wal")
        if wal_path.exists():
            _metric_wal_file_bytes.set(wal_path.stat().st_size)
        else:
            _metric_wal_file_bytes.set(0)
    except OSError as exc:
        logger.warning("metrics: db file stat failed", extra={"error": str(exc)})
        _metric_collect_errors.labels(collector="db_file_stat").inc()

    if not db_path.exists():
        return

    try:
        # uri モードで read-only を強制 (BUSY を避ける目的だが、念のため)
        conn = sqlite3.connect(
            f"file:{db_path}?mode=ro", uri=True, timeout=5.0
        )
        try:
            # S2 (DR Round 1): scrape 性能のため query_only + cache_size + temp_store を最適化
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA cache_size = -20000")  # 20 MB
            conn.execute("PRAGMA temp_store = MEMORY")

            def _count(sql: str) -> int:
                try:
                    row = conn.execute(sql).fetchone()
                    return int(row[0]) if row else 0
                except sqlite3.Error:
                    return 0

            _metric_files_active.set(
                _count("SELECT count(*) FROM files WHERE status='active'")
            )
            _metric_files_deleted.set(
                _count("SELECT count(*) FROM files WHERE status='deleted'")
            )
            _metric_file_acls_rows.set(_count("SELECT count(*) FROM file_acls"))
            _metric_feature_acls_rows.set(_count("SELECT count(*) FROM feature_acls"))
            acl_cache_count = _count("SELECT count(*) FROM acl_cache")
            _metric_acl_cache_rows.set(acl_cache_count)

            # body_fts のサイズは dbstat 経由 (使えなければ 0)
            try:
                row = conn.execute(
                    "SELECT SUM(pgsize) FROM dbstat WHERE name LIKE 'body_fts%'"
                ).fetchone()
                _metric_body_fts_bytes.set(int(row[0]) if row and row[0] else 0)
            except sqlite3.Error:
                _metric_body_fts_bytes.set(0)

            # audit_log の最新タイムスタンプ
            try:
                row = conn.execute(
                    "SELECT MAX(strftime('%s', ts)) FROM audit_log"
                ).fetchone()
                if row and row[0]:
                    _metric_audit_log_last_ts.set(float(row[0]))
            except sqlite3.Error:
                pass
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.warning(
            "metrics: db query failed", extra={"error": str(exc), "db_path": str(db_path)}
        )
        _metric_collect_errors.labels(collector="db_query").inc()


def _collect_disk_metrics(db_path: Path) -> None:
    """DB が存在するドライブの空き容量を集計。"""
    try:
        target = db_path.parent.resolve() if db_path.exists() else Path.cwd()
        usage = shutil.disk_usage(str(target))
        drive_label = str(target.anchor or str(target))
        _metric_disk_free_bytes.labels(drive=drive_label).set(usage.free)
        _metric_disk_total_bytes.labels(drive=drive_label).set(usage.total)
    except OSError as exc:
        logger.warning("metrics: disk usage failed", extra={"error": str(exc)})
        _metric_collect_errors.labels(collector="disk").inc()


def _collect_incident_metrics(incident_log_path: Path) -> None:
    """incidents.jsonl から open count を severity 別に集計。"""
    import json

    counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    try:
        if not incident_log_path.exists():
            for sev, n in counts.items():
                _metric_incidents_open.labels(severity=sev).set(n)
            return
        with incident_log_path.open("r", encoding="utf-8") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("status") != "open":
                    continue
                sev = str(rec.get("severity", "info")).lower()
                if sev in counts:
                    counts[sev] += 1
        for sev, n in counts.items():
            _metric_incidents_open.labels(severity=sev).set(n)
    except OSError as exc:
        logger.warning("metrics: incident read failed", extra={"error": str(exc)})
        _metric_collect_errors.labels(collector="incident").inc()


# M1 (DR Round 1): _collect_l1_l2_divergence は L1 取得 API 未実装のため削除済。
# TR-DB-9 で `AclCacheOrchestrator.get_l1_stats()` 追加時に復活する。


def _set_build_info() -> None:
    """ビルド情報を 1 で固定 (バージョン文字列は metadata 経由)。"""
    try:
        from importlib import metadata as _metadata
        version = _metadata.version("feature-locator")
    except Exception:
        version = "0.0.0+unknown"
    _metric_build_info.labels(version=version).set(1)


# ============================================================
# Public API
# ============================================================


def collect_all(
    *,
    db_path: Path | None = None,
    incident_log_path: Path | None = None,
    force: bool = False,
) -> None:
    """全メトリクスを集計する (TTL を尊重)。

    Args:
        db_path: SQLite ファイルパス (既定 ``state/index.db``)
        incident_log_path: incident JSONL パス (既定 ``log/alert/incidents.jsonl``)
        force: True なら TTL 無視で即時集計

    Notes:
        - リクエスト時にオンデマンド呼出される (FastAPI ハンドラ参照)
        - 失敗は logger.warning に残し、メトリクスは前回値を保持
    """
    if not force and not _cache.should_collect():
        return
    if force:
        _cache.touch()  # M4 (DR Round 1): public API 経由でタイムスタンプ更新

    db = db_path if db_path else Path("state/index.db")
    inc = incident_log_path if incident_log_path else Path("log/alert/incidents.jsonl")

    _collect_db_metrics(db)
    _collect_disk_metrics(db)
    _collect_incident_metrics(inc)
    # M1 (DR Round 1): _collect_l1_l2_divergence は TR-DB-9 完了まで呼ばない
    _set_build_info()


def render_latest() -> tuple[bytes, str]:
    """Prometheus exposition 形式で全メトリクスを bytes として返す。

    Returns:
        ``(payload_bytes, content_type)``
    """
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST


def increment_emit_failed() -> None:
    """incident emit 失敗時に外部 (logging_setup フォールバック) から呼ぶ。"""
    _metric_incidents_emit_failed.inc()


def increment_audit_chain_verified() -> None:
    """audit-verify 実行時に application service から呼ぶ。"""
    _metric_audit_chain_verified.inc()


__all__ = [
    "REGISTRY",
    "collect_all",
    "render_latest",
    "increment_emit_failed",
    "increment_audit_chain_verified",
]
