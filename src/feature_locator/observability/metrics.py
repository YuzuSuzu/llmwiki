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
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

if TYPE_CHECKING:
    from feature_locator.domain.ports.metrics_source import MetricsSourcePort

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
# T24-BM-b (TR-DB-9 解消): AclCacheOrchestrator.get_l1_stats() が出来たので復活。
_metric_l1_sid_count = Gauge(
    "fl_l1_sid_count",
    "Number of SIDs cached in L1 BitMap (in-process)",
    registry=REGISTRY,
)
_metric_l1_total_file_ids = Gauge(
    "fl_l1_total_file_ids",
    "Sum of file_ids across all L1 BitMaps (L1 cardinality)",
    registry=REGISTRY,
)
_metric_l1_l2_divergence = Gauge(
    "fl_l1_l2_divergence",
    "Absolute difference between L1 total file_ids and L2 acl_cache rows (silent ACL bug detection)",
    registry=REGISTRY,
)
_metric_l1_hit_count = Counter(
    "fl_l1_cache_hits",
    "L1 BitMap cache hit count",
    registry=REGISTRY,
)
_metric_l1_miss_count = Counter(
    "fl_l1_cache_misses",
    "L1 BitMap cache miss count",
    registry=REGISTRY,
)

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

# --- HTTP Request Histogram (T24-BL / TR-DB-10) ---
# 各 API ハンドラの所要時間を p50/p95/p99 で観測可能にする。
# bucket は SLO に応じた範囲設定 (ms 単位: 5/10/25/50/100/250/500/1000/2500/5000/10000)。
HTTP_REQUEST_BUCKETS: tuple[float, ...] = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0,
)
_metric_http_request_duration = Histogram(
    "fl_http_request_duration_seconds",
    "HTTP request latency in seconds (per route, method, status_class)",
    labelnames=("route", "method", "status_class"),
    buckets=HTTP_REQUEST_BUCKETS,
    registry=REGISTRY,
)
_metric_http_requests_total = Counter(
    "fl_http_requests",
    "Total HTTP requests served (per route, method, status_class)",
    labelnames=("route", "method", "status_class"),
    registry=REGISTRY,
)


def observe_http_request(
    *, route: str, method: str, status_code: int, duration_sec: float
) -> None:
    """HTTP リクエスト 1 件の所要時間とカウントを記録する (TR-DB-10)。

    Args:
        route: route テンプレート (例: ``/search`` or ``/api/v1/users/{user_id}``)。
            実 URL ではなく **テンプレート化された path** を渡すこと。
            URL 直書きにすると cardinality 爆発のため。
        method: HTTP メソッド (``GET``/``POST``/...)
        status_code: 200, 404, 500 等
        duration_sec: 所要秒

    Notes:
        本関数は middleware (``MetricsTimingMiddleware``) から呼ばれる想定。
        Application 層 / Domain 層から直接呼ばないこと (層責務違反)。
    """
    status_class = f"{status_code // 100}xx"
    _metric_http_request_duration.labels(
        route=route, method=method, status_class=status_class
    ).observe(duration_sec)
    _metric_http_requests_total.labels(
        route=route, method=method, status_class=status_class
    ).inc()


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


