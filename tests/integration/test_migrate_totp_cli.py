"""``feature-locator migrate-totp`` CLI integration テスト (R2-C-1)。

R2-C-1: ``--dry-run`` 既定 ON / ``--apply`` で確認プロンプト / DPAPI 不在
(FakeCredentialProvider) で ``--apply`` 拒否、の 3 点を担保する。

参照: doc/output/32_code_quality_review_t19_t20_round2.md C-1
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text
from typer.testing import CliRunner

from feature_locator.cli import app
from feature_locator.db.connection import create_app_engine


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """alembic upgrade head を流す。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _seed_admin_with_plain_totp(
    db_path: Path, *, username: str = "alice", plain: str = "JBSWY3DPEHPK3PXP"
) -> None:
    """admin ユーザに平文 (Base32) TOTP secret を直挿しする。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (sid, username, display_name, is_admin, "
                "status, password_hash, totp_secret, created_at, updated_at) "
                "VALUES (:sid, :u, :d, 1, 'active', :ph, :ts, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "sid": f"S-1-5-21-FAKE-{username}",
                "u": username,
                "d": username,
                "ph": "argon2id$dummy",
                "ts": plain,
            },
        )


@pytest.fixture
def runner() -> CliRunner:
    """Typer CliRunner。"""
    return CliRunner()


@pytest.fixture
def db_with_plain_totp(tmp_path: Path, project_root: Path) -> Path:
    """平文 Base32 TOTP を持つ admin が 1 件入った DB。"""
    db = tmp_path / "migrate_totp.db"
    _apply_migrations(db, project_root)
    _seed_admin_with_plain_totp(db)
    return db


def _get_totp(db: Path, username: str = "alice") -> str:
    """DB から ``totp_secret`` を取り出す (テスト検証用)。"""
    engine = create_app_engine(str(db))
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT totp_secret FROM users WHERE username = :u"),
            {"u": username},
        ).fetchone()
    assert row is not None
    return str(row[0])


class TestMigrateTotpDefaultDryRun:
    """R2-C-1: --dry-run が既定 ON で副作用なし。"""

    def test_default_is_dry_run(
        self, runner: CliRunner, db_with_plain_totp: Path
    ) -> None:
        """オプション省略時は dry-run で DB を変更しない。"""
        original = _get_totp(db_with_plain_totp)
        result = runner.invoke(
            app,
            ["migrate-totp", "--db", str(db_with_plain_totp)],
        )
        assert result.exit_code == 0, result.output
        # 最後の行が JSON レポート
        last = result.stdout.strip().splitlines()[-1]
        parsed = json.loads(last)
        assert parsed["dry_run"] is True
        assert parsed["migrated"] == 1
        # DB 上は変わっていない
        assert _get_totp(db_with_plain_totp) == original


class TestMigrateTotpFakeProviderRejection:
    """R2-C-1: --apply かつ Fake provider 検知時は完全拒否。"""

    def test_apply_without_dpapi_aborts(
        self, runner: CliRunner, db_with_plain_totp: Path
    ) -> None:
        """DPAPI 不在 (Linux/CI) で --apply は exit code 3 で拒否される。

        Windows + pywin32 環境では本テストは skip (Fake が選ばれない)。
        """
        from feature_locator.infrastructure.credential.dpapi_provider import (
            _PYWIN32_CRYPT_AVAILABLE,
        )

        if _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip("pywin32 available — DPAPI provider would be selected")

        result = runner.invoke(
            app,
            [
                "migrate-totp",
                "--db",
                str(db_with_plain_totp),
                "--apply",
                "--force",
            ],
        )
        assert result.exit_code == 3, result.output
        # 拒否メッセージにヒント
        assert "DPAPI" in (result.output + (result.stderr or ""))


class TestMigrateTotpAllowFakeOverride:
    """--allow-fake-provider を明示すれば dev/CI でも上書き可能。"""

    def test_apply_with_allow_fake_provider_wraps(
        self, runner: CliRunner, db_with_plain_totp: Path
    ) -> None:
        """明示許容で実際に上書きが走り、値が base64 形式に変わる。"""
        original = _get_totp(db_with_plain_totp)
        result = runner.invoke(
            app,
            [
                "migrate-totp",
                "--db",
                str(db_with_plain_totp),
                "--apply",
                "--force",
                "--allow-fake-provider",
            ],
        )
        assert result.exit_code == 0, result.output
        parsed = json.loads(result.stdout.strip().splitlines()[-1])
        assert parsed["dry_run"] is False
        assert parsed["migrated"] == 1
        # 値が変わっている
        new_value = _get_totp(db_with_plain_totp)
        assert new_value != original
        # ラップ後は base64 デコード可能なバイト列を含む (Fake は b64 wrap)。
        try:
            base64.b64decode(new_value, validate=False)
        except (ValueError, Exception):
            pytest.fail(f"wrapped value not base64: {new_value!r}")


class TestMigrateTotpConfirmPrompt:
    """R2-C-1: --apply (--force 無し) で typer.confirm が必要。"""

    def test_apply_without_force_requires_confirm(
        self, runner: CliRunner, db_with_plain_totp: Path
    ) -> None:
        """--apply 単独で確認プロンプト、'n' で abort 終了する。"""
        from feature_locator.infrastructure.credential.dpapi_provider import (
            _PYWIN32_CRYPT_AVAILABLE,
        )

        if not _PYWIN32_CRYPT_AVAILABLE:
            # DPAPI 不在では先に Fake provider ガードで exit 3 になるため
            # prompt まで到達しない。--allow-fake-provider で経由する。
            result = runner.invoke(
                app,
                [
                    "migrate-totp",
                    "--db",
                    str(db_with_plain_totp),
                    "--apply",
                    "--allow-fake-provider",
                ],
                input="n\n",
            )
        else:
            result = runner.invoke(
                app,
                [
                    "migrate-totp",
                    "--db",
                    str(db_with_plain_totp),
                    "--apply",
                ],
                input="n\n",
            )
        # typer.confirm(abort=True) は非 0 終了する
        assert result.exit_code != 0, result.output
