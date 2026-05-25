"""``cli_commands/migrate_cmds.py`` の CLI ユニットテスト (T24-Q)。

検証観点:
    - happy: empty DB に対して --dry-run でゼロ件 + exit 0
    - edge:  Base32 平文 1 行を投入し --dry-run で migrated=1 + 副作用なし
    - error: --apply かつ FakeCredentialProvider 環境 (= pywin32 不在) では
             exit 3 + stderr に aborted メッセージ

R2-C-1 の安全装置 (Fake provider 拒否) が cli.py 残置時と互換である
ことを確認する。Windows + pywin32 環境では DpapiCredentialProvider 経路
となるため Fake provider 判定は通らない → そのテストは
``allow_fake_provider`` フラグの代わりに ``--allow-fake-provider`` 経由で
exit 0 を確認する形にし、CI / Windows dev 双方で stable に動作させる。
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import text
from typer.testing import CliRunner

from feature_locator.cli import app
from feature_locator.db.connection import create_app_engine


def _parse_last_json(stdout: str) -> dict:
    """stdout 最終行を JSON として parse する。"""
    line = stdout.strip().splitlines()[-1]
    return json.loads(line)


def _empty_db(tmp_path: Path, project_root: Path) -> Path:
    """alembic upgrade head 済の空 DB を返す (ユーザ 0 件)。"""
    from alembic import command
    from alembic.config import Config as AlembicConfig

    db = tmp_path / "migrate.db"
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db.as_posix()}")
    command.upgrade(cfg, "head")
    return db


def _insert_user_with_totp(db: Path, *, username: str, totp_secret: str) -> int:
    """users に 1 行投入し user_id を返す (totp_secret は平文 Base32 / DPAPI 済)。"""
    engine = create_app_engine(str(db))
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO users (sid, username, display_name, is_admin, "
                " status, role, password_hash, totp_secret, created_at, "
                " updated_at) VALUES (NULL, :u, :u, 1, 'active', 'admin', "
                " :ph, :ts, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) "
                "RETURNING user_id"
            ),
            {"u": username, "ph": "argon2id$dummy", "ts": totp_secret},
        )
        return int(res.scalar_one())


# =============================================================================
# happy: empty DB
# =============================================================================


def test_migrate_totp_dry_run_empty_db(
    runner: CliRunner, tmp_path: Path, project_root: Path
) -> None:
    """ユーザ 0 件の DB を --dry-run でスキャン → migrated=0、exit 0 (happy)。"""
    db = _empty_db(tmp_path, project_root)
    result = runner.invoke(app, ["migrate-totp", "--db", str(db)])
    assert result.exit_code == 0, result.stderr
    payload = _parse_last_json(result.stdout)
    assert payload["dry_run"] is True
    assert payload["migrated"] == 0
    assert payload["skipped_already_wrapped"] == 0
    assert payload["failed_user_ids"] == []
    # provider は CI/Windows どちらでも dpapi または fake のいずれか
    assert payload["provider"] in ("dpapi", "fake")


# =============================================================================
# edge: Base32 平文 1 行 → dry-run で migrated=1, DB は不変
# =============================================================================


def test_migrate_totp_dry_run_counts_base32_row(
    runner: CliRunner, tmp_path: Path, project_root: Path
) -> None:
    """平文 Base32 の TOTP 1 行を投入し --dry-run で migrated=1、DB 不変 (edge)。"""
    db = _empty_db(tmp_path, project_root)
    base32_plain = "JBSWY3DPEHPK3PXP"  # 16 文字、A-Z2-7
    user_id = _insert_user_with_totp(
        db, username="admin_user", totp_secret=base32_plain
    )

    result = runner.invoke(app, ["migrate-totp", "--db", str(db)])
    assert result.exit_code == 0, result.stderr
    payload = _parse_last_json(result.stdout)
    assert payload["dry_run"] is True
    assert payload["migrated"] == 1
    assert payload["skipped_already_wrapped"] == 0
    assert payload["failed_user_ids"] == []

    # DB は dry-run なので totp_secret 不変であること
    engine = create_app_engine(str(db))
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT totp_secret FROM users WHERE user_id = :u"),
            {"u": user_id},
        ).fetchone()
    assert row is not None
    assert row[0] == base32_plain


# =============================================================================
# error: --apply + Fake provider → exit 3
# =============================================================================


def test_migrate_totp_apply_rejected_with_fake_provider(
    runner: CliRunner, tmp_path: Path, project_root: Path, monkeypatch
) -> None:
    """pywin32 不在 (Fake provider) で --apply は exit 3 + stderr エラー (error)。

    R2-C-1 安全装置の中核テスト。``cli_commands/migrate_cmds.py`` に分離後も
    同じガードが効くことを確認する。``--allow-fake-provider`` 無しなら必ず
    rejected。
    """
    # ``_default_totp_secret_storage`` を Fake provider で固定し、Windows +
    # pywin32 環境でも stable に Fake 経路を踏ませる。``totp_storage`` モジュー
    # ルの factory を差し替える (cli.py 残置時のテスト戦略と同じ)。
    from feature_locator.infrastructure.credential import (
        dpapi_provider,
        totp_storage,
    )

    def _fake_factory(*, scope: str = "machine") -> totp_storage.TotpSecretStorage:
        return totp_storage.TotpSecretStorage(
            dpapi_provider.FakeCredentialProvider(), scope=scope
        )

    monkeypatch.setattr(
        "feature_locator.application.admin.user_admin_service."
        "_shared_default_totp_secret_storage",
        _fake_factory,
    )

    db = _empty_db(tmp_path, project_root)
    result = runner.invoke(
        app, ["migrate-totp", "--db", str(db), "--apply", "--force"]
    )
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "aborted" in result.stderr.lower()
    assert "dpapi" in result.stderr.lower()
