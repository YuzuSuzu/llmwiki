"""DB マイグレーション / 校正系コマンド (T24-BQ-a)。

``cli.py`` から抽出。Alembic 3 コマンド + ``calibrate-quality`` (gold-set 校正、
audit_log 記録あり) を扱う。

参照:
- ``doc/runbooks/db_operations.md`` (db-upgrade の運用)
- ``doc/runbooks/preflight_checks.md`` Step 1 (alembic upgrade head)
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(app: typer.Typer) -> None:
    """DB / 校正系 4 コマンドを ``app`` に登録する。"""

    @app.command("db-upgrade")
    def db_upgrade(
        revision: str = typer.Argument("head", help="マイグレーション先リビジョン"),
    ) -> None:
        """Alembic で DB スキーマを最新化する (state/index.db を作成・更新)。"""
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
        result = subprocess.run(
            ["alembic", "current"], check=False, capture_output=True, text=True
        )
        typer.echo(result.stdout)
        if result.returncode != 0:
            raise typer.Exit(code=result.returncode)

    @app.command("calibrate-quality")
    def calibrate_quality(
        goldset: Path = typer.Option(
            Path("tests/fixtures/classifier_goldset.yaml"),
            "--goldset",
            help="gold-set YAML パス (acceptance_criteria を閾値の唯一の出典として読込)",
        ),
        output: Path | None = typer.Option(
            None,
            "--output",
            help="出力 JSON パス (省略時 state/calibration/quality_YYYYMMDD.json)",
        ),
        strict: bool = typer.Option(
            False, "--strict", help="NFR-O-05 目標未達で exit 1"
        ),
        db: Path | None = typer.Option(
            None,
            "--db",
            help=(
                "本番 SearchService 対象 DB パス。未指定なら FL_INDEX_DB 環境変数 "
                "→ 既定 index DB の順で解決し、いずれも無ければ dry calibration。"
            ),
        ),
        profile: str = typer.Option(
            "light",
            "--profile",
            case_sensitive=False,
            help="計測プロファイル (light/medium/heavy)。レポートに記録。",
        ),
        dry_run: bool = typer.Option(
            False,
            "--dry-run",
            help="JSON 書出を抑制 (CI dry validation / strict 連携用)。",
        ),
    ) -> None:
        """gold-set で nDCG@20 / F1 / alias_recall / mAP を計算する (T21)。

        Round 1 DR M-3 対応: importlib.spec_from_file_location を撤去し、
        scripts ディレクトリを sys.path に追加して通常 import 経由で呼ぶ。
        sys.modules 副作用は最小化される。

        Round 2 DR M-6 対応:
            本コマンドは「本番昇格判定の証跡生成行為」であり、NFR-S-13 の対象。
            実行終了後に ``AuditService.record_event(action="calibrate_quality", ...)``
            を呼び、出力 JSON のパス・SHA-256・pass_overall を audit_log に記録する。
            ``--db`` 未指定で既定 DB が存在しない場合は audit 記録をスキップし
            warning を stderr に出す (CLI は exit 0 を返す)。
        """
        import hashlib
        import json
        import sys

        _ensure_basic_logging()
        audit_logger = logging.getLogger(__name__)

        if profile.lower() not in {"light", "medium", "heavy"}:
            typer.echo(f"invalid --profile: {profile}", err=True)
            raise typer.Exit(code=2)

        scripts_dir = Path(__file__).resolve().parents[3] / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import calibrate_quality as cq  # type: ignore[import-not-found]

        argv: list[str] = ["--goldset", str(goldset), "--profile", profile.lower()]
        resolved_output = output or cq._default_output_path()  # type: ignore[attr-defined]
        argv.extend(["--output", str(resolved_output)])
        if strict:
            argv.append("--strict")
        if db is not None:
            argv.extend(["--db", str(db)])
        if dry_run:
            argv.append("--dry-run")
        code = int(cq.main(argv))

        # Round 2 M-6: audit_log への記録 (NFR-S-13)。
        # 出力 JSON が存在する場合のみ SHA-256 を計算し、pass_overall を併記する。
        try:
            from feature_locator.application.audit_service import (
                audit_services_from_db_path,
            )

            target_db = str(db) if db is not None else None
            report_path = Path(resolved_output)
            sha256_hex = ""
            pass_overall: bool | None = None
            if report_path.exists():
                data = report_path.read_bytes()
                sha256_hex = hashlib.sha256(data).hexdigest()
                try:
                    doc = json.loads(data.decode("utf-8"))
                    pass_overall = bool(doc.get("pass_overall"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass_overall = None
            audit_services = audit_services_from_db_path(target_db)
            audit_services.audit_service.record_event(
                action="calibrate_quality",
                user_id=None,
                resource_type="calibration_report",
                resource_id=None,
                allowed=(code == 0),
                query=None,
                metadata={
                    "output_path": str(resolved_output),
                    "sha256": sha256_hex,
                    "pass_overall": pass_overall,
                    "profile": profile.lower(),
                    "dry_run": dry_run,
                    "strict": strict,
                    "exit_code": code,
                },
            )
        except Exception as exc:
            # audit 記録失敗は本処理の成功を覆さない (best-effort)
            audit_logger.warning(
                "calibrate-quality audit recording skipped: %s", exc
            )

        if code != 0:
            sys.exit(code)


__all__ = ["register"]
