"""Scanner ↔ ACL Sync の glue (T15 Phase 9b、FR-15)。

既存 ``ScannerService`` の破壊変更を避けるため、別エントリポイント
``scan_with_acl`` を提供する。CLI 側 (``acl-sync``) からはこちらを呼ぶ。

提供:
    - ``AclSyncRunner``: scan 後に DB から file_id/path を取得し、
      ``AclSyncService.sync_on_scan`` を駆動する。
    - ``scan_with_acl``: ``ScannerService.run_once`` → ``AclSyncRunner``。

import-linter 整合:
    本ファイルは ``scanner`` 配下 (非レイヤ glue) のため、``db.raw`` を
    直接呼び出せる。``files_repo`` から ``(file_id, source_path)`` を取り出す。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.application.acl_service import (
    AclServices,
    AclSyncService,
    FileForSync,
    SyncReport,
    acl_services_from_db_path,
)
from feature_locator.application.scanner_service import ScannerService

logger = logging.getLogger(__name__)


def _fetch_files_for_sync(
    engine: Engine, paths: Iterable[str] | None = None
) -> list[FileForSync]:
    """``files`` から ``(file_id, source_path)`` を取り出す。

    Args:
        engine: SQLAlchemy ``Engine``。
        paths: 対象に絞りたい ``source_path`` 列 (差分同期用)。

    Returns:
        ``FileForSync`` 列 (status='active' のみ)。
    """
    paths_list = list(paths) if paths is not None else None
    with engine.connect() as conn:
        if paths_list is None:
            rows = conn.execute(
                text(
                    "SELECT file_id, source_path FROM files WHERE status = 'active'"
                )
            ).fetchall()
        elif not paths_list:
            return []
        else:
            placeholders = ",".join(f":p{i}" for i in range(len(paths_list)))
            sql_expanded = text(
                f"SELECT file_id, source_path FROM files "  # noqa: S608
                f"WHERE status = 'active' AND source_path IN ({placeholders})"
            )
            params = {f"p{i}": p for i, p in enumerate(paths_list)}
            rows = conn.execute(sql_expanded, params).fetchall()

    out: list[FileForSync] = []
    for r in rows:
        try:
            out.append(FileForSync(file_id=int(r[0]), path=Path(str(r[1]))))
        except (TypeError, ValueError):  # 安全側で skip
            continue
    return out


@dataclass(frozen=True)
class AclScanResult:
    """``scan_with_acl`` の戻り値。"""

    scan_added: int
    scan_modified: int
    scan_deleted: int
    sync: SyncReport


class AclSyncRunner:
    """``AclSyncService`` を scan 直後に駆動する薄いラッパ。"""

    def __init__(self, services: AclServices) -> None:
        """Args: services: ``AclServices``。"""
        self._services = services

    @property
    def sync_service(self) -> AclSyncService:
        """``AclSyncService`` 取得 (テストから差し替え検査用)。"""
        return self._services.sync_service

    def run_full_sync(self) -> SyncReport:
        """DB 上の全 active ファイルに対し ``sync_on_scan`` を実行する。"""
        files = _fetch_files_for_sync(self._services.engine)
        logger.info("acl full sync starting", extra={"target_files": len(files)})
        return self._services.sync_service.sync_on_scan(files)

    def run_for_paths(self, paths: Iterable[str]) -> SyncReport:
        """指定 ``source_path`` 群に絞って同期する。"""
        files = _fetch_files_for_sync(self._services.engine, paths)
        return self._services.sync_service.sync_on_scan(files)


def scan_with_acl(
    config_path: Path,
    *,
    db_path: str | None = None,
    acl_services: AclServices | None = None,
) -> AclScanResult:
    """``ScannerService.run_once`` + ``AclSyncRunner.run_full_sync``。

    Args:
        config_path: YAML 設定ファイル絶対パス。
        db_path: DB パス上書き (``None`` で既定)。
        acl_services: テスト時に差し替えたい ``AclServices``。

    Returns:
        ``AclScanResult``。
    """
    scanner = ScannerService.from_config_path(config_path, db_path=db_path)
    scan_report = scanner.run_once()

    services = acl_services or acl_services_from_db_path(db_path)
    runner = AclSyncRunner(services)
    sync_report = runner.run_full_sync()

    # T24-BE (TR-INC-5): acl-sync errors を application service 層で incident emit (CLI から移動)。
    error_count = len(sync_report.errors)
    if error_count > 0:
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.HIGH if error_count >= 5 else Severity.MEDIUM,
                category=Category.ACL_SYNC_ERROR,
                title=f"acl-sync で {error_count} 件のエラー発生",
                detail={
                    "error_count": error_count,
                    "files_synced": sync_report.files_synced,
                    "ace_inserted": sync_report.ace_inserted,
                    "first_errors": [str(e) for e in sync_report.errors[:5]],
                },
                source="scanner.acl_sync.scan_with_acl",
                runbook="doc/runbooks/acl_sync.md#63-acl-sync-実行時の典型エラー",
            )
        except Exception:
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "acl_sync.scan_with_acl"},
            )

    return AclScanResult(
        scan_added=scan_report.added,
        scan_modified=scan_report.modified,
        scan_deleted=scan_report.deleted,
        sync=sync_report,
    )
