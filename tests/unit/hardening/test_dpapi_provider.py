"""DpapiCredentialProvider / FakeCredentialProvider のユニットテスト (T16)。"""

from __future__ import annotations

import pytest

from feature_locator.infrastructure.credential.dpapi_provider import (
    _PYWIN32_CRYPT_AVAILABLE,
    DpapiCredentialProvider,
    FakeCredentialProvider,
)


class TestFakeCredentialProvider:
    def test_round_trip(self) -> None:
        provider = FakeCredentialProvider()
        plain = b"hello world"
        blob = provider.protect(plain)
        assert blob != plain
        recovered = provider.unprotect(blob)
        assert recovered == plain

    def test_empty_plain_rejected(self) -> None:
        provider = FakeCredentialProvider()
        with pytest.raises(ValueError):
            provider.protect(b"")

    def test_empty_blob_rejected(self) -> None:
        provider = FakeCredentialProvider()
        with pytest.raises(ValueError):
            provider.unprotect(b"")


class TestDpapiCredentialProvider:
    def test_init_requires_pywin32(self) -> None:
        if _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip("pywin32 is available; cannot test rejection branch")
        with pytest.raises(RuntimeError, match="pywin32"):
            DpapiCredentialProvider()

    def test_allow_missing_pywin32_for_smoke(self) -> None:
        # smoke 用フラグでインスタンス化のみ可能
        provider = DpapiCredentialProvider(allow_missing_pywin32=True)
        assert provider.available is _PYWIN32_CRYPT_AVAILABLE

    def test_protect_unprotect_round_trip_on_real_pywin32(self) -> None:
        if not _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip("pywin32 not available")
        provider = DpapiCredentialProvider()
        plain = b"super-secret-totp"
        blob = provider.protect(plain, scope="machine")
        assert blob != plain
        recovered = provider.unprotect(blob)
        assert recovered == plain

    def test_protect_fails_without_pywin32(self) -> None:
        if _PYWIN32_CRYPT_AVAILABLE:
            pytest.skip("pywin32 available; cannot test failure branch")
        provider = DpapiCredentialProvider(allow_missing_pywin32=True)
        with pytest.raises(RuntimeError, match="pywin32"):
            provider.protect(b"x")
