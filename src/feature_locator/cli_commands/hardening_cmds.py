"""ハードニング系コマンド (hardening-drift / hardening-sid-check / hardening-wfp-check) (T24-BO-a)。

``cli.py`` から抽出。PoC レベルの動作確認用コマンド群で、本番運用は
将来の hardening pipeline で代替予定。

参照:
- ``doc/output/04_architecture.md`` §11 hardening
- ``src/feature_locator/application/hardening_service.py``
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


def _mask_sid(sid: str) -> str:
    """SID を ``S-1-5-...***-1001`` 形式にマスクする (NFR-S-20)。"""
    if not sid or not sid.startswith("S-"):
        return sid
    parts = sid.split("-")
    if len(parts) <= 4:
        return sid
    return f"{parts[0]}-{parts[1]}-{parts[2]}-***-{parts[-1]}"


def register(app: typer.Typer) -> None:
    """hardening 系 3 コマンドを ``app`` に登録する。"""

    @app.command("hardening-drift")
    def hardening_drift(
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """ACL drift 検知ジョブを 1 回実行する (T16 Phase 9c、FR-15)。"""
        from feature_locator.application.acl_service import acl_services_from_db_path
        from feature_locator.application.hardening_service import DriftDetectionJob

        _ensure_basic_logging()

        acl_services = acl_services_from_db_path(
            str(db_path) if db_path else None
        )
        job = DriftDetectionJob(acl_services=acl_services)
        report = job.run_daily()
        typer.echo(
            json.dumps(
                {
                    "checked": report.checked,
                    "drifted": report.drifted,
                    "paths": report.drifted_paths[:50],
                    "ran_at": report.ran_at.isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
            )
        )

    @app.command("hardening-sid-check")
    def hardening_sid_check(
        sids: list[str] = typer.Argument(..., help="検査対象 SID 列"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """SID 再利用検知 (NFR-S-22 パージ SLA ≤ 30s) を実行する。

        Notes:
            PoC では ``SidReuseDetector`` 具象が未提供のため、本コマンドは
            ``always-false`` ヒューリスティック detector で動作確認のみ行う。
        """
        from feature_locator.application.acl_service import acl_services_from_db_path
        from feature_locator.application.hardening_service import (
            SidReuseDetectionJob,
        )

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        class _AlwaysFalseDetector:
            """PoC ヒューリスティック: 常に再利用なし扱い。"""

            def is_reused(self, sid: str) -> bool:
                return False

        acl_services = acl_services_from_db_path(
            str(db_path) if db_path else None
        )
        job = SidReuseDetectionJob(
            detector=_AlwaysFalseDetector(),
            orchestrator=acl_services.orchestrator,
            sync_service=acl_services.sync_service,
        )
        report = job.run(sids)
        typer.echo(
            json.dumps(
                {
                    "checked": report.checked,
                    "reused": [_mask_sid(s) for s in report.reused_sids],
                    "purged": [_mask_sid(s) for s in report.purged_sids],
                    "elapsed_sec": report.elapsed_sec,
                    "sla_met": report.sla_met,
                },
                ensure_ascii=False,
            )
        )
        if not report.sla_met:
            logger.error("SID purge SLA violated")
            raise typer.Exit(code=2)

    @app.command("hardening-wfp-check")
    def hardening_wfp_check() -> None:
        """WFP egress preflight を実行する (ADR-008、PoC は警告のみ)。"""
        from feature_locator.application.hardening_service import WfpPreflightCheck

        _ensure_basic_logging()

        report = WfpPreflightCheck().run()
        typer.echo(
            json.dumps(
                {
                    "ok": report.ok,
                    "rule_present": report.rule_present,
                    "error": report.error,
                },
                ensure_ascii=False,
            )
        )


__all__ = ["register"]
