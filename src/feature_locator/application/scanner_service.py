"""Scanner オーケストレーション (T06 Phase 1)。

``ScannerService.run_once`` で 1 回分のスキャンを実行する:

1. ``config.load_config`` で YAML を読み込む。
2. ``DB Engine`` を ``db.connection.create_app_engine`` で生成。
3. ``crawler.crawl_root`` で target_roots を再帰列挙。
4. ``files_repo.list_active_under_roots`` で既存レコード取得。
5. ``differ.diff_against_db`` で added / modified / deleted を分類。
6. ``files_repo.bulk_upsert`` + ``files_repo.mark_deleted``。
7. ``change_log_repo.bulk_insert`` で変更履歴記録。
8. ``ScanReport`` を返す。

ACL: T06 Phase 1 では ``AccessControlledRepository`` を経由しない
(T15 で導入)。NTFS ACL 同期は別タスク。

import-linter 整合:
    本ファイルは ``feature_locator.application`` 配下だが、``db.raw`` には
    直接 import せず ``feature_locator.scanner`` 経由で間接利用する。
    インフラ層 (storage backends) と ``db.connection`` のみ import する。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.engine import Engine

from feature_locator.config import Config, TargetRoot, load_config
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.scanner.crawler import CrawledFile, crawl_root
from feature_locator.scanner.differ import ScanDiff, diff_against_db
from feature_locator.scanner.staging import StagingArea, make_default_staging

logger = logging.getLogger(__name__)


@dataclass
class ScanReport:
    """スキャン結果の集計レポート。"""

    run_id: str
    added: int = 0
    modified: int = 0
    deleted: int = 0
    unchanged: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    roots_scanned: list[str] = field(default_factory=list)
    db_path: str = ""

    @property
    def total_changes(self) -> int:
        """変更ありの合計 (added + modified + deleted)。"""
        return self.added + self.modified + self.deleted

    def summary(self) -> str:
        """人間向けサマリ文字列。"""
        return (
            f"ScanReport(run_id={self.run_id} db={self.db_path} "
            f"added={self.added} modified={self.modified} "
            f"deleted={self.deleted} unchanged={self.unchanged} "
            f"errors={len(self.errors)} roots={len(self.roots_scanned)})"
        )


def _make_run_id() -> str:
    """run_id を生成する (audit + change_log で共有)。"""
    return f"scan-{uuid.uuid4().hex[:12]}"


def _gather_crawled(
    target_roots: Iterable[TargetRoot],
    include_extensions: Iterable[str],
    exclude_dirs: Iterable[str],
) -> tuple[list[CrawledFile], list[str]]:
    """全 target_roots を walk して結果と root パス一覧を返す。"""
    crawled: list[CrawledFile] = []
    root_paths: list[str] = []
    for tr in target_roots:
        root_paths.append(tr.path)
        for cf in crawl_root(
            tr.path,
            tr.label,
            include_extensions=include_extensions,
            exclude_dirs=exclude_dirs,
        ):
            crawled.append(cf)
    return crawled, root_paths


def _persist(
    engine,  # type: ignore[no-untyped-def]
    diff: ScanDiff,
    run_id: str,
    target_roots: Iterable[TargetRoot],
) -> None:
    """差分を ``files`` + ``change_log`` に反映する。

    ``application`` 層から直接 ``db.raw`` を import しないため、
    scanner サブモジュール経由で呼び出すヘルパに委譲する。
    """
    # 遅延 import: import-linter 上の application → db.raw 直接禁止を回避
    from feature_locator.scanner import db_writer

    db_writer.persist_scan_diff(engine, diff, run_id=run_id, target_roots=tuple(target_roots))


class ScannerService:
    """1 回分のスキャンを実行するユースケース調整役。"""

    def __init__(
        self,
        config: Config,
        *,
        db_path: str | None = None,
        staging: StagingArea | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            config: ロード済 ``Config``。
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定値。
            staging: 共有 staging。``None`` なら ``state/staging`` を使う。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` の場合は
                ``run_once`` 内で ``create_app_engine(self._db_path)`` を呼ぶ
                従来動作 (後方互換)。AppContainer / daily orchestrator から
                共有 engine を注入することでコネクションプールを共有する。
        """
        self._config = config
        self._db_path = db_path or get_default_db_path()
        self._staging = staging
        self._own_staging = staging is None
        self._engine = engine

    @classmethod
    def from_config_path(
        cls, config_path: Path, *, db_path: str | None = None
    ) -> ScannerService:
        """YAML パスから ``ScannerService`` を生成する。"""
        cfg = load_config(Path(config_path))
        return cls(cfg, db_path=db_path)

    @classmethod
    def from_engine(
        cls,
        config: Config,
        engine: Engine,
        *,
        db_path: str | None = None,
        staging: StagingArea | None = None,
    ) -> ScannerService:
        """共有 ``Engine`` から ``ScannerService`` を生成する (T24-M)。

        Args:
            config: ロード済 ``Config``。
            engine: AppContainer / orchestrator が保持する共有 ``Engine``。
            db_path: 互換用ラベル (run_once は engine を使うが、ログには残る)。
            staging: 共有 staging。
        """
        return cls(config, db_path=db_path, staging=staging, engine=engine)

    def run_once(self) -> ScanReport:
        """1 回分のスキャンを同期実行する。

        Returns:
            ``ScanReport`` (added / modified / deleted / unchanged / errors)。
        """
        run_id = _make_run_id()
        report = ScanReport(run_id=run_id, db_path=self._db_path)

        # 1. クロール
        crawled, root_paths = _gather_crawled(
            self._config.scan.target_roots,
            self._config.scan.include_extensions,
            self._config.scan.exclude_dirs,
        )
        report.roots_scanned = [str(tr.path) for tr in self._config.scan.target_roots]
        logger.info(
            "scan: crawl done",
            extra={"run_id": run_id, "files": len(crawled), "roots": len(root_paths)},
        )

        # 2. DB エンジン & 既存レコード取得 (T24-M: 共有 engine 優先)
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)
        from feature_locator.scanner import db_writer  # 遅延 import

        existing = db_writer.fetch_existing(engine, root_paths)
        logger.info(
            "scan: existing rows", extra={"run_id": run_id, "count": len(existing)}
        )

        # 3. 差分検知 (Office 系は staging)
        staging = self._staging or make_default_staging(run_id=run_id)
        try:
            diff = diff_against_db(crawled, existing, staging=staging)
            # 4. 永続化
            _persist(engine, diff, run_id, self._config.scan.target_roots)
        finally:
            if self._own_staging:
                staging.cleanup_all()

        report.added = len(diff.added)
        report.modified = len(diff.modified)
        report.deleted = len(diff.deleted)
        report.unchanged = len(diff.unchanged)
        report.errors = list(diff.errors)
        logger.info("scan: done", extra={"run_id": run_id, "report": report.summary()})

        # T24-BE (TR-INC-5): 異常検知を application service 層で行う (CLI から移動)。
        # Hexagonal Architecture / SRP: presentation 層は service を呼ぶだけ。
        _emit_scan_incident_if_needed(report, run_id=run_id)
        return report


def _emit_scan_incident_if_needed(report: "ScanReport", *, run_id: str) -> None:
    """scan の errors が閾値超なら incident emit する (T24-BE)。

    閾値:
        - 10 件未満: emit しない (通常の単発エラー)
        - 10-99 件: MEDIUM
        - 100 件以上: HIGH
    """
    error_count = len(report.errors)
    if error_count < 10:
        return
    try:
        from feature_locator.observability import Category, Severity, emit_incident
        emit_incident(
            severity=Severity.HIGH if error_count >= 100 else Severity.MEDIUM,
            category=Category.SCAN_ERROR,
            title=f"scan で {error_count} 件のエラー発生",
            detail={
                "run_id": run_id,
                "error_count": error_count,
                "added": report.added,
                "modified": report.modified,
                "deleted": report.deleted,
                "roots_scanned": report.roots_scanned,
                "first_errors": [str(e) for e in report.errors[:5]],
            },
            source="application.scanner_service",
            runbook="doc/runbooks/target_roots_change.md#61-典型エラー",
        )
    except Exception:
        logger.exception(
            "incident_emit_failed",
            extra={"event": "incident.emit_failed", "trigger": "scanner_service"},
        )