def _collect_db_metrics_from_source(source: "MetricsSourcePort") -> None:
    """DB ファイル + テーブル件数を ``MetricsSourcePort`` 経由で集計 (T24-BK-c / TR-DB-17)。

    SQLite 直接接続は ``infrastructure/observability/sqlite_metrics_source.py``
    に分離した。observability 層は port のみに依存する Hexagonal 構造。
    """
    try:
        sizes = source.get_db_file_sizes()
        _metric_db_file_bytes.set(sizes.db_file_bytes)
        _metric_wal_file_bytes.set(sizes.wal_file_bytes)
        _metric_body_fts_bytes.set(sizes.body_fts_bytes)
    except Exception as exc:
        logger.warning("metrics: db sizes failed", extra={"error": str(exc)})
        _metric_collect_errors.labels(collector="db_file_stat").inc()

    try:
        counts = source.get_table_counts()
        _metric_files_active.set(counts.files_active)
        _metric_files_deleted.set(counts.files_deleted)
        _metric_file_acls_rows.set(counts.file_acls)
        _metric_feature_acls_rows.set(counts.feature_acls)
        _metric_acl_cache_rows.set(counts.acl_cache)
    except Exception as exc:
        logger.warning("metrics: table counts failed", extra={"error": str(exc)})
        _metric_collect_errors.labels(collector="db_query").inc()

    try:
        last_ts = source.get_audit_log_last_ts()
        if last_ts is not None:
            _metric_audit_log_last_ts.set(last_ts)
    except Exception as exc:
        logger.warning("metrics: audit last ts failed", extra={"error": str(exc)})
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


def collect_l1_stats(orchestrator: Any) -> None:
    """``AclCacheOrchestrator`` から L1 stats を取り出し、メトリクスに反映 (TR-DB-9)。

    Args:
        orchestrator: ``AclCacheOrchestrator`` インスタンス (``get_l1_stats`` を持つ)

    Notes:
        L1↔L2 divergence は ``L1.total_file_ids - L2.acl_cache_rows`` の絶対値。
        大きく乖離している場合は silent ACL バグの疑い。
    """
    try:
        stats = orchestrator.get_l1_stats()
        sid_count = int(stats.get("sid_count", 0))
        l1_files = int(stats.get("total_file_ids", 0))
        _metric_l1_sid_count.set(sid_count)
        _metric_l1_total_file_ids.set(l1_files)
        # L2 件数は collect_db_metrics で更新済の Gauge から取得
        # (Gauge._value は internal API だが、test 用としても使われる)
        try:
            # acl_cache_rows は collect 前なら 0、後なら最新値
            l2_files = int(_metric_acl_cache_rows._value.get())  # type: ignore[attr-defined]
            _metric_l1_l2_divergence.set(abs(l1_files - l2_files))
        except Exception:
            _metric_l1_l2_divergence.set(0)
    except Exception:
        # orchestrator 失敗で全体を壊さない
        _metric_collect_errors.labels(collector="l1_stats").inc()


def collect_all(
    *,
    db_path: Path | None = None,
    incident_log_path: Path | None = None,
    metrics_source: "MetricsSourcePort | None" = None,
    acl_orchestrator: Any | None = None,
    force: bool = False,
) -> None:
    """全メトリクスを集計する (TTL を尊重)。

    Args:
        db_path: SQLite ファイルパス (既定 ``state/index.db``)。
                 ``metrics_source`` が指定されていれば無視される
        incident_log_path: incident JSONL パス (既定 ``log/alert/incidents.jsonl``)
        metrics_source: ``MetricsSourcePort`` 実装 (省略時は ``SqliteMetricsSource``)。
                        テストでは ``FakeMetricsSource`` を注入可能 (TR-DB-17)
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

    # T24-BK-c (TR-DB-17): port 経由で SQLite 集計、observability から直接接続しない
    if metrics_source is None:
        from feature_locator.infrastructure.observability.sqlite_metrics_source import (
            SqliteMetricsSource,
        )
        metrics_source = SqliteMetricsSource(db)

    _collect_db_metrics_from_source(metrics_source)
    _collect_disk_metrics(db)
    _collect_incident_metrics(inc)
    # T24-BM-b (TR-DB-9 解消): orchestrator が渡されていれば L1 stats を集計
    if acl_orchestrator is not None:
        collect_l1_stats(acl_orchestrator)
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
    "HTTP_REQUEST_BUCKETS",
    "collect_all",
    "render_latest",
    "increment_emit_failed",
    "increment_audit_chain_verified",
    "observe_http_request",
]
