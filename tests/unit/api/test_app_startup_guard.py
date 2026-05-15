"""``create_default_app`` の本番昇格起動ガードテスト (R2-C-1 / T12)。

``FL_ENV=production`` 時に必須環境変数 (``FL_COOKIE_SECURE`` /
``FL_REQUIRE_CURSOR_SECRET`` / ``FL_CURSOR_SECRET`` / ``FL_DPAPI_ENTROPY``) が
1 つでも未設定 / 偽値なら ``RuntimeError`` で起動拒否する仕様を担保する。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.api.app import (
    _PRODUCTION_REQUIRED_ENVS,
    _require_production_dpapi,
    _require_production_envs,
    create_default_app,
)


def _clear_production_envs(monkeypatch: pytest.MonkeyPatch) -> None:
    """本番判定に関わる env をすべて削除する (clean slate)。"""
    monkeypatch.delenv("FL_ENV", raising=False)
    for name, _ in _PRODUCTION_REQUIRED_ENVS:
        monkeypatch.delenv(name, raising=False)


def _set_all_production_envs(
    monkeypatch: pytest.MonkeyPatch, *, db_path: Path
) -> None:
    """本番起動に必要な env をすべて埋める (DB は tmp_path 上)。"""
    monkeypatch.setenv("FL_ENV", "production")
    monkeypatch.setenv("FL_COOKIE_SECURE", "1")
    monkeypatch.setenv("FL_REQUIRE_CURSOR_SECRET", "1")
    monkeypatch.setenv("FL_CURSOR_SECRET", "x" * 32)
    monkeypatch.setenv("FL_DPAPI_ENTROPY", "entropy-test-value")
    monkeypatch.setenv("FL_DB_PATH", str(db_path))


class TestRequireProductionEnvs:
    """``_require_production_envs`` 単体ガード。"""

    def test_all_set_passes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """すべて充足していれば ``RuntimeError`` を発生させない。"""
        _clear_production_envs(monkeypatch)
        monkeypatch.setenv("FL_COOKIE_SECURE", "1")
        monkeypatch.setenv("FL_REQUIRE_CURSOR_SECRET", "true")
        monkeypatch.setenv("FL_CURSOR_SECRET", "secret-key-32-chars-xxxxxxxxxxx")
        monkeypatch.setenv("FL_DPAPI_ENTROPY", "ent")
        _require_production_envs()  # 例外なし

    def test_missing_cookie_secure_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``FL_COOKIE_SECURE`` 未設定なら ``RuntimeError``。"""
        _clear_production_envs(monkeypatch)
        monkeypatch.setenv("FL_REQUIRE_CURSOR_SECRET", "1")
        monkeypatch.setenv("FL_CURSOR_SECRET", "k")
        monkeypatch.setenv("FL_DPAPI_ENTROPY", "e")
        with pytest.raises(RuntimeError) as exc:
            _require_production_envs()
        assert "FL_COOKIE_SECURE" in str(exc.value)

    def test_missing_cursor_secret_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``FL_CURSOR_SECRET`` 未設定なら ``RuntimeError``。"""
        _clear_production_envs(monkeypatch)
        monkeypatch.setenv("FL_COOKIE_SECURE", "1")
        monkeypatch.setenv("FL_REQUIRE_CURSOR_SECRET", "1")
        monkeypatch.setenv("FL_DPAPI_ENTROPY", "e")
        with pytest.raises(RuntimeError) as exc:
            _require_production_envs()
        assert "FL_CURSOR_SECRET" in str(exc.value)

    def test_falsy_cookie_secure_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``FL_COOKIE_SECURE=0`` は false 扱いで起動拒否する。"""
        _clear_production_envs(monkeypatch)
        monkeypatch.setenv("FL_COOKIE_SECURE", "0")
        monkeypatch.setenv("FL_REQUIRE_CURSOR_SECRET", "1")
        monkeypatch.setenv("FL_CURSOR_SECRET", "k")
        monkeypatch.setenv("FL_DPAPI_ENTROPY", "e")
        with pytest.raises(RuntimeError) as exc:
            _require_production_envs()
        assert "FL_COOKIE_SECURE" in str(exc.value)

    def test_all_missing_lists_every_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """全欠落時にメッセージへ全 4 キーが列挙される。"""
        _clear_production_envs(monkeypatch)
        with pytest.raises(RuntimeError) as exc:
            _require_production_envs()
        msg = str(exc.value)
        for name, _ in _PRODUCTION_REQUIRED_ENVS:
            assert name in msg


