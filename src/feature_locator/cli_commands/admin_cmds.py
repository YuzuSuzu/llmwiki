"""管理者系コマンド (user-add / user-list / user-disable / user-totp-reset) (T24-BP-a)。

``cli.py`` から抽出。``migrate-totp`` は規模大 (150+ 行) + DPAPI/Fake provider
判定の慎重な処理が必要なため、本モジュールには含めず ``cli.py`` 側に残置する。

参照:
- ``doc/output/01_requirements.md`` FR-18 (admin TOTP 必須 / OBO SID 検証)
- ``src/feature_locator/application/admin/user_admin_service.py``
"""

from __future__ import annotations

import getpass
import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def _mask_sid(sid: str | None) -> str:
    """SID を ``S-1-5-...***-1001`` 形式にマスクする (NFR-S-20)。"""
    if not sid or not sid.startswith("S-"):
        return sid or ""
    parts = sid.split("-")
    if len(parts) <= 4:
        return sid
    return f"{parts[0]}-{parts[1]}-{parts[2]}-***-{parts[-1]}"


def register(app: typer.Typer) -> None:
    """admin 系 4 コマンドを ``app`` に登録する (migrate-totp は cli.py 残置)。"""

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


__all__ = ["register"]
