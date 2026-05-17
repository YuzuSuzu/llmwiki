"""``infrastructure.credential.process_token`` 単体テスト (T24-O P2 #2)。

pywin32 が CI (Linux / pywin32 不在 Windows) では利用不能のため、
モジュール内の private シンボル ``_PYWIN32_AVAILABLE`` /
``_win32security`` / ``_win32api`` を monkeypatch で差し替えて
3 ケース (利用可能 + 取得成功 / 利用可能 + 取得失敗 / 利用不能) を
検証する。

検証観点:
    1. pywin32 利用不能 → ``get_current_process_sid()`` は ``None``
    2. pywin32 利用可能 + 正常 → SID 文字列を返す
    3. pywin32 利用可能 + native 例外 → ``None`` (例外を握り潰し)
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from feature_locator.infrastructure.credential import process_token


def test_pywin32_unavailable_returns_none(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """pywin32 未インストール → ``get_current_process_sid()`` は ``None``。"""
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)
    monkeypatch.setattr(process_token, "_win32security", None)
    monkeypatch.setattr(process_token, "_win32api", None)

    with caplog.at_level(logging.INFO, logger=process_token.__name__):
        result = process_token.get_current_process_sid()

    assert result is None
    assert process_token.pywin32_available() is False


def test_returns_sid_string_when_token_query_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OS トークン取得成功時、``ConvertSidToStringSid`` の戻り値を文字列で返す。"""

    expected_sid = "S-1-5-21-1111-2222-3333-4444"

    class _FakeToken:
        """``OpenProcessToken`` の戻り値を模した PyHANDLE 風オブジェクト。"""

        closed = False

        def Close(self) -> None:
            self.closed = True

    fake_token = _FakeToken()

    class _FakeWin32Api:
        def GetCurrentProcess(self) -> int:
            # pywin32 では擬似ハンドル -1 を返すが、テスト目的は値そのものでなく
            # OpenProcessToken に渡るかどうかなので任意の int で OK。
            return -1

    class _FakeWin32Security:
        # TokenUser の値は pywin32 定数 (整数)。任意で OK。
        TokenUser: int = 1

        def OpenProcessToken(
            self, handle: int, access: int
        ) -> _FakeToken:
            assert handle == -1, "GetCurrentProcess() の戻り値が渡されるべき"
            assert access == process_token._TOKEN_QUERY, (
                "TOKEN_QUERY のみで開かれるべき (最小権限の原則)"
            )
            return fake_token

        def GetTokenInformation(
            self, token: _FakeToken, info_class: int
        ) -> tuple[Any, int]:
            assert token is fake_token
            assert info_class == self.TokenUser
            # 実際の pywin32 は ``(sid_obj, attributes)`` tuple を返す。
            return ("<sid-obj>", 0)

        def ConvertSidToStringSid(self, sid_obj: Any) -> str:
            assert sid_obj == "<sid-obj>"
            return expected_sid

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(process_token, "_win32api", _FakeWin32Api())
    monkeypatch.setattr(process_token, "_win32security", _FakeWin32Security())

    result = process_token.get_current_process_sid()

    assert result == expected_sid
    assert fake_token.closed is True, "トークンハンドルは Close されるべき"


def test_returns_none_on_native_exception(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``OpenProcessToken`` が native 例外を投げたら ``None`` を返し INFO ログ。"""

    class _FakeWin32Api:
        def GetCurrentProcess(self) -> int:
            return -1

    class _FakeWin32Security:
        TokenUser: int = 1

        def OpenProcessToken(
            self, handle: int, access: int
        ) -> Any:
            raise RuntimeError("simulated pywintypes.error")

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(process_token, "_win32api", _FakeWin32Api())
    monkeypatch.setattr(process_token, "_win32security", _FakeWin32Security())

    with caplog.at_level(logging.INFO, logger=process_token.__name__):
        result = process_token.get_current_process_sid()

    assert result is None
    # INFO ログに失敗が記録されていること
    assert any(
        "failed to obtain SID" in record.getMessage()
        for record in caplog.records
    )


def test_pywin32_available_reflects_module_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``pywin32_available()`` は ``_PYWIN32_AVAILABLE`` の真値を返す。"""
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    assert process_token.pywin32_available() is True

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)
    assert process_token.pywin32_available() is False
