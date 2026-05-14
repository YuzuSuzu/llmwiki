"""TotpSecretStorage のユニットテスト (T16 Phase 9c、NFR-S-23)。"""

from __future__ import annotations

import pytest

from feature_locator.auth.totp_secret_storage import TotpSecretStorage
from feature_locator.infrastructure.credential.dpapi_provider import (
    FakeCredentialProvider,
)


class TestTotpSecretStorage:
    def test_store_then_retrieve_round_trip(self) -> None:
        storage = TotpSecretStorage(FakeCredentialProvider())
        plain = "JBSWY3DPEHPK3PXP"  # Base32 サンプル
        stored = storage.store(plain)
        assert stored != plain
        recovered = storage.retrieve(stored)
        assert recovered == plain

    def test_store_returns_base64_text(self) -> None:
        storage = TotpSecretStorage(FakeCredentialProvider())
        stored = storage.store("ABCDEF234567")
        # base64 文字集合のみ
        import string

        assert set(stored) <= set(string.ascii_letters + string.digits + "+/=")

    def test_empty_secret_rejected(self) -> None:
        storage = TotpSecretStorage(FakeCredentialProvider())
        with pytest.raises(ValueError):
            storage.store("")

    def test_empty_stored_rejected(self) -> None:
        storage = TotpSecretStorage(FakeCredentialProvider())
        with pytest.raises(ValueError):
            storage.retrieve("")

    def test_invalid_base64_rejected(self) -> None:
        storage = TotpSecretStorage(FakeCredentialProvider())
        with pytest.raises(ValueError):
            storage.retrieve("!!! not base64 !!!")
