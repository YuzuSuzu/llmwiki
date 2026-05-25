"""機能逆引き系コマンド (similar-features / impact-analysis / feature-projects) (T24-Q)。

``cli.py`` から抽出。3 コマンドとも ``application.impact_service`` のみを
直接呼ぶ薄いラッパで、相互依存はない。``--sid`` 付き ``impact-analysis``
だけ ``acl_service`` を組み立てる点に注意。

設計判断:
    既存の ``cli_commands/`` パッケージと整合させ、``register(app)`` 関数を
    提供する。hexagonal 層的には CLI → application 直叩きで、cli_commands
    自体は infrastructure / db を直接 import しない (DIP 維持)。

参照:
- ``doc/output/03_api_design.md`` T10 Phase 4
- ``src/feature_locator/application/impact_service.py``
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    """cli.py の同名関数と同一動作 (root logger に handler 無しなら付ける)。

    cli_commands から cli.py の private 関数を import すると循環依存になる
    ため、本モジュール内で同等の最小実装を持つ (既存 acl_cmds.py と同様)。
    """
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(app: typer.Typer) -> None:
    """機能逆引き系コマンド 3 つを ``app`` に登録する。

    Args:
        app: ``feature_locator.cli.app`` (Typer インスタンス)
    """

    @app.command("similar-features")
    def similar_features(
        feature_id: str = typer.Argument(..., help="feature_id か canonical_name"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """類似機能検索 (/similar-features 相当、T10 Phase 4)。"""
        from feature_locator.application.impact_service import (
            impact_service_from_db_path,
        )

        _ensure_basic_logging()
        service = impact_service_from_db_path(db_path)
        try:
            similars = service.get_similar_features(feature_id)
        except LookupError as exc:
            typer.echo(f"similar-features: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        typer.echo(
            json.dumps(
                {"feature_ref": feature_id, "similar_features": similars},
                ensure_ascii=False,
            )
        )

    @app.command("impact-analysis")
    def impact_analysis(
        feature_id: str = typer.Argument(..., help="feature_id か canonical_name"),
        requesting_sid: str | None = typer.Option(
            None, "--sid", help="NFR-S-10 visibility filter 用 SID"
        ),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """影響範囲調査 (/impact-analysis 相当、T10 Phase 4)。"""
        from feature_locator.application.impact_service import (
            impact_report_to_json,
            impact_service_from_db_path,
        )

        _ensure_basic_logging()
        acl_service: object | None = None
        if requesting_sid is not None:
            from feature_locator.application.acl_service import (
                acl_services_from_db_path,
            )

            acl_service = acl_services_from_db_path(
                str(db_path) if db_path else None
            ).query_service

        service = impact_service_from_db_path(db_path, acl_query_service=acl_service)
        try:
            report = service.analyze(feature_id, requesting_sid=requesting_sid)
        except LookupError as exc:
            typer.echo(f"impact-analysis: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        typer.echo(json.dumps(impact_report_to_json(report), ensure_ascii=False))

    @app.command("feature-projects")
    def feature_projects(
        feature_id: str = typer.Argument(..., help="feature_id か canonical_name"),
        db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    ) -> None:
        """機能 → プロジェクト逆引き (/feature-projects 相当、T10 Phase 4)。"""
        from feature_locator.application.impact_service import (
            impact_service_from_db_path,
        )

        _ensure_basic_logging()
        service = impact_service_from_db_path(db_path)
        try:
            result = service.get_project_labels(feature_id)
        except LookupError as exc:
            typer.echo(f"feature-projects: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        typer.echo(json.dumps(result, ensure_ascii=False))
