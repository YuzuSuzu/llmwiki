"""``FL_COOKIE_SECURE`` の Cookie secure 属性反映テスト (R2-m-1 / NFR-S-04)。

``api.constants.COOKIE_SECURE`` は module load 時に環境変数を読むため、
``importlib.reload`` で再評価して env → constants の伝播を検証する。
"""

from __future__ import annotations

import importlib

import pytest

from feature_locator.api import constants as constants_module


@pytest.fixture(autouse=True)
def _restore_constants() -> None:
    """テスト終了時に module を素の env で再 reload して副作用を消す。"""
    yield
    importlib.reload(constants_module)


class TestCookieSecureEnv:
    """``FL_COOKIE_SECURE`` を env 経由で切り替えた場合の反映。"""

    def test_secure_true_when_env_is_1(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FL_COOKIE_SECURE", "1")
        reloaded = importlib.reload(constants_module)
        assert reloaded.COOKIE_SECURE is True

    def test_secure_true_when_env_is_truthy_alias(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``"true"`` / ``"yes"`` / ``"on"`` も True。"""
        for raw in ("true", "TRUE", "yes", "On"):
            monkeypatch.setenv("FL_COOKIE_SECURE", raw)
            reloaded = importlib.reload(constants_module)
            assert reloaded.COOKIE_SECURE is True, f"failed for raw={raw!r}"

    def test_secure_false_when_env_is_0(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FL_COOKIE_SECURE", "0")
        reloaded = importlib.reload(constants_module)
        assert reloaded.COOKIE_SECURE is False

    def test_secure_false_when_env_is_empty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FL_COOKIE_SECURE", "")
        reloaded = importlib.reload(constants_module)
        assert reloaded.COOKIE_SECURE is False

    def test_secure_false_when_env_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FL_COOKIE_SECURE", raising=False)
        reloaded = importlib.reload(constants_module)
        assert reloaded.COOKIE_SECURE is False
