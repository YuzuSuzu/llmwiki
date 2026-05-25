"""日次バッチ系コマンド (scan/convert/index/extract/similarity/update-wiki) (T24-BN-a)。

``cli.py`` から抽出。``daily`` コマンドと post-hook helper は引き続き ``cli.py``
側に残置 (DAILY_PHASES などの共有定数があるため)。

参照:
- ``doc/runbooks/acl_sync.md`` §3.2 (scan→convert→index→extract→similarity→update-wiki)
- ``doc/runbooks/target_roots_change.md`` §2.3
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    """root logger に handler が無い場合のみ JSON フォーマットを設定する。"""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(app: typer.Typer) -> None:
    """日次バッチ系 6 コマンドを ``app`` に登録する。"""

    @app.command("scan")
    def scan(config: Path = typer.Option(..., "--config", "-c")) -> None:
        """target_roots を巡回し差分を検出する (Read-Only)。"""
        from feature_locator.application.scanner_service import ScannerService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("scan starting", extra={"config": str(cfg_path)})
        service = ScannerService.from_config_path(cfg_path)
        report = service.run_once()
        typer.echo(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "db_path": report.db_path,
                    "added": report.added,
                    "modified": report.modified,
                    "deleted": report.deleted,
                    "unchanged": report.unchanged,
                    "errors": len(report.errors),
                    "roots_scanned": report.roots_scanned,
                },
                ensure_ascii=False,
            )
        )
        # T24-BE (TR-INC-5): incident emit は ScannerService.run_once() 内で行う

    @app.command("convert")
    def convert(config: Path = typer.Option(..., "--config", "-c")) -> None:
        """変更ファイルを Markdown に変換する (markitdown / T08 Phase 2)。"""
        from feature_locator.application.converter_service import ConverterService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("convert starting", extra={"config": str(cfg_path)})
        service = ConverterService.from_config_path(cfg_path)
        report = service.run_once()
        typer.echo(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "converted": report.converted,
                    "skipped": report.skipped,
                    "failed": report.failed,
                    "errors": len(report.errors),
                    "output_dir": report.output_dir,
                },
                ensure_ascii=False,
            )
        )

    @app.command("index")
    def index(config: Path = typer.Option(..., "--config", "-c")) -> None:
        """FTS5 整合性検査 (raw_fts ↔ files.body) を実行する (T09 Phase 3)。

        本コマンドは raw_fts のリビルドはしない (DDL トリガで自動同期される)。
        ``files.body`` と ``raw_fts`` の行数を突合し、不一致なら警告を出す。
        """
        from feature_locator.application.extractor_service import ExtractorService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("index starting", extra={"config": str(cfg_path)})
        service = ExtractorService.from_config_path(cfg_path)
        stats = service.verify_fts_consistency()
        if stats["delta"] != 0:
            logger.warning(
                "index: raw_fts mismatch",
                extra={
                    "files_with_body": stats["files_with_body"],
                    "raw_fts_rows": stats["raw_fts_rows"],
                    "delta": stats["delta"],
                },
            )
        typer.echo(json.dumps(stats, ensure_ascii=False))

    @app.command("extract")
    def extract(config: Path = typer.Option(..., "--config", "-c")) -> None:
        """機能抽出 (features / feature_mentions) を実行する (T09 Phase 3)。"""
        from feature_locator.application.extractor_service import ExtractorService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("extract starting", extra={"config": str(cfg_path)})
        service = ExtractorService.from_config_path(cfg_path)
        report = service.run_once()
        typer.echo(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "files_processed": report.files_processed,
                    "features_added": report.features_added,
                    "mentions_added": report.mentions_added,
                    "errors": len(report.errors),
                },
                ensure_ascii=False,
            )
        )

    @app.command("similarity")
    def similarity(config: Path = typer.Option(..., "--config", "-c")) -> None:
        """共起 (feature_cooccurrence) / file_groups の事前計算を実行する (T10 Phase 4)。"""
        from feature_locator.application.similarity_service import SimilarityService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("similarity starting", extra={"config": str(cfg_path)})
        service = SimilarityService.from_config_path(cfg_path)
        report = service.run_once()
        typer.echo(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "groups_created": report.groups_created,
                    "cooccurrence_pairs": report.cooccurrence_pairs,
                    "similarity_pairs": report.similarity_pairs,
                    "errors": len(report.errors),
                },
                ensure_ascii=False,
            )
        )

    @app.command("update-wiki")
    def update_wiki(
        config: Path = typer.Option(..., "--config", "-c"),
        wiki_dir: Path | None = typer.Option(
            None, "--wiki-dir", help="出力ルートを上書き (省略時 state/wiki)"
        ),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """Wiki (Markdown) を atomic swap で再生成する (T11 Phase 5)。"""
        from feature_locator.application.wiki_service import WikiService

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)
        cfg_path = Path(config).resolve()
        logger.info("update-wiki starting", extra={"config": str(cfg_path)})
        service = WikiService.from_config_path(
            cfg_path,
            db_path=str(db_path) if db_path else None,
            wiki_dir=Path(wiki_dir) if wiki_dir else None,
        )
        report = service.run_once()
        typer.echo(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "wiki_dir": report.wiki_dir,
                    "features_rendered": report.features_rendered,
                    "folders_rendered": report.folders_rendered,
                    "indexes_rendered": report.indexes_rendered,
                    "errors": len(report.errors),
                },
                ensure_ascii=False,
            )
        )


__all__ = ["register"]
