"""監査系コマンド (audit-verify / audit-purge / audit-sync-anchor) (T24-BO-a)。

``cli.py`` から抽出。incident emit は ``AuditService.verify_integrity()``
内 (T24-BE) で行われるため、本モジュールは presentation 層 (echo + exit code)
に専念する。

参照:
- ``doc/runbooks/db_operations.md`` UC6
- ``doc/runbooks/dpapi_key_rotation.md`` Phase A-1 (audit-verify)
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(app: typer.Typer) -> None:
    """audit 系 3 コマンドを ``app`` に登録する。"""

    @app.command("audit-verify")
    def audit_verify(
        from_audit_id: int | None = typer.Option(
            None, "--from", help="検証開始 audit_id (None で全件)"
        ),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """``audit_log`` の hash chain 整合性を検証する (T16 Phase 9c、NFR-S-13)。"""
        from feature_locator.application.audit_service import audit_services_from_db_path

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        services = audit_services_from_db_path(db_path)
        result = services.audit_service.verify_integrity(from_audit_id=from_audit_id)
        typer.echo(
            json.dumps(
                {
                    "ok": result.ok,
                    "checked_rows": result.checked_rows,
                    "first_broken_audit_id": result.first_broken_audit_id,
                    "error_message": result.error_message,
                },
                ensure_ascii=False,
            )
        )
        if not result.ok:
            logger.error(
                "audit chain integrity violation",
                extra={"first_broken": result.first_broken_audit_id},
            )
            # T24-BE (TR-INC-5): incident emit は AuditService.verify_integrity() 内で行う
            raise typer.Exit(code=2)

    @app.command("audit-purge")
    def audit_purge(
        days: int = typer.Option(90, "--days", help="保持日数 (AC-30 既定 90)"),
        dry_run: bool = typer.Option(
            True, "--dry-run/--apply", help="--apply で実 DB 削除を実行"
        ),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
        archive_dir: Path = typer.Option(
            Path("state/audit/archive"),
            "--archive-dir",
            help="アーカイブ DB の出力先 (audit_YYYYMM.db)",
        ),
    ) -> None:
        """``audit_log`` の保持期間パージを実行する (AC-30, AUD-C-3)。

        NFR-S-13 hash chain split:
            期限超過行をアーカイブ DB に移送した後、本 DB から削除する。
            アーカイブ最終行の ``row_hash`` を ``audit_<YYYYMM>.anchor.json`` に
            記録するため、後続の ``audit-verify`` を ``allow_anchor_accept`` で
            起動することで残存 chain の整合性を継続的に検証できる。

        既定は ``--dry-run`` (副作用なし、対象件数のみ出力)。``--apply`` で
        実 DB 反映する。本番運用では Windows Scheduled Task で日次起動。
        """
        from feature_locator.application.admin.audit_retention_service import (
            build_audit_retention_service,
        )

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        service = build_audit_retention_service(
            db_path=db_path, archive_dir=archive_dir
        )
        report = service.purge_older_than(days=days, dry_run=dry_run)
        typer.echo(json.dumps(report.to_json(), ensure_ascii=False))
        if report.errors:
            logger.warning(
                "audit-purge encountered errors", extra={"count": len(report.errors)}
            )
            raise typer.Exit(code=2)

    @app.command("audit-sync-anchor")
    def audit_sync_anchor(
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
        anchor_dir: Path = typer.Option(
            Path("state/audit/anchor"), "--anchor-dir", help="LocalFileAnchor 出力先"
        ),
    ) -> None:
        """``audit_log`` 最新行を anchor (PoC: ローカルファイル) に送信する。"""
        from feature_locator.application.audit_service import (
            audit_services_from_db_path,
        )
        from feature_locator.infrastructure.audit.anchor_sync import LocalFileAnchor

        _ensure_basic_logging()

        services = audit_services_from_db_path(
            db_path, anchor=LocalFileAnchor(anchor_dir=anchor_dir)
        )
        report = services.audit_service.sync_anchor()
        typer.echo(
            json.dumps(
                {
                    "sent": report.sent,
                    "audit_id": report.audit_id,
                    "row_hash": report.row_hash,
                    "error": report.error,
                },
                ensure_ascii=False,
            )
        )
        if not report.sent:
            raise typer.Exit(code=2)


__all__ = ["register"]
