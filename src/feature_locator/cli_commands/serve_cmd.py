"""``serve`` コマンド (FastAPI Query API 起動) (T24-BP-a)。

``cli.py`` から抽出。host / port のデフォルトは ``cli.py`` 側の
``SERVE_DEFAULT_HOST`` / ``SERVE_DEFAULT_PORT`` 定数に依存するため、
register 時に引数として受け取る。

参照:
- ``doc/runbooks/observability_dashboard.md`` §3 (serve 起動と /metrics)
- ``src/feature_locator/api/app.py``
"""

from __future__ import annotations

import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(
    app: typer.Typer,
    *,
    default_host: str = "127.0.0.1",
    default_port: int = 8000,
) -> None:
    """``serve`` コマンドを ``app`` に登録する。

    Args:
        app: typer.Typer インスタンス
        default_host: 既定 bind ホスト (cli.py の SERVE_DEFAULT_HOST と整合)
        default_port: 既定 bind ポート (cli.py の SERVE_DEFAULT_PORT と整合)
    """

    @app.command("serve")
    def serve(
        config: Path | None = typer.Option(
            None, "--config", "-c", help="config.yaml への絶対パス (任意)"
        ),
        host: str = typer.Option(default_host, "--host", help="bind ホスト"),
        port: int = typer.Option(default_port, "--port", help="bind ポート"),
        db_path: Path | None = typer.Option(
            None, "--db", help="DB ファイルパス上書き"
        ),
    ) -> None:
        """FastAPI Query API を uvicorn で起動する (T12 Phase 6)。"""
        import uvicorn

        from feature_locator.api.app import create_app
        from feature_locator.config import load_config

        _ensure_basic_logging()
        logger = logging.getLogger(__name__)

        # T24-BT: --config 未指定なら cwd 配下の state/config.yaml を自動探索する
        # (T24-AA の TOTP デフォルト OFF 設定などをうっかり読み損ねないため)
        config_path: Path | None = None
        if config is not None:
            config_path = Path(config).resolve()
        else:
            candidate = Path.cwd() / "state" / "config.yaml"
            if candidate.exists():
                config_path = candidate.resolve()
                logger.info(
                    "serve: auto-detected state/config.yaml",
                    extra={"path": str(config_path)},
                )

        cfg = load_config(config_path) if config_path else None
        fastapi_app = create_app(
            db_path=str(db_path) if db_path else None,
            config=cfg,
        )
        logger.info(
            "serve starting",
            extra={
                "host": host,
                "port": port,
                "config": str(config_path) if config_path else None,
            },
        )
        # T24-BJ Runbook §3.1 必須: --workers > 1 不可 (prometheus_client REGISTRY 分散問題)
        uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


__all__ = ["register"]
