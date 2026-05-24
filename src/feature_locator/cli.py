"""Feature Locator CLI (Typer)。

Phase 0 ではサブコマンドのシグネチャだけ登録し、本体はすべて
``NotImplementedError`` を送出する。実装は Phase 1 以降で各担当タスク
(T06〜T16) に従って埋めていく。

参照: 03_api_design.md / 09_implementation_roadmap.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import typer

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from feature_locator.config import Config

app: typer.Typer = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Feature Locator CLI (Phase 0 scaffold)",
)


# -----------------------------------------------------------------------------
# 運用系（バッチ / スキャン）
# -----------------------------------------------------------------------------


# daily オーケストレータの phase 名 (実行順)。
# Application 層サービスを直接呼ぶ (CLI から CLI を呼ばない)。
DAILY_PHASES: tuple[str, ...] = (
    "scan",
    "convert",
    "index",
    "extract",
    "similarity",
    "update-wiki",
)


def _daily_run_id() -> str:
    """daily 実行用 run_id (``daily-<uuid12>``)。"""
    import uuid

    return f"daily-{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class _DailyPhaseContext:
    """daily orchestrator が phase ごとに渡す共有コンテキスト (T24-M)。

    Attributes:
        cfg_path: ``config.yaml`` 絶対パス。
        db_path: DB パス上書き (任意)。
        wiki_dir: ``state/wiki`` 上書き (update-wiki のみ参照)。
        config: 1 回ロード済みの ``Config`` (毎 phase 再 load を避ける)。
        engine: 1 度だけ生成された共有 ``Engine`` (コネクションプール共有)。
    """

    cfg_path: Path
    db_path: Path | None
    wiki_dir: Path | None
    config: Config
    engine: Engine

    @property
    def db_str(self) -> str | None:
        """``db_path`` の文字列表現 (None も透過)。"""
        return str(self.db_path) if self.db_path else None


def _default_daily_phase_runner(
    phase: str,
    cfg_path: Path,
    *,
    db_path: Path | None,
    wiki_dir: Path | None,
) -> object:
    """``_daily_phase_runner`` の既定実装 (T24-M)。

    本関数は **互換維持用** の薄ラッパで、phase ごとに ``Config`` と
    ``Engine`` を都度生成する旧挙動を保つ (個別 phase コマンドや
    テストからの直接呼出向け)。daily コマンド本体は
    ``_daily_dispatch_with_context`` を直接呼んで 1 engine を共有する。

    Args:
        phase: ``DAILY_PHASES`` のいずれか。
        cfg_path: ``config.yaml`` 絶対パス (caller で resolve 済)。
        db_path: ``state/index.db`` 上書き (任意)。
        wiki_dir: ``state/wiki`` 上書き (update-wiki 専用、それ以外は無視)。

    Returns:
        各サービスの Report dataclass。``index`` は ``dict[str, int]``。

    Raises:
        ValueError: 未知の ``phase``。
    """
    # 未知 phase は早期に ValueError (旧契約と互換、config / DB をいじる前に止める)。
    if phase not in DAILY_PHASES:
        raise ValueError(f"unknown daily phase: {phase!r}")
    # 遅延 import で CLI 起動コストを抑える (T07 起動 ≤ 2s NFR-P-04)。
    from feature_locator.config import load_config
    from feature_locator.db.connection import (
        create_app_engine,
        get_default_db_path,
    )

    cfg = load_config(cfg_path)
    resolved_db = str(db_path) if db_path else get_default_db_path()
    engine = create_app_engine(resolved_db)
    ctx = _DailyPhaseContext(
        cfg_path=cfg_path,
        db_path=db_path,
        wiki_dir=wiki_dir,
        config=cfg,
        engine=engine,
    )
    return _daily_dispatch_with_context(phase, ctx)


#: module-level alias for ``_default_daily_phase_runner``。
#:
#: T24-M: 既存テストが ``monkeypatch.setattr(cli, "_daily_phase_runner", ...)``
#: で fake を差し込んでいる経路を保つために、シンボル名を維持する。daily
#: 本体は ``_daily_phase_runner is _default_daily_phase_runner`` で
#: 「monkeypatch されているか」を判定し、される場合のみ旧 single-engine-per-phase
#: 経路 (この関数を 6 回呼ぶ) を採る。
_daily_phase_runner = _default_daily_phase_runner


def _daily_dispatch_with_context(phase: str, ctx: _DailyPhaseContext) -> object:
    """共有 ``_DailyPhaseContext`` を使って 1 phase を実行する (T24-M)。

    Args:
        phase: ``DAILY_PHASES`` のいずれか。
        ctx: 共有エンジン + ロード済 config を保持するコンテキスト。

    Returns:
        各サービスの Report dataclass。``index`` は ``dict[str, int]``。

    Raises:
        ValueError: 未知の ``phase``。
    """
    # 遅延 import で CLI 起動コストを抑える (T07 起動 ≤ 2s NFR-P-04)。
    from feature_locator.application.converter_service import ConverterService
    from feature_locator.application.extractor_service import ExtractorService
    from feature_locator.application.scanner_service import ScannerService
    from feature_locator.application.similarity_service import SimilarityService
    from feature_locator.application.wiki_service import WikiService

    cfg = ctx.config
    engine = ctx.engine
    db_str = ctx.db_str

    if phase == "scan":
        return ScannerService.from_engine(cfg, engine, db_path=db_str).run_once()
    if phase == "convert":
        return ConverterService.from_engine(cfg, engine, db_path=db_str).run_once()
    if phase == "index":
        return ExtractorService.from_engine(
            cfg, engine, db_path=db_str
        ).verify_fts_consistency()
    if phase == "extract":
        return ExtractorService.from_engine(cfg, engine, db_path=db_str).run_once()
    if phase == "similarity":
        return SimilarityService.from_engine(cfg, engine, db_path=db_str).run_once()
    if phase == "update-wiki":
        return WikiService.from_engine(
            cfg,
            engine,
            db_path=db_str,
            wiki_dir=Path(ctx.wiki_dir) if ctx.wiki_dir else None,
        ).run_once()
    raise ValueError(f"unknown daily phase: {phase!r}")


def _phase_result_to_dict(phase: str, report: object) -> dict[str, object]:
    """各 phase の Report dataclass を JSON 出力用 dict に整形する。

    既存の単独サブコマンド (scan / convert / extract / similarity / update-wiki /
    index) が echo している JSON スキーマと同じ形に揃え、運用上のログ互換性を保つ。
    """
    if phase == "scan":
        return {
            "run_id": report.run_id,  # type: ignore[attr-defined]
            "db_path": report.db_path,  # type: ignore[attr-defined]
            "added": report.added,  # type: ignore[attr-defined]
            "modified": report.modified,  # type: ignore[attr-defined]
            "deleted": report.deleted,  # type: ignore[attr-defined]
            "unchanged": report.unchanged,  # type: ignore[attr-defined]
            "errors": len(report.errors),  # type: ignore[attr-defined]
            "roots_scanned": list(report.roots_scanned),  # type: ignore[attr-defined]
        }
    if phase == "convert":
        return {
            "run_id": report.run_id,  # type: ignore[attr-defined]
            "converted": report.converted,  # type: ignore[attr-defined]
            "skipped": report.skipped,  # type: ignore[attr-defined]
            "failed": report.failed,  # type: ignore[attr-defined]
            "errors": len(report.errors),  # type: ignore[attr-defined]
            "output_dir": report.output_dir,  # type: ignore[attr-defined]
        }
    if phase == "index":
        # report は dict[str, int] (verify_fts_consistency の戻り値)。
        # 想定外型でもエラーにせず空辞書化 (caller の _phase_has_errors が
        # 失敗扱いにする責務を持つため、ここではフォーマット責務に専念)。
        if isinstance(report, dict):
            return {str(k): v for k, v in report.items()}
        return {}
    if phase == "extract":
        return {
            "run_id": report.run_id,  # type: ignore[attr-defined]
            "files_processed": report.files_processed,  # type: ignore[attr-defined]
            "features_added": report.features_added,  # type: ignore[attr-defined]
            "mentions_added": report.mentions_added,  # type: ignore[attr-defined]
            "errors": len(report.errors),  # type: ignore[attr-defined]
        }
    if phase == "similarity":
        return {
            "run_id": report.run_id,  # type: ignore[attr-defined]
            "groups_created": report.groups_created,  # type: ignore[attr-defined]
            "cooccurrence_pairs": report.cooccurrence_pairs,  # type: ignore[attr-defined]
            "similarity_pairs": report.similarity_pairs,  # type: ignore[attr-defined]
            "errors": len(report.errors),  # type: ignore[attr-defined]
        }
    if phase == "update-wiki":
        return {
            "run_id": report.run_id,  # type: ignore[attr-defined]
            "wiki_dir": report.wiki_dir,  # type: ignore[attr-defined]
            "features_rendered": report.features_rendered,  # type: ignore[attr-defined]
            "folders_rendered": report.folders_rendered,  # type: ignore[attr-defined]
            "indexes_rendered": report.indexes_rendered,  # type: ignore[attr-defined]
            "errors": len(report.errors),  # type: ignore[attr-defined]
        }
    raise ValueError(f"unknown daily phase: {phase!r}")


def _phase_has_errors(phase: str, report: object) -> bool:
    """phase の戻り値レポート内に部分失敗 (errors) が含まれているか判定する。

    ``index`` は数値整合チェックなので ``delta != 0`` を失敗とみなす。
    """
    if phase == "index":
        # verify_fts_consistency: {"files_with_body": int, "raw_fts_rows": int, "delta": int}
        # 想定外の戻り値型 (Mapping でない) は安全側で失敗扱い。
        if not isinstance(report, dict):
            return True
        try:
            return int(report.get("delta", 0)) != 0
        except (TypeError, ValueError):
            return True
    errors = getattr(report, "errors", None)
    if errors is None:
        return False
    try:
        return len(errors) > 0
    except TypeError:
        return False


@app.command("daily")
def daily(
    config: Path = typer.Option(..., "--config", "-c", help="config.yaml への絶対パス"),
    db_path: Path | None = typer.Option(
        None, "--db", help="state/index.db のパス上書き (任意)"
    ),
    wiki_dir: Path | None = typer.Option(
        None, "--wiki-dir", help="state/wiki のパス上書き (update-wiki 専用)"
    ),
    fail_fast: bool = typer.Option(
        True,
        "--fail-fast/--continue-on-error",
        help=(
            "True (既定): 最初の phase エラーで中断し exit 1。"
            "False: 全 phase を最後まで実行し、エラーがあれば最後に exit 1。"
        ),
    ),
) -> None:
    """日次バッチ全体を実行する (scan → convert → index → extract → similarity → update-wiki)。

    各 phase の Application 層サービスを直接 instantiate して順次実行し、
    集約結果を 1 個の JSON で ``stdout`` に出力する。CLI から CLI を呼ばない
    (Hexagonal Architecture / SOLID: SRP, DIP)。

    出力 JSON スキーマ (PoC stable schema):
        {
          "run_id": "daily-<uuid12>",
          "started_at": "YYYY-MM-DDTHH:MM:SS+TZ",
          "finished_at": "YYYY-MM-DDTHH:MM:SS+TZ",
          "elapsed_sec": float,
          "fail_fast": bool,
          "ok": bool,                  # 全 phase 成功なら true
          "phases": [
            {
              "name": "scan",
              "ok": bool,
              "elapsed_sec": float,
              "result": {...},          # 各 phase の既存 echo JSON と同じ schema
              "error": null | {"type": "...", "message": "..."}
            }, ...
          ]
        }

    Exit code:
        - 0: 全 phase 成功 (errors なし & 例外なし)
        - 1: 1 件以上の phase が失敗 (fail_fast 設定によらず)

    Logging:
        ``_ensure_basic_logging()`` で root logger を JSON 構造化形式に設定する
        (root にハンドラが無い場合のみ)。各 phase 開始・終了・エラーを INFO/ERROR
        で出力する (機微情報なし: config path / run_id / phase / 経過時間のみ)。

    Note:
        トップレベル JSON は各 phase の errors を **件数のみ** で集約する
        (詳細は個別 ``feature-locator <phase>`` サブコマンドの出力を参照)。
        これは daily 出力サイズを安定させる設計判断であり、運用ログから
        個別 phase の単独再実行 (例: ``feature-locator scan -c ...``) で
        詳細を取得する想定。
    """
    import json
    import logging
    import time
    from datetime import UTC, datetime

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    cfg_path = Path(config).resolve()
    # Round 2: 早期パスバリデーション (各 phase の Service が個別エラーで散る前に止める)
    if not cfg_path.is_file():
        logger.error("daily: config file not found", extra={"config": str(cfg_path)})
        typer.echo(
            f"daily: config file not found: {cfg_path}",
            err=True,
        )
        raise typer.Exit(code=2)

    run_id = _daily_run_id()
    started_at = datetime.now(UTC)
    started_perf = time.perf_counter()
    logger.info(
        "daily starting",
        extra={
            "run_id": run_id,
            "config": str(cfg_path),
            "fail_fast": fail_fast,
            "phases": list(DAILY_PHASES),
        },
    )

    # T24-M: orchestrator 起動時に 1 度だけ Config + Engine を生成する。
    # 旧実装は phase ごとに ``from_config_path`` を呼んでおり、6 phase で
    # 6 個別の Engine + 6 回 YAML パースが走っていた。共有化により
    # SQLite WAL + connection pool 利点を取り戻し、daily 全体の起動オーバヘッド
    # を削減する (詳細は doc/output/56_t24m_engine_sharing.md)。
    #
    # 互換性: ``_daily_phase_runner`` をテストが monkeypatch していた場合は
    # その挙動を尊重する (= ``globals()['_daily_phase_runner']`` が変わって
    # いれば旧 single-engine-per-phase 経路を維持)。本番では default 実装が
    # 呼ばれるため shared engine が使われる。
    from feature_locator.config import load_config
    from feature_locator.db.connection import create_app_engine, get_default_db_path

    use_shared_engine = _daily_phase_runner is _default_daily_phase_runner
    ctx: _DailyPhaseContext | None = None
    if use_shared_engine:
        cfg = load_config(cfg_path)
        resolved_db = str(db_path) if db_path else get_default_db_path()
        shared_engine = create_app_engine(resolved_db)
        ctx = _DailyPhaseContext(
            cfg_path=cfg_path,
            db_path=db_path,
            wiki_dir=wiki_dir,
            config=cfg,
            engine=shared_engine,
        )
        logger.info(
            "daily shared engine ready",
            extra={"run_id": run_id, "db_path": resolved_db},
        )

    phase_records: list[dict[str, object]] = []
    overall_ok = True

    for phase in DAILY_PHASES:
        phase_started_perf = time.perf_counter()
        logger.info(
            "daily phase starting", extra={"run_id": run_id, "phase": phase}
        )
        record: dict[str, object] = {
            "name": phase,
            "ok": False,
            "elapsed_sec": 0.0,
            "result": None,
            "error": None,
        }
        try:
            if use_shared_engine and ctx is not None:
                report = _daily_dispatch_with_context(phase, ctx)
            else:
                report = _daily_phase_runner(
                    phase, cfg_path, db_path=db_path, wiki_dir=wiki_dir
                )
        # phase 横断オーケストレータのため、未知の Service 例外も含めて広く捕捉する。
        # Daily 全体が「失敗 phase は記録、後続/中断は fail_fast で制御」という契約
        # を持つため、ここでの broad catch は意図的 (BLE001 は ruff の select に
        # 含まれていないため noqa 不要)。
        except Exception as exc:
            # トレースバックは log のみ (機密漏洩防止: 出力 JSON は型/msg だけ)。
            logger.exception(
                "daily phase failed", extra={"run_id": run_id, "phase": phase}
            )
            record["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
            }
            record["elapsed_sec"] = round(
                time.perf_counter() - phase_started_perf, 4
            )
            phase_records.append(record)
            overall_ok = False
            if fail_fast:
                break
            continue

        # 例外なし → result 整形 & 部分失敗 (errors) 判定
        result_dict = _phase_result_to_dict(phase, report)
        record["result"] = result_dict
        had_errors = _phase_has_errors(phase, report)
        record["ok"] = not had_errors
        record["elapsed_sec"] = round(
            time.perf_counter() - phase_started_perf, 4
        )
        phase_records.append(record)

        if had_errors:
            overall_ok = False
            logger.error(
                "daily phase reported errors",
                extra={
                    "run_id": run_id,
                    "phase": phase,
                    "errors": (
                        result_dict.get("errors")
                        if isinstance(result_dict, dict)
                        else None
                    ),
                },
            )
            if fail_fast:
                break
        else:
            logger.info(
                "daily phase ok",
                extra={
                    "run_id": run_id,
                    "phase": phase,
                    "elapsed_sec": record["elapsed_sec"],
                },
            )

    # T24-BD (TR-INC-1): daily 末尾で PRAGMA quick_check を実行し、
    # 結果が 'ok' でなければ CRITICAL incident を emit する。
    # 破損検知時は overall_ok を False に上書きして daily 自体も失敗扱いにする。
    quick_check_result = _run_quick_check_postcheck(db_path, run_id=run_id, logger=logger)
    if quick_check_result is not None and not quick_check_result.get("ok", False):
        overall_ok = False
        phase_records.append({
            "name": "quick_check",
            "ok": False,
            "elapsed_sec": quick_check_result.get("elapsed_sec", 0.0),
            "result": quick_check_result,
            "error": {
                "type": "DbIntegrityError",
                "message": quick_check_result.get("pragma_result", "non-ok"),
            },
        })

    finished_at = datetime.now(UTC)
    elapsed_sec = round(time.perf_counter() - started_perf, 4)

    summary: dict[str, object] = {
        "run_id": run_id,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": finished_at.isoformat(timespec="seconds"),
        "elapsed_sec": elapsed_sec,
        "fail_fast": fail_fast,
        "ok": overall_ok,
        "phases": phase_records,
    }
    typer.echo(json.dumps(summary, ensure_ascii=False))
    logger.info(
        "daily finished",
        extra={
            "run_id": run_id,
            "ok": overall_ok,
            "elapsed_sec": elapsed_sec,
            "phase_count": len(phase_records),
        },
    )
    if not overall_ok:
        raise typer.Exit(code=1)


def _run_quick_check_postcheck(
    db_path: Path | None, *, run_id: str, logger: Any
) -> dict[str, Any] | None:
    """daily 末尾で ``PRAGMA quick_check`` を実行し、異常時に CRITICAL incident emit。

    Args:
        db_path: ``--db`` で上書きされた DB パス。None なら config 既定を使う
        run_id: daily run ID (incident detail に含める)
        logger: 呼出側 logger (構造化ログ用)

    Returns:
        ``{"ok": bool, "pragma_result": str, "elapsed_sec": float}`` の dict。
        DB を開けない等の例外時は ``{"ok": False, "pragma_result": "<error>"}``。
        db_path 不明で skip した場合のみ None。
    """
    import sqlite3
    import time as _time

    # db_path 未指定なら state/index.db を仮定 (config 解決は phase 内で済んでいる前提)
    actual_path = db_path if db_path else Path("state/index.db")
    if not actual_path.exists():
        logger.warning(
            "daily quick_check: db not found, skipped",
            extra={"db_path": str(actual_path)},
        )
        return None

    start = _time.perf_counter()
    try:
        conn = sqlite3.connect(str(actual_path))
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            result = conn.execute("PRAGMA quick_check").fetchone()
            pragma_result = result[0] if result else "<empty>"
        finally:
            conn.close()
    except sqlite3.Error as exc:
        pragma_result = f"<sqlite_error: {exc}>"
    elapsed = round(_time.perf_counter() - start, 4)

    is_ok = pragma_result == "ok"
    payload = {"ok": is_ok, "pragma_result": pragma_result, "elapsed_sec": elapsed}

    if not is_ok:
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.CRITICAL,
                category=Category.DB_INTEGRITY,
                title="daily post-hook: PRAGMA quick_check returned non-ok",
                detail={
                    "run_id": run_id,
                    "pragma_result": pragma_result,
                    "db_path": str(actual_path),
                    "elapsed_sec": elapsed,
                },
                source="cli.daily.post_hook",
                runbook="doc/runbooks/db_operations.md#39-t2-整合性検査",
            )
        except Exception:
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "cli.daily.post_hook"},
            )
        logger.error(
            "daily quick_check failed",
            extra={"run_id": run_id, "pragma_result": pragma_result},
        )
    else:
        logger.info(
            "daily quick_check ok",
            extra={"run_id": run_id, "elapsed_sec": elapsed},
        )
    return payload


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

    # T24-BC: scan エラーが閾値超で incident 昇格
    error_count = len(report.errors)
    if error_count >= 10:
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.HIGH if error_count >= 100 else Severity.MEDIUM,
                category=Category.SCAN_ERROR,
                title=f"scan で {error_count} 件のエラー発生",
                detail={
                    "run_id": report.run_id,
                    "error_count": error_count,
                    "added": report.added,
                    "modified": report.modified,
                    "deleted": report.deleted,
                    "roots_scanned": report.roots_scanned,
                    "first_errors": [str(e) for e in report.errors[:5]],
                },
                source="cli.scan",
                runbook="doc/runbooks/target_roots_change.md#61-典型エラー",
            )
        except Exception:
            # M3 (DR Round 1): incident sink 失敗をフォールバック logger に残す
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "cli.scan"},
            )


@app.command("convert")
def convert(config: Path = typer.Option(..., "--config", "-c")) -> None:
    """変更ファイルを Markdown に変換する (markitdown / T08 Phase 2)。"""
    import json
    import logging

    from feature_locator.application.converter_service import ConverterService

    logger = logging.getLogger(__name__)
    _ensure_basic_logging()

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
    import json
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    from feature_locator.application.extractor_service import ExtractorService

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
    import json
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    from feature_locator.application.extractor_service import ExtractorService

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
    import json
    import logging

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
    import json
    import logging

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


# -----------------------------------------------------------------------------
# 検索系
# -----------------------------------------------------------------------------
#: ``search-feature`` CLI のページサイズ既定 (api スキーマと整合)。
SEARCH_FEATURE_DEFAULT_LIMIT: int = 20
#: ``search-feature`` CLI のページサイズ上限 (api スキーマと整合)。
SEARCH_FEATURE_MAX_LIMIT: int = 100
#: ``--query`` の最大長 (DoS 防止、api スキーマと整合)。
SEARCH_FEATURE_MAX_QUERY_LEN: int = 512


class _SearchFeatureAuthError(Exception):
    """``search-feature`` の OBO 認可 / SID 解決失敗を表す内部例外。

    CLI ハンドラ側で捕捉して ``typer.Exit(code=2)`` に変換する。
    typer 依存を取り除き、ヘルパを単体テスト可能にするため独自例外を使う。
    """


def _validate_search_args(
    query: str, *, limit: int, offset: int, user: str | None, sid: str | None
) -> None:
    """入力値バリデーション。問題があれば ``_SearchFeatureAuthError`` を送出。

    Args:
        query: 検索語。
        limit: ページサイズ。
        offset: ページング offset。
        user: ``--user`` 値。
        sid: ``--sid`` 値。

    Raises:
        _SearchFeatureAuthError: 入力が不正な場合。
    """
    if not query or not query.strip():
        raise _SearchFeatureAuthError("query must not be empty")
    if len(query) > SEARCH_FEATURE_MAX_QUERY_LEN:
        raise _SearchFeatureAuthError(
            f"query exceeds {SEARCH_FEATURE_MAX_QUERY_LEN} chars"
        )
    if limit < 1 or limit > SEARCH_FEATURE_MAX_LIMIT:
        raise _SearchFeatureAuthError(
            f"--limit must be in [1, {SEARCH_FEATURE_MAX_LIMIT}]"
        )
    if offset < 0:
        raise _SearchFeatureAuthError("--offset must be >= 0")
    if user is not None and sid is not None:
        raise _SearchFeatureAuthError(
            "--user and --sid are mutually exclusive"
        )


@dataclass(frozen=True)
class _ObOResolution:
    """OBO 解決結果 (admin user id + target user id + target SID)。"""

    admin_user_id: int
    target_user_id: int
    target_sid: str


def _is_production_env() -> bool:
    """``FL_ENV`` から本番判定する (``production`` / ``prod`` を本番扱い)。

    ``api/constants._is_production`` と同一ロジック。CLI が api 層を
    import するとレイヤ的に望ましくないため、ヘルパは独立に持つ。
    """
    import os

    raw = os.environ.get("FL_ENV", "")
    return raw.strip().lower() in {"production", "prod"}


def _verify_caller_process_sid(
    *, claimed_admin_sid: str, production: bool
) -> None:
    """呼出プロセスの実 SID と ``--admin-sid`` 自己申告値を突合する (T24-O P2 #2)。

    OBO の admin 認可は元来 ``--admin-sid`` の自己申告値しか持たず、
    悪意ある CLI 呼出者が任意 admin SID を詐称できる弱点があった
    (T24-H レポート P2 #2)。本関数は pywin32 で OS トークンから取得した
    実 SID を ``claimed_admin_sid`` と突合し、

        - production (``FL_ENV=production`` or ``prod``) では:
            - pywin32 未インストール → exit (RuntimeError 相当)
              本番では実 SID 検証が不可能な状態を許容しない (fail-secure)。
            - 実 SID 取得失敗 (権限不足等) → exit (fail-secure)
            - 実 SID と claimed が不一致 → exit (forbidden)
        - dev / test / 未設定では:
            - pywin32 未インストール or 取得失敗 → WARN ログ + 通過
              (PoC workaround、自己申告 fallback)
            - 実 SID と claimed が不一致 → exit (検証可能な dev でも
              詐称は遮断する。fail-secure)

    Args:
        claimed_admin_sid: ``--admin-sid`` (または ``FL_ADMIN_SID``) 値。
        production: 本番判定。``True`` なら fail-secure を強制する。

    Raises:
        _SearchFeatureAuthError: SID 不一致、または production で
            pywin32 未インストール / 取得失敗時。
    """
    import logging

    from feature_locator.infrastructure.credential.process_token import (
        get_current_process_sid,
        pywin32_available,
    )

    logger = logging.getLogger(__name__)

    if not pywin32_available():
        if production:
            # 本番では実 SID 検証なし起動を拒否 (fail-secure)。
            raise _SearchFeatureAuthError(
                "FL_ENV=production requires pywin32 (win32security/win32api) "
                "for OBO admin SID verification; install with "
                "`pip install -e .[windows]`"
            )
        logger.warning(
            "OBO admin SID verification skipped: pywin32 unavailable "
            "(dev fallback; self-asserted --admin-sid is trusted)",
            extra={"obo_sid_verification": "skipped_pywin32_missing"},
        )
        return

    actual_sid = get_current_process_sid()
    if actual_sid is None:
        if production:
            raise _SearchFeatureAuthError(
                "OBO admin SID verification failed: could not obtain "
                "caller process SID (required under FL_ENV=production)"
            )
        logger.warning(
            "OBO admin SID verification skipped: failed to obtain "
            "caller process SID (dev fallback)",
            extra={"obo_sid_verification": "skipped_token_query_failed"},
        )
        return

    if actual_sid != claimed_admin_sid:
        # 詐称検知 → fail-secure (dev / production 共通)。
        # SID 末尾 RID は ``_mask_sid`` でマスクしてからログ。
        logger.warning(
            "OBO admin SID mismatch (potential spoofing)",
            extra={
                "claimed_sid_mask": _mask_sid(claimed_admin_sid),
                "actual_sid_mask": _mask_sid(actual_sid),
                "obo_sid_verification": "mismatch",
            },
        )
        raise _SearchFeatureAuthError(
            "OBO admin SID does not match caller process token "
            "(self-asserted --admin-sid rejected)"
        )

    logger.info(
        "OBO admin SID verified against caller process token",
        extra={"obo_sid_verification": "verified"},
    )


def _resolve_obo_requesting_sid(
    *,
    target_username: str,
    admin_sid: str | None,
    db_path: Path | None,
) -> _ObOResolution:
    """OBO 認可検証 + 対象ユーザ SID 解決 (Round 1 抽出 / Round 2 拡張 / T24-O 強化)。

    SECURITY (T24-O P2 #2 強化済):
        1. ``--admin-sid`` (or ``FL_ADMIN_SID``) 値を必須化
        2. 呼出プロセスの実 SID を pywin32 (``OpenProcessToken`` +
           ``GetTokenInformation``) で取得し、``--admin-sid`` と突合
           (詐称検知)。``FL_ENV=production`` では pywin32 必須化、
           それ以外では pywin32 不在/失敗時に WARN + fallback。
        3. DB 上 ``users.is_admin=True`` と SID 突合 (admin 権限確認)
        4. 対象 username → SID 解決 (visibility filter 用)

    Args:
        target_username: ``--user`` で指定された OBO 実行対象ユーザ名。
        admin_sid: 呼出者 (admin) の SID。``None`` で env ``FL_ADMIN_SID``
            にフォールバック。
        db_path: DB ファイルパス上書き (``None`` で既定)。

    Returns:
        ``_ObOResolution`` (admin user_id / target user_id / target sid)。
        audit_log への記録に user_id を渡すため値オブジェクトで返す。

    Raises:
        _SearchFeatureAuthError: admin_sid 未指定 / 実 SID 検証失敗 /
            admin 検証失敗 / target user 未存在 / target user SID 未マップ
            のいずれか。
    """
    import os

    from feature_locator.application.admin.user_admin_service import (
        UserAdminService,
    )

    admin_sid_value = admin_sid or os.environ.get("FL_ADMIN_SID")
    if not admin_sid_value:
        raise _SearchFeatureAuthError(
            "--user requires --admin-sid (or FL_ADMIN_SID env)"
        )

    # T24-O P2 #2: 自己申告 SID と OS トークンから取得した実 SID を突合。
    # production では fail-secure、dev では pywin32 不在/失敗時に WARN fallback。
    _verify_caller_process_sid(
        claimed_admin_sid=admin_sid_value,
        production=_is_production_env(),
    )

    # Round 2 R2-D-1: cli → db.raw 直接呼びを廃止し、application 層 (T24-B で
    # 追加した ``find_admin_by_sid`` / ``get_user_by_username``) 経由で
    # ユーザを引く。これにより「application は CLI と Web API が共有する
    # 唯一のユースケース層」規約 (Hexagonal) を維持する。
    admin_service = UserAdminService.from_db_path(db_path)
    admin_user = admin_service.find_admin_by_sid(admin_sid_value)
    if admin_user is None:
        raise _SearchFeatureAuthError(
            "OBO authorization failed (admin SID not found or not admin)"
        )

    # Round 3 R3-D-3: list_users 線形検索を排除、index 付き lookup を使う。
    target_user = admin_service.get_user_by_username(target_username)
    if target_user is None:
        raise _SearchFeatureAuthError(
            f"target user not found: {target_username}"
        )
    if target_user.sid is None:
        raise _SearchFeatureAuthError(
            f"target user has no mapped SID: {target_username}"
        )
    return _ObOResolution(
        admin_user_id=admin_user.user_id,
        target_user_id=target_user.user_id,
        target_sid=target_user.sid,
    )


def _record_search_audit_event(
    *,
    db_path: Path | None,
    actor_user_id: int | None,
    query: str,
    target_user: str | None,
    target_sid: str | None,
    allowed: bool,
    hit_count: int,
) -> None:
    """``search-feature`` 実行の監査ログを best-effort で記録する (NFR-S-13)。

    OBO 経路 (``--user`` 指定) のみ記録する。通常 CLI 検索は audit_log を
    肥大化させるため対象外 (Web API も AuditMiddleware が path 推論で
    sampling/skip するため、CLI も同様の sampling 方針)。

    R2-D-2: actor_user_id は admin (呼出者) を入れる。target は metadata。
    Web API の ``obo_call`` は schema 制約に未登録 (CHECK 制約) のため、
    action は ``search`` を使い metadata に ``{"obo": True, ...}`` を入れる。

    エラーは握り潰す (audit 失敗が CLI を落とさない、NFR-R-01)。

    Args:
        db_path: DB ファイルパス上書き。
        actor_user_id: 監査ログに記録する actor (admin) の ``user_id``。
        query: 検索クエリ平文 (内部で sha256 化される、NFR-S-14)。
        target_user: OBO 対象 username。
        target_sid: OBO 対象 SID (マスク済を metadata に入れる)。
        allowed: 検索が成功したか (検索内部エラー時 False)。
        hit_count: ヒット件数。
    """
    import logging

    audit_logger = logging.getLogger(__name__)
    try:
        from feature_locator.application.audit_service import (
            audit_services_from_db_path,
        )

        services = audit_services_from_db_path(db_path)
        services.audit_service.record_event(
            action="search",
            user_id=actor_user_id,
            resource_type="feature",
            resource_id=None,
            allowed=allowed,
            query=query,
            metadata={
                "source": "cli.search-feature",
                "obo": True,
                "target_user": target_user,
                "target_sid_mask": _mask_sid(target_sid),
                "hit_count": int(hit_count),
            },
        )
    except Exception as exc:
        # NFR-R-01: audit 記録失敗で本処理を落とさない (best-effort)。
        # BLE001 抑制は不要 (現行 ruff select に BLE 系は含まれない)。
        audit_logger.warning(
            "search-feature: audit recording skipped",
            extra={"error_type": type(exc).__name__, "error": str(exc)[:160]},
        )


@app.command("search-feature")
def search_feature(
    query: str = typer.Argument(..., help="検索クエリ (1-512 文字)"),
    user: str | None = typer.Option(
        None,
        "--user",
        help=(
            "OBO (On-Behalf-Of) 実行ユーザ名 (admin only)。"
            "指定時は --admin-sid (or FL_ADMIN_SID) で呼出者が "
            "admin であることを証明する必要がある (FR-18)。"
        ),
    ),
    sid: str | None = typer.Option(
        None,
        "--sid",
        help=(
            "requesting_sid を直接指定する (NFR-S-10 visibility filter)。"
            "--user と排他。未指定なら filter 無効 (= 全件可視)。"
        ),
    ),
    admin_sid: str | None = typer.Option(
        None,
        "--admin-sid",
        help=(
            "--user 指定時の OBO 認可用: 呼出者 (admin) 自身の SID。"
            "省略時は環境変数 FL_ADMIN_SID から取得。"
        ),
    ),
    limit: int = typer.Option(
        SEARCH_FEATURE_DEFAULT_LIMIT,
        "--limit",
        help=f"ページサイズ (1-{SEARCH_FEATURE_MAX_LIMIT})",
    ),
    offset: int = typer.Option(
        0, "--offset", help="ページング offset (>=0)"
    ),
    db_path: Path | None = typer.Option(
        None, "--db", help="DB ファイルパス上書き"
    ),
) -> None:
    """機能検索 (/search-feature 相当、T24-B)。

    Notes:
        - Web API ``GET /search-feature`` と同等。SearchService を直接呼ぶ。
        - NFR-S-10: ``--sid`` 指定で ACL visibility filter を適用する。
        - FR-18 OBO: ``--user <username>`` 指定時は ``--admin-sid`` で呼出者が
          admin であることを検証する (PoC workaround、本番では OS レベル
          Windows token 検証を導入予定。``_resolve_obo_requesting_sid``
          の docstring 参照)。
        - 出力は単一行 JSON (機械可読、stdout)。診断ログは stderr。
        - 終了コード: 0=成功 (0 件含む), 1=検索/ACL 内部エラー,
          2=引数/認可エラー。

    SECURITY:
        - ``--admin-sid`` は shell history (PowerShell ``Get-History`` 等) に
          残るため、本番運用では ``FL_ADMIN_SID`` 環境変数経由を推奨する。
        - query 平文は audit_log に保存されない (内部で sha256 化、
          NFR-S-14)。stdout には echo されるため CLI ログ取得側で
          機密扱いの query は redirect 抑制すること。
        - latency_ms には ``total_matching`` の再走査時間も含むため、
          ``search`` 単体より大きい値になることがある (MVP 計測仕様)。
    """
    import asyncio
    import json
    import logging
    import time

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    # ---- 入力バリデーション (早期 return / ガード節) -----------------
    try:
        _validate_search_args(
            query, limit=limit, offset=offset, user=user, sid=sid
        )
    except _SearchFeatureAuthError as exc:
        typer.echo(f"search-feature: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    # ---- requesting SID 解決 -------------------------------------------
    requesting_sid: str | None = sid
    obo_resolution: _ObOResolution | None = None
    if user is not None:
        try:
            obo_resolution = _resolve_obo_requesting_sid(
                target_username=user, admin_sid=admin_sid, db_path=db_path
            )
        except _SearchFeatureAuthError as exc:
            logger.warning(
                "search-feature: OBO authorization failed",
                extra={"target_user": user, "reason": str(exc)},
            )
            typer.echo(f"search-feature: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        requesting_sid = obo_resolution.target_sid
        logger.info(
            "search-feature: OBO call",
            extra={
                "target_user": user,
                "target_sid": _mask_sid(requesting_sid),
            },
        )

    # ---- visible file_ids (ACL filter) ----------------------------------
    visible: set[int] | None = None
    if requesting_sid is not None:
        from sqlalchemy.exc import SQLAlchemyError

        from feature_locator.application.acl_service import (
            acl_services_from_db_path,
        )
        from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
            AclResolutionError,
        )

        acl_services = acl_services_from_db_path(
            str(db_path) if db_path else None
        )
        try:
            visible = asyncio.run(
                acl_services.query_service.get_visible_file_ids(requesting_sid)
            )
        except ValueError as exc:
            # sid 空文字等 (上で弾いているが防御的)
            typer.echo(f"search-feature: invalid sid: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        except (AclResolutionError, SQLAlchemyError, OSError) as exc:
            # NFR-S-12 Fail Closed: 解決失敗時は検索を中止 (権限不明の結果を返さない)
            logger.error(
                "search-feature: ACL resolution failed (fail-closed)",
                extra={
                    "sid": _mask_sid(requesting_sid),
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:200],
                },
            )
            typer.echo(
                f"search-feature: ACL resolution failed: {exc}", err=True
            )
            raise typer.Exit(code=1) from exc

    # ---- 検索本体 -------------------------------------------------------
    from sqlalchemy.exc import SQLAlchemyError

    from feature_locator.application.search.search_service import (
        search_service_from_db_path,
    )

    service = search_service_from_db_path(db_path)
    t0 = time.perf_counter()
    try:
        hits = service.search(
            query, limit=limit, offset=offset, visible_file_ids=visible
        )
        total = service.total_matching(query, visible_file_ids=visible)
    except (SQLAlchemyError, OSError, RuntimeError) as exc:
        logger.error(
            "search-feature: search failed",
            extra={"error_type": type(exc).__name__, "error": str(exc)[:200]},
        )
        # NFR-S-13: OBO 経路では失敗も audit に残す (admin の権限濫用検知用)。
        if obo_resolution is not None:
            _record_search_audit_event(
                db_path=db_path,
                actor_user_id=obo_resolution.admin_user_id,
                query=query,
                target_user=user,
                target_sid=obo_resolution.target_sid,
                allowed=False,
                hit_count=0,
            )
        typer.echo(f"search-feature: search failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    latency_ms = int((time.perf_counter() - t0) * 1000)

    # ---- audit_log 記録 (OBO 経路のみ、NFR-S-13) -----------------------
    if obo_resolution is not None:
        _record_search_audit_event(
            db_path=db_path,
            actor_user_id=obo_resolution.admin_user_id,
            query=query,
            target_user=user,
            target_sid=obo_resolution.target_sid,
            allowed=True,
            hit_count=len(hits),
        )

    # next_offset (機械可読、cursor を直接持たない CLI 用)
    next_offset: int | None = None
    if (offset + len(hits)) < total:
        next_offset = offset + len(hits)

    payload: dict[str, object] = {
        "query": query,
        "count": len(hits),
        "total_estimated": int(total),
        "limit": limit,
        "offset": offset,
        "next_offset": next_offset,
        "latency_ms": latency_ms,
        "obo": user is not None,
        "sid_applied": requesting_sid is not None,
        "hits": [
            {
                "feature_id": h.feature_id,
                "canonical_name": h.canonical_name,
                "score": h.score,
                "file_count": h.file_count,
                "project_labels": list(h.project_labels),
                "snippet": h.snippet,
            }
            for h in hits
        ],
    }
    logger.info(
        "search-feature: done",
        extra={
            "query_len": len(query),
            "count": len(hits),
            "total_estimated": int(total),
            "latency_ms": latency_ms,
            "obo": user is not None,
        },
    )
    typer.echo(json.dumps(payload, ensure_ascii=False))


@app.command("similar-features")
def similar_features(
    feature_id: str = typer.Argument(..., help="feature_id か canonical_name"),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """類似機能検索 (/similar-features 相当、T10 Phase 4)。"""
    import json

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
    import json

    from feature_locator.application.impact_service import (
        impact_report_to_json,
        impact_service_from_db_path,
    )

    _ensure_basic_logging()
    acl_service: object | None = None
    if requesting_sid is not None:
        from feature_locator.application.acl_service import acl_services_from_db_path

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
    import json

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


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="自然言語の質問文 (max 1000 chars)"),
    sid: str | None = typer.Option(
        None, "--sid", help="依頼ユーザの SID (省略時は環境変数 FL_REQUEST_SID)"
    ),
    config: Path | None = typer.Option(
        None, "--config", "-c", help="config.yaml (llm.mode を判定)"
    ),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    user_id: int | None = typer.Option(
        None, "--user-id", help="audit_log 用 user_id (任意)"
    ),
) -> None:
    """自然言語問い合わせ (T14 Phase 8、external/embedded 切替)。

    - external (既定): ``tools/ask.py`` を案内するエラーで終了する。
    - embedded: ``AskService.ask`` を呼び、JSON で結果を出力する。
    """
    import asyncio
    import json
    import logging
    import os

    from feature_locator.application.llm.ask_service import (
        AskServiceConfig,
        ask_services_from_db_path,
    )
    from feature_locator.config import LlmConfig, load_config
    from feature_locator.infrastructure.llm import (
        AzureOpenAIAdapter,
        NullLlmAdapter,
    )

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    llm_cfg: LlmConfig | None = None
    if config is not None:
        cfg = load_config(Path(config).resolve())
        llm_cfg = cfg.llm

    mode = (llm_cfg.mode if llm_cfg else os.environ.get("FL_LLM_MODE", "external"))
    if mode == "external":
        typer.echo(
            json.dumps(
                {
                    "status": "not_available",
                    "reason": "external mode: run tools/ask.py via Codex CLI",
                },
                ensure_ascii=False,
            )
        )
        raise typer.Exit(code=0)
    if mode == "none":
        typer.echo(
            json.dumps(
                {"status": "not_available", "reason": "LLM disabled"},
                ensure_ascii=False,
            )
        )
        raise typer.Exit(code=0)

    requesting_sid = sid or os.environ.get("FL_REQUEST_SID")
    if not requesting_sid:
        typer.echo(
            "ask: --sid (or FL_REQUEST_SID env) is required for embedded mode",
            err=True,
        )
        raise typer.Exit(code=2)

    try:
        adapter = AzureOpenAIAdapter(
            endpoint=(llm_cfg.azure_endpoint if llm_cfg else None),
            deployment=(llm_cfg.azure_deployment if llm_cfg else "gpt-4o"),
            api_key_env=(
                llm_cfg.azure_api_key_env if llm_cfg else "FL_AZURE_OPENAI_API_KEY"
            ),
        )
    except RuntimeError as exc:
        logger.warning("Azure OpenAI init failed: %s", exc)
        # 機密漏洩防止のため詳細は stderr に出す (stdout は機械可読 JSON のみ)
        typer.echo(f"ask: embedded LLM unavailable: {exc}", err=True)
        # fallback: NullLlmAdapter で 503 相当
        adapter = NullLlmAdapter()

    ask_cfg = AskServiceConfig(
        timeout_sec=(llm_cfg.timeout_sec if llm_cfg else 30),
        max_search_context=(llm_cfg.max_search_context if llm_cfg else 20),
    )
    services = ask_services_from_db_path(
        str(db_path) if db_path else None,
        llm_adapter=adapter,
        config=ask_cfg,
    )

    async def _run() -> object:
        return await services.ask_service.ask(
            question, requesting_sid=str(requesting_sid), user_id=user_id
        )

    report = asyncio.run(_run())
    out: dict[str, object] = {
        "status": report.status,  # type: ignore[attr-defined]
        "mode": adapter.mode.value if hasattr(adapter.mode, "value") else str(adapter.mode),
    }
    response_obj = getattr(report, "response", None)
    if response_obj is not None:
        out["answer"] = response_obj.answer
        out["model"] = response_obj.model
        out["latency_ms"] = int(response_obj.latency_ms)
        out["sources"] = list(report.sources)  # type: ignore[attr-defined]
    if report.status not in ("ok", "not_available"):  # type: ignore[attr-defined]
        out["reason"] = getattr(report, "reason", "")
    typer.echo(json.dumps(out, ensure_ascii=False))
    if report.status == "ok":  # type: ignore[attr-defined]
        raise typer.Exit(code=0)
    if report.status == "not_available":  # type: ignore[attr-defined]
        raise typer.Exit(code=0)
    if report.status == "validation_failed":  # type: ignore[attr-defined]
        raise typer.Exit(code=3)
    raise typer.Exit(code=1)


# -----------------------------------------------------------------------------
# API サーバ (T12 Phase 6)
# -----------------------------------------------------------------------------
#: デフォルトバインド (NFR-S-04: localhost 限定)。
SERVE_DEFAULT_HOST: str = "127.0.0.1"
SERVE_DEFAULT_PORT: int = 8443


@app.command("serve")
def serve(
    config: Path | None = typer.Option(
        None, "--config", "-c", help="config.yaml への絶対パス (任意)"
    ),
    host: str = typer.Option(SERVE_DEFAULT_HOST, "--host", help="bind ホスト"),
    port: int = typer.Option(SERVE_DEFAULT_PORT, "--port", help="bind ポート"),
    db_path: Path | None = typer.Option(
        None, "--db", help="DB ファイルパス上書き"
    ),
) -> None:
    """FastAPI Query API を uvicorn で起動する (T12 Phase 6)。"""
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    import uvicorn

    from feature_locator.api.app import create_app
    from feature_locator.config import load_config

    cfg = load_config(Path(config).resolve()) if config else None
    fastapi_app = create_app(
        db_path=str(db_path) if db_path else None,
        config=cfg,
    )
    logger.info(
        "serve starting",
        extra={"host": host, "port": port, "config": str(config) if config else None},
    )
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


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
# 校正系 (T21 Phase 9 NFR-O-05 再校正)
# -----------------------------------------------------------------------------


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
    _ensure_basic_logging()
    import hashlib
    import json
    import logging
    import sys

    audit_logger = logging.getLogger(__name__)

    if profile.lower() not in {"light", "medium", "heavy"}:
        typer.echo(f"invalid --profile: {profile}", err=True)
        raise typer.Exit(code=2)

    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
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


# -----------------------------------------------------------------------------
# 管理系 (T07 Phase 9a)
# -----------------------------------------------------------------------------


def _ensure_basic_logging() -> None:
    """ハンドラ未設定なら構造化 JSON ロガーを設定する。"""
    import logging

    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def _mask_sid(sid: str | None) -> str:
    """SID を末尾 RID のみ伏字化して表示する。"""
    if not sid:
        return "(unmapped)"
    parts = sid.split("-")
    if len(parts) <= 3:
        return sid
    parts[-1] = "***"
    return "-".join(parts)


@app.command("user-add")
def user_add(
    username: str = typer.Argument(..., help="ログイン名"),
    sid: str | None = typer.Option(None, "--sid", help="Windows SID"),
    display_name: str | None = typer.Option(None, "--display-name", help="表示名"),
    is_admin: bool = typer.Option(False, "--admin", help="管理者 (TOTP 必須)"),
    role: str = typer.Option(
        "general",
        "--role",
        help="ロール: admin / audit_viewer / general (T22-B)。--admin と --role admin は等価",
    ),
    password: str | None = typer.Option(
        None, "--password", help="平文パスワード (省略時は対話入力)"
    ),
    lookup_sid: bool = typer.Option(
        False, "--lookup-sid", help="SID 未指定時に LookupAccountName で解決"
    ),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """ユーザを追加する (admin only)。

    T22-B (R2-N-3): ``--role audit_viewer`` で監査担当ロールを付与できる。
    ``--admin`` と ``--role admin`` は等価扱い (両者の整合性は service 側で検証)。
    """
    import getpass
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    # --admin と --role の整合 (--admin は --role admin と等価)。
    if is_admin and role == "general":
        role = "admin"
    if role == "admin":
        is_admin = True

    valid_roles = {"admin", "audit_viewer", "general"}
    if role not in valid_roles:
        typer.echo(
            f"user-add failed: invalid --role={role!r} (allowed: {sorted(valid_roles)})",
            err=True,
        )
        raise typer.Exit(code=1)

    if not password:
        pw1 = getpass.getpass("Password: ")
        pw2 = getpass.getpass("Confirm Password: ")
        if pw1 != pw2:
            typer.echo("password mismatch", err=True)
            raise typer.Exit(code=1)
        if not pw1:
            typer.echo("password must not be empty", err=True)
            raise typer.Exit(code=1)
        password = pw1

    from feature_locator.application.admin.user_admin_service import UserAdminService
    from feature_locator.infrastructure.credential.sid_resolver import (
        LookupAccountSidResolver,
    )

    resolver = LookupAccountSidResolver() if lookup_sid else None
    service = UserAdminService.from_db_path(db_path, sid_resolver=resolver)
    try:
        result = service.add_user(
            username,
            password=password,
            display_name=display_name,
            is_admin=is_admin,
            sid=sid,
            lookup_sid=lookup_sid,
            role=role,
        )
    except ValueError as exc:
        typer.echo(f"user-add failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"created user_id={result.user_id} username={result.user.username}")
    typer.echo(
        f"sid={_mask_sid(result.user.sid)} role={result.user.role.value} "
        f"is_admin={result.user.is_admin}"
    )
    if result.totp_provisioning_uri:
        typer.echo("TOTP provisioning URI (register in authenticator):")
        typer.echo(result.totp_provisioning_uri)
    logger.info(
        "CLI user-add done",
        extra={"user_id": result.user_id, "role": result.user.role.value},
    )


@app.command("user-list")
def user_list(
    include_disabled: bool = typer.Option(
        False, "--include-disabled", help="disabled も表示"
    ),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """ユーザ一覧を表示する (admin only)。"""
    _ensure_basic_logging()
    from feature_locator.application.admin.user_admin_service import UserAdminService

    service = UserAdminService.from_db_path(db_path)
    users = service.list_users(include_disabled=include_disabled)

    # T22-B: role 列を表示 (admin / audit_viewer / general)。
    header = (
        f"{'username':<20} {'display_name':<24} {'sid':<24} "
        f"{'role':<13} {'admin':<5} {'status':<8} created_at"
    )
    typer.echo(header)
    typer.echo("-" * len(header))
    for u in users:
        typer.echo(
            f"{u.username:<20} {(u.display_name or ''):<24} "
            f"{_mask_sid(u.sid):<24} "
            f"{u.role.value:<13} "
            f"{'yes' if u.is_admin else 'no':<5} "
            f"{u.status.value:<8} {u.created_at}"
        )
    typer.echo(f"total: {len(users)}")


@app.command("user-disable")
def user_disable(
    username: str = typer.Argument(..., help="無効化対象ログイン名"),
    yes: bool = typer.Option(False, "--yes", "-y", help="確認プロンプトをスキップ"),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """ユーザを無効化する (admin only)。"""
    _ensure_basic_logging()
    if not yes:
        confirm = typer.confirm(f"Disable user '{username}'?", default=False)
        if not confirm:
            typer.echo("aborted")
            raise typer.Exit(code=1)

    from feature_locator.application.admin.user_admin_service import UserAdminService

    service = UserAdminService.from_db_path(db_path)
    ok = service.disable_user(username)
    if not ok:
        typer.echo(f"user-disable: not found or already disabled: {username}", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"disabled: {username}")


@app.command("migrate-totp")
def migrate_totp(
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    dry_run: bool = typer.Option(
        True,
        "--dry-run/--apply",
        help=(
            "--apply で実 DB 更新 (R2-C-1: 既定 True=dry-run、誤実行で全 TOTP "
            "上書きを防止)"
        ),
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help=(
            "--apply 時の確認プロンプトを省略する (非対話自動化用、"
            "R2-C-1 厳守: スクリプトからの誤実行は避けること)"
        ),
    ),
    allow_fake_provider: bool = typer.Option(
        False,
        "--allow-fake-provider",
        help=(
            "DPAPI 不在環境で FakeCredentialProvider 利用を許容する "
            "(R2-C-1: 既定 False。本番 DB に静的 XOR キーでラップした値を "
            "書き込まないための安全装置。dev/CI で意図的に上書きする場合のみ)"
        ),
    ),
) -> None:
    """既存 ``users.totp_secret`` を DPAPI ラップ済形式に一括変換する (AUD-C-1)。

    R2-C-1: 既定で ``--dry-run`` (副作用なし) に変更。``--apply`` で実 DB
    反映するが、``DpapiCredentialProvider`` が利用できない環境 (= pywin32
    不在 → ``FakeCredentialProvider`` フォールバック) では静的 XOR キーで
    ラップされた値を本番 DB に書き込んでしまうため、``--apply`` を完全に
    拒否する (``--allow-fake-provider`` を明示しない限り)。

    NFR-S-23 移行用ワンショット。Base32 平文 (20〜32 文字、A-Z2-7) と
    判定された行のみ wrap し、既に DPAPI ラップ済 (base64 文字列) と
    思われる行はスキップする。判定は heuristic (Base32 文字集合) +
    DPAPI unwrap 試行による。
    """
    import json
    import logging
    import re

    from feature_locator.application.admin.user_admin_service import (
        _default_totp_secret_storage,
    )
    from feature_locator.db.connection import create_app_engine, get_default_db_path
    from feature_locator.infrastructure.credential.dpapi_provider import (
        DpapiCredentialProvider,
        FakeCredentialProvider,
    )

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)
    storage = _default_totp_secret_storage()
    target_db = str(db_path) if db_path else get_default_db_path()

    # R2-C-1: Fake provider 検知ガード。--apply かつ DPAPI 不在の場合は拒否。
    # storage._provider を直接見ずに型判定するため、infrastructure 層の
    # DpapiCredentialProvider をインスタンス化試行する (失敗 = Fake 経路)。
    provider = getattr(storage, "_provider", None)
    is_fake = isinstance(provider, FakeCredentialProvider)
    if not is_fake and not isinstance(provider, DpapiCredentialProvider):
        # 第三 provider 実装 (テスト等) は明示許容のみ受け入れる。
        is_fake = True
    if not dry_run and is_fake and not allow_fake_provider:
        logger.error(
            "migrate-totp aborted: DPAPI provider unavailable; "
            "static XOR key would be persisted to production DB",
            extra={"db_path": target_db},
        )
        typer.echo(
            "migrate-totp: aborted. DPAPI (pywin32) is not available; "
            "running --apply would write FakeCredentialProvider-wrapped "
            "values (static XOR key) to the DB. Install pywin32 or pass "
            "--allow-fake-provider for dev/CI explicit override.",
            err=True,
        )
        raise typer.Exit(code=3)

    # R2-C-1: --apply 時は確認プロンプト (--force で省略可)。
    if not dry_run and not force:
        typer.confirm(
            "migrate-totp: 既存 TOTP 全件を DPAPI ラップ済形式に変換します。続行しますか?",
            abort=True,
        )

    engine = create_app_engine(target_db)
    base32_re = re.compile(r"^[A-Z2-7]{16,64}={0,6}$")

    from sqlalchemy import text

    migrated = 0
    skipped = 0
    failed: list[int] = []
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT user_id, totp_secret FROM users WHERE totp_secret IS NOT NULL")
        ).fetchall()
        for row in rows:
            user_id = int(row[0])
            value = str(row[1])
            # 既に DPAPI ラップ済か判定: unwrap が成功すれば skip。
            try:
                storage.retrieve(value)
                skipped += 1
                continue
            except (ValueError, RuntimeError):
                # unwrap 失敗 = 平文 Base32 と推定
                pass
            if not base32_re.match(value):
                # Base32 でもなく unwrap もできない → 不正値、手動対応必要。
                failed.append(user_id)
                continue
            if dry_run:
                migrated += 1
                continue
            wrapped = storage.store(value)
            conn.execute(
                text(
                    "UPDATE users SET totp_secret = :s, "
                    "updated_at = CURRENT_TIMESTAMP WHERE user_id = :u"
                ),
                {"s": wrapped, "u": user_id},
            )
            migrated += 1

    typer.echo(
        json.dumps(
            {
                "dry_run": dry_run,
                "migrated": migrated,
                "skipped_already_wrapped": skipped,
                "failed_user_ids": failed,
                "db_path": target_db,
                "provider": (
                    "fake" if is_fake else "dpapi"
                ),
            },
            ensure_ascii=False,
        )
    )
    if failed:
        raise typer.Exit(code=2)


@app.command("user-totp-reset")
def user_totp_reset(
    username: str = typer.Argument(..., help="TOTP を再発行する対象ログイン名"),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """対象ユーザの TOTP secret を再生成する (管理者用)。"""
    _ensure_basic_logging()
    from feature_locator.application.admin.user_admin_service import UserAdminService

    service = UserAdminService.from_db_path(db_path)
    try:
        result = service.reset_totp(username)
    except LookupError as exc:
        typer.echo(f"user-totp-reset: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    typer.echo(f"rotated TOTP for user_id={result.user_id} username={username}")
    typer.echo("Provisioning URI (register in authenticator):")
    typer.echo(result.provisioning_uri)


# -----------------------------------------------------------------------------
# ACL 系 (T15 Phase 9b)
# -----------------------------------------------------------------------------


@app.command("acl-sync")
def acl_sync(
    config: Path = typer.Option(..., "--config", "-c", help="config.yaml への絶対パス"),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """NTFS Hybrid 同期 (scan → sync_on_scan) を実行する (T15 Phase 9b)。"""
    import json
    import logging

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

    # T24-BC: errors > 0 を incident に昇格
    error_count = len(result.sync.errors)
    if error_count > 0:
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.HIGH if error_count >= 5 else Severity.MEDIUM,
                category=Category.ACL_SYNC_ERROR,
                title=f"acl-sync で {error_count} 件のエラー発生",
                detail={
                    "error_count": error_count,
                    "files_synced": result.sync.files_synced,
                    "ace_inserted": result.sync.ace_inserted,
                    "first_errors": [str(e) for e in result.sync.errors[:5]],
                },
                source="cli.acl_sync",
                runbook="doc/runbooks/acl_sync.md#63-acl-sync-実行時の典型エラー",
            )
        except Exception:
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "cli.acl_sync"},
            )


@app.command("acl-verify")
def acl_verify(
    sid: str = typer.Argument(..., help="検証対象 Windows SID"),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """指定 SID の可視 file_id 数を表示する (デバッグ用、T15 Phase 9b)。"""
    import asyncio
    import logging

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
    import json
    import logging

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

    # T24-BC: drift 検知を incident に昇格
    if drifted:
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.MEDIUM if len(drifted) < 10 else Severity.HIGH,
                category=Category.ACL_DRIFT,
                title=f"NTFS ACL drift {len(drifted)} 件検知",
                detail={
                    "checked": len(files),
                    "drifted_count": len(drifted),
                    "sample_paths": drifted[:5],
                },
                source="cli.acl_drift",
                runbook="doc/runbooks/acl_sync.md#44-drift-ntfs-との乖離-検知",
            )
        except Exception:
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "cli.acl_drift"},
            )


# -----------------------------------------------------------------------------
# Hardening / Audit 系 (T16 Phase 9c)
# -----------------------------------------------------------------------------


@app.command("audit-verify")
def audit_verify(
    from_audit_id: int | None = typer.Option(
        None, "--from", help="検証開始 audit_id (None で全件)"
    ),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """``audit_log`` の hash chain 整合性を検証する (T16 Phase 9c、NFR-S-13)。"""
    import json
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    from feature_locator.application.audit_service import audit_services_from_db_path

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
        logger.error("audit chain integrity violation", extra={
            "first_broken": result.first_broken_audit_id,
        })
        # T24-BC: audit chain 切断は CRITICAL incident
        try:
            from feature_locator.observability import Category, Severity, emit_incident
            emit_incident(
                severity=Severity.CRITICAL,
                category=Category.AUDIT_CHAIN_BROKEN,
                title="audit_log hash chain 整合性違反",
                detail={
                    "checked_rows": result.checked_rows,
                    "first_broken_audit_id": result.first_broken_audit_id,
                    "error_message": result.error_message,
                },
                source="cli.audit_verify",
                runbook="doc/runbooks/db_operations.md#uc6-t1-audit_log-の-hash-chain-検証",
            )
        except Exception:
            logger.exception(
                "incident_emit_failed",
                extra={"event": "incident.emit_failed", "trigger": "cli.audit_verify"},
            )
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
    import json
    import logging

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
        logger.warning("audit-purge encountered errors", extra={"count": len(report.errors)})
        raise typer.Exit(code=2)


@app.command("audit-sync-anchor")
def audit_sync_anchor(
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
    anchor_dir: Path = typer.Option(
        Path("state/audit/anchor"), "--anchor-dir", help="LocalFileAnchor 出力先"
    ),
) -> None:
    """``audit_log`` 最新行を anchor (PoC: ローカルファイル) に送信する。"""
    import json

    _ensure_basic_logging()

    from feature_locator.application.audit_service import (
        audit_services_from_db_path,
    )
    from feature_locator.infrastructure.audit.anchor_sync import LocalFileAnchor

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


@app.command("hardening-drift")
def hardening_drift(
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """ACL drift 検知ジョブを 1 回実行する (T16 Phase 9c、FR-15)。"""
    import json

    _ensure_basic_logging()

    from feature_locator.application.acl_service import acl_services_from_db_path
    from feature_locator.application.hardening_service import DriftDetectionJob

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
    import json
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

    from feature_locator.application.acl_service import acl_services_from_db_path
    from feature_locator.application.hardening_service import (
        SidReuseDetectionJob,
    )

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
    import json

    _ensure_basic_logging()

    from feature_locator.application.hardening_service import WfpPreflightCheck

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


def main() -> None:
    """``python -m feature_locator.cli`` 用のエントリポイント。

    T16 Phase 9c で ``configure_logging`` を呼び、マスキング + 日次ローテーションを
    全 CLI コマンドに一括適用する。既存サブコマンド側の ``_ensure_basic_logging``
    は ``handlers`` 既設時に no-op となるため副作用なし。
    """
    import logging
    import os

    from feature_locator.logging_setup import configure_logging

    # T16: マスキング + JSON + 日次ローテーション handler を root に attach
    try:
        configure_logging(
            level=os.getenv("LOG_LEVEL", "INFO"),
            json_output=True,
            log_dir=os.getenv("LOG_DIR", "logs"),
        )
    except OSError:
        # logs/ への書込不可 (read-only FS 等) は console 出力にフォールバック
        logging.basicConfig(level=logging.INFO)
        logging.getLogger(__name__).warning(
            "configure_logging fallback to basicConfig", exc_info=True
        )
    app()


if __name__ == "__main__":
    main()
