"""Feature Locator CLI (Typer)。

Phase 0 ではサブコマンドのシグネチャだけ登録し、本体はすべて
``NotImplementedError`` を送出する。実装は Phase 1 以降で各担当タスク
(T06〜T16) に従って埋めていく。

参照: 03_api_design.md / 09_implementation_roadmap.md
"""

from __future__ import annotations

from pathlib import Path

import typer

app: typer.Typer = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Feature Locator CLI (Phase 0 scaffold)",
)


# -----------------------------------------------------------------------------
# 運用系（バッチ / スキャン）
# -----------------------------------------------------------------------------
@app.command("daily")
def daily(config: Path = typer.Option(..., "--config", "-c", help="config.yaml への絶対パス")) -> None:
    """日次バッチ全体を実行する (scan → convert → index → extract → similarity → update-wiki)。"""
    raise NotImplementedError("CLI: daily は Phase 1〜5 完了後に実装する")


@app.command("scan")
def scan(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """target_roots を巡回し差分を検出する (Read-Only)。"""
    import json
    import logging

    from feature_locator.application.scanner_service import ScannerService

    logger = logging.getLogger(__name__)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )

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


@app.command("convert")
def convert(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """変更ファイルを Markdown に変換する (markitdown)。"""
    raise NotImplementedError("CLI: convert は Phase 2 (T08) で実装する")


@app.command("index")
def index(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """FTS5 への登録/更新を行う。"""
    raise NotImplementedError("CLI: index は Phase 3 (T09) で実装する")


@app.command("extract")
def extract(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """機能抽出 (features / feature_mentions) を実行する。"""
    raise NotImplementedError("CLI: extract は Phase 3 (T09) で実装する")


@app.command("similarity")
def similarity(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """共起 (feature_cooccurrence) / file_groups の事前計算を実行する。"""
    raise NotImplementedError("CLI: similarity は Phase 4 (T10) で実装する")


@app.command("update-wiki")
def update_wiki(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """Wiki (Markdown) を atomic swap で再生成する。"""
    raise NotImplementedError("CLI: update-wiki は Phase 5 (T11) で実装する")


# -----------------------------------------------------------------------------
# 検索系
# -----------------------------------------------------------------------------
@app.command("search-feature")
def search_feature(
    query: str = typer.Argument(..., help="検索クエリ"),
    user: str | None = typer.Option(None, "--user", help="OBO 実行ユーザ (admin only)"),
) -> None:
    """機能検索 (/search-feature 相当)。"""
    raise NotImplementedError("CLI: search-feature は Phase 6 (T12) で実装する")


@app.command("similar-features")
def similar_features(feature_id: str = typer.Argument(...)) -> None:
    """類似機能検索 (/similar-features 相当)。"""
    raise NotImplementedError("CLI: similar-features は Phase 4 (T10) で実装する")


@app.command("impact-analysis")
def impact_analysis(feature_id: str = typer.Argument(...)) -> None:
    """影響範囲調査 (/impact-analysis 相当)。"""
    raise NotImplementedError("CLI: impact-analysis は Phase 4 (T10) で実装する")


@app.command("feature-projects")
def feature_projects(feature_id: str = typer.Argument(...)) -> None:
    """機能 → プロジェクト逆引き (/feature-projects 相当)。"""
    raise NotImplementedError("CLI: feature-projects は Phase 4 (T10) で実装する")


@app.command("ask")
def ask(question: str = typer.Argument(...)) -> None:
    """自然言語問い合わせ (/ask, LLM モード切替対応)。"""
    raise NotImplementedError("CLI: ask は Phase 8 (T14) で実装する")


# -----------------------------------------------------------------------------
# DB マイグレーション (Alembic)
# -----------------------------------------------------------------------------
@app.command("db-upgrade")
def db_upgrade(
    revision: str = typer.Argument("head", help="マイグレーション先リビジョン"),
) -> None:
    """Alembic で DB スキーマを最新化する (state/index.db を作成・更新)。"""
    import logging
    import subprocess

    logger = logging.getLogger(__name__)
    logger.info("Running alembic upgrade %s", revision)
    result = subprocess.run(
        ["alembic", "upgrade", revision],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.error("alembic upgrade failed: %s", result.stderr)
        raise typer.Exit(code=result.returncode)
    typer.echo(result.stdout)


@app.command("db-downgrade")
def db_downgrade(
    revision: str = typer.Argument("-1", help="ダウングレード先リビジョン"),
) -> None:
    """Alembic で DB スキーマを 1 つ戻す (検証用)。"""
    import logging
    import subprocess

    logger = logging.getLogger(__name__)
    logger.info("Running alembic downgrade %s", revision)
    result = subprocess.run(
        ["alembic", "downgrade", revision],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.error("alembic downgrade failed: %s", result.stderr)
        raise typer.Exit(code=result.returncode)
    typer.echo(result.stdout)


@app.command("db-current")
def db_current() -> None:
    """現在の DB リビジョンを表示する。"""
    import subprocess

    result = subprocess.run(
        ["alembic", "current"], check=False, capture_output=True, text=True
    )
    typer.echo(result.stdout)
    if result.returncode != 0:
        raise typer.Exit(code=result.returncode)


# -----------------------------------------------------------------------------
# 管理系
# -----------------------------------------------------------------------------
@app.command("user-add")
def user_add(
    username: str = typer.Argument(...),
    sid: str = typer.Option(..., "--sid", help="Windows SID"),
) -> None:
    """ユーザを追加する (admin only)。"""
    raise NotImplementedError("CLI: user-add は Phase 9a (T07) で実装する")


@app.command("user-list")
def user_list() -> None:
    """ユーザ一覧を表示する (admin only)。"""
    raise NotImplementedError("CLI: user-list は Phase 9a (T07) で実装する")


@app.command("user-disable")
def user_disable(username: str = typer.Argument(...)) -> None:
    """ユーザを無効化する (admin only)。"""
    raise NotImplementedError("CLI: user-disable は Phase 9a (T07) で実装する")


def main() -> None:
    """``python -m feature_locator.cli`` 用のエントリポイント。"""
    app()


if __name__ == "__main__":
    main()
