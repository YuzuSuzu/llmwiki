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
@app.command("search-feature")
def search_feature(
    query: str = typer.Argument(..., help="検索クエリ"),
    user: str | None = typer.Option(None, "--user", help="OBO 実行ユーザ (admin only)"),
) -> None:
    """機能検索 (/search-feature 相当)。"""
    raise NotImplementedError("CLI: search-feature は Phase 6 (T12) で実装する")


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
def ask(question: str = typer.Argument(...)) -> None:
    """自然言語問い合わせ (/ask, LLM モード切替対応)。"""
    raise NotImplementedError("CLI: ask は Phase 8 (T14) で実装する")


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
    password: str | None = typer.Option(
        None, "--password", help="平文パスワード (省略時は対話入力)"
    ),
    lookup_sid: bool = typer.Option(
        False, "--lookup-sid", help="SID 未指定時に LookupAccountName で解決"
    ),
    db_path: Path | None = typer.Option(None, "--db", help="DB ファイルパス上書き"),
) -> None:
    """ユーザを追加する (admin only)。"""
    import getpass
    import logging

    _ensure_basic_logging()
    logger = logging.getLogger(__name__)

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
        )
    except ValueError as exc:
        typer.echo(f"user-add failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"created user_id={result.user_id} username={result.user.username}")
    typer.echo(f"sid={_mask_sid(result.user.sid)} is_admin={result.user.is_admin}")
    if result.totp_provisioning_uri:
        typer.echo("TOTP provisioning URI (register in authenticator):")
        typer.echo(result.totp_provisioning_uri)
    logger.info("CLI user-add done", extra={"user_id": result.user_id})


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

    header = (
        f"{'username':<20} {'display_name':<24} {'sid':<24} "
        f"{'admin':<5} {'status':<8} created_at"
    )
    typer.echo(header)
    typer.echo("-" * len(header))
    for u in users:
        typer.echo(
            f"{u.username:<20} {(u.display_name or ''):<24} "
            f"{_mask_sid(u.sid):<24} "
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
    except Exception as exc:  # noqa: BLE001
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