class TestCreateDefaultApp:
    """``create_default_app`` の env ベース起動分岐。"""

    def test_non_production_skips_guard(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        project_root: Path,
    ) -> None:
        """``FL_ENV`` 未設定なら従来通り起動する (互換)。"""
        _clear_production_envs(monkeypatch)
        # alembic upgrade 済み DB を作成
        from alembic import command
        from alembic.config import Config as AlembicConfig

        db_path = tmp_path / "guard.db"
        cfg = AlembicConfig()
        cfg.set_main_option(
            "script_location", str(project_root / "src/feature_locator/db/migrations")
        )
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(cfg, "head")
        monkeypatch.setenv("FL_DB_PATH", str(db_path))
        app = create_default_app()
        assert app is not None

    def test_production_missing_envs_raises(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``FL_ENV=production`` で env 未設定なら起動拒否。"""
        _clear_production_envs(monkeypatch)
        monkeypatch.setenv("FL_ENV", "production")
        with pytest.raises(RuntimeError):
            create_default_app()

    def test_production_all_envs_starts(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        project_root: Path,
    ) -> None:
        """``FL_ENV=production`` でも env 全充足なら起動する。

        R2-M-2: DPAPI provider 検証も同時に実行されるため、pywin32 不在
        環境 (Linux CI 等) では起動拒否となる。本テストはその場合 skip する。
        """
        from feature_locator.infrastructure.credential.dpapi_provider import (
            _PYWIN32_CRYPT_AVAILABLE,
        )

        if not _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip(
                "pywin32 unavailable; production guard now requires DPAPI (R2-M-2)"
            )

        _clear_production_envs(monkeypatch)
        from alembic import command
        from alembic.config import Config as AlembicConfig

        db_path = tmp_path / "guard_prod.db"
        cfg = AlembicConfig()
        cfg.set_main_option(
            "script_location", str(project_root / "src/feature_locator/db/migrations")
        )
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(cfg, "head")
        _set_all_production_envs(monkeypatch, db_path=db_path)
        app = create_default_app()
        assert app is not None


class TestRequireProductionDpapi:
    """R2-M-2: pywin32 不在 / Fake provider 検知での起動拒否。"""

    def test_fake_provider_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """pywin32 不在の環境では ``_require_production_dpapi`` が起動拒否する。

        Windows + pywin32 環境では Fake にフォールバックしないため本テストは
        skip する (Linux/CI で動作)。
        """
        from feature_locator.infrastructure.credential.dpapi_provider import (
            _PYWIN32_CRYPT_AVAILABLE,
        )

        if _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip(
                "pywin32 available; cannot trigger Fake fallback path"
            )
        with pytest.raises(RuntimeError) as exc:
            _require_production_dpapi()
        # メッセージに DPAPI/pywin32/FakeCredentialProvider のいずれかが含まれる
        msg = str(exc.value)
        assert any(k in msg for k in ("pywin32", "Fake", "DPAPI"))

    def test_production_app_refuses_to_start_without_dpapi(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        project_root: Path,
    ) -> None:
        """``FL_ENV=production`` + env 全充足でも DPAPI 不在は起動拒否 (R2-M-2)。"""
        from feature_locator.infrastructure.credential.dpapi_provider import (
            _PYWIN32_CRYPT_AVAILABLE,
        )

        if _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip(
                "pywin32 available; cannot trigger Fake fallback path"
            )

        _clear_production_envs(monkeypatch)
        from alembic import command
        from alembic.config import Config as AlembicConfig

        db_path = tmp_path / "guard_no_dpapi.db"
        cfg = AlembicConfig()
        cfg.set_main_option(
            "script_location", str(project_root / "src/feature_locator/db/migrations")
        )
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(cfg, "head")
        _set_all_production_envs(monkeypatch, db_path=db_path)
        with pytest.raises(RuntimeError):
            create_default_app()
