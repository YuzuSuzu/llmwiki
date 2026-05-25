"""ACL 系コマンド (``acl-sync`` / ``acl-verify`` / ``acl-drift``) (T24-BM-c)。

``cli.py`` から抽出。テストは ``tests/unit/cli/`` の既存テストが
``feature-locator.exe`` 経由で実行されるため、移行後も挙動互換を保つ。

参照:
- ``doc/runbooks/acl_sync.md``
- ``src/feature_locator/scanner/acl_sync.py``
- ``src/feature_locator/application/acl_service.py``
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    """cli.py の同名関数と同一動作 (root logger に handler 無しなら付ける)。

    cli_commands から cli.py の private 関数を import すると循環依存になるため、
    本モジュール内で同等の最小実装を持つ。
    """
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def _mask_sid(sid: str) -> str:
    """SID を ``S-1-5-...***-1001`` 形式にマスクする (cli.py と同等)。

    NFR-S-20: SID の中間セグメントを ``***`` でマスクし、末尾 RID のみ残す。
    """
    if not sid or not sid.startswith("S-"):
        return sid
    parts = sid.split("-")
    if len(parts) <= 4:
        return sid
    return f"{parts[0]}-{parts[1]}-{parts[2]}-***-{parts[-1]}"


def register(app: typer.Typer) -> None:
    """ACL コマンド 3 つを ``app`` に登録する。

    Args:
        app: ``feature_locator.cli.app`` (Typer インスタンス)
    """

    @app.command("acl-sync")
    def acl_sync(
        config: Path = typer.Option(..., "--config", "-c", help="config.yaml への絶対パス"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """NTFS Hybrid 同期 (scan → sync_on_scan) を実行する (T15 Phase 9b)。"""
        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        from feature_locator.scanner.acl_sync import scan_with_acl

        cfg_path = Path(config).resolve()
        logger.info("acl-sync starting", extra={"config": str(cfg_path)})
        result = scan_with_acl(cfg_path, db_path=str(db_path) if db_path else None)
        typer.echo(
            json.dumps(
                {
                    "scan_added": result.scan_added,
                    "scan_modified": result.scan_modified,
                    "scan_deleted": result.scan_deleted,
                    "files_synced": result.sync.files_synced,
                    "ace_inserted": result.sync.ace_inserted,
                    "drift_paths": result.sync.drift_paths,
                    "errors": len(result.sync.errors),
                },
                ensure_ascii=False,
            )
        )
        # T24-BE (TR-INC-5): incident emit は scan_with_acl 内で行う (service 層)

    @app.command("acl-verify")
    def acl_verify(
        sid: str = typer.Argument(..., help="検証対象 Windows SID"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """指定 SID の可視 file_id 数を表示する (デバッグ用、T15 Phase 9b)。"""
        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        from feature_locator.application.acl_service import acl_services_from_db_path

        services = acl_services_from_db_path(str(db_path) if db_path else None)
        try:
            visible = asyncio.run(services.query_service.get_visible_file_ids(sid))
        except Exception as exc:
            logger.error("acl-verify failed", extra={"sid": _mask_sid(sid)})
            typer.echo(f"acl-verify error: {exc}", err=True)
            raise typer.Exit(code=1) from exc

        typer.echo(f"sid={_mask_sid(sid)} visible_files={len(visible)}")

    @app.command("acl-drift")
    def acl_drift(
        config: Path = typer.Option(..., "--config", "-c", help="config.yaml への絶対パス"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """drift 検知ジョブ (FR-15) を 1 回実行する (T15 Phase 9b)。"""
        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        from feature_locator.application.acl_service import acl_services_from_db_path
        from feature_locator.scanner.acl_sync import _fetch_files_for_sync

        cfg_path = Path(config).resolve()
        logger.info("acl-drift starting", extra={"config": str(cfg_path)})
        services = acl_services_from_db_path(str(db_path) if db_path else None)
        files = _fetch_files_for_sync(services.engine)
        drifted = services.sync_service.detect_drift(files)
        typer.echo(
            json.dumps(
                {"checked": len(files), "drifted": len(drifted), "paths": drifted[:50]},
                ensure_ascii=False,
            )
        )
        # T24-BE (TR-INC-5): incident emit は AclSyncService.detect_drift() 内で行う


__all__ = ["register"]
