"""DB マイグレーション系コマンド (migrate-totp) (T24-Q)。

``cli.py`` から抽出。``migrate-totp`` は AUD-C-1 移行用ワンショットで、
DPAPI/Fake provider の判定 + dry-run 既定の安全装置を内包する。

R2-C-1 の安全装置 (Fake provider 拒否 / dry-run 既定 / 確認プロンプト) は
変更せず、``cli.py`` 残置時と完全に同一動作を保つ。

参照:
- ``doc/output/01_requirements.md`` NFR-S-23 (TOTP 暗号化)
- ``src/feature_locator/application/admin/user_admin_service.py``
- ``src/feature_locator/infrastructure/credential/dpapi_provider.py``
"""

from __future__ import annotations

import logging
from pathlib import Path

import typer


def _ensure_basic_logging() -> None:
    """cli.py の同名関数と同一動作 (root logger に handler 無しなら付ける)。"""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )


def register(app: typer.Typer) -> None:
    """``migrate-totp`` を ``app`` に登録する。

    Args:
        app: ``feature_locator.cli.app`` (Typer インスタンス)
    """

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
        import re

        from feature_locator.application.admin.user_admin_service import (
            _default_totp_secret_storage,
        )
        from feature_locator.db.connection import (
            create_app_engine,
            get_default_db_path,
        )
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
                text(
                    "SELECT user_id, totp_secret FROM users "
                    "WHERE totp_secret IS NOT NULL"
                )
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
