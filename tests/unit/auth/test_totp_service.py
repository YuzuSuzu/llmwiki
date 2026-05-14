"""TotpService の単体テスト (T07 Phase 9a)。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from feature_locator.domain.services.totp_service import TOTP_WINDOW, TotpService


@pytest.fixture
def totp() -> TotpService:
    """既定パラメータ (step=30s, digits=6) で構成。"""
    return TotpService()


def test_generate_secret_is_base32(totp: TotpService) -> None:
    """secret は A-Z / 2-7 のみで構成され、長さは固定。"""
    s = totp.generate_secret()
    assert len(s) == 32  # 20 bytes → 32 base32 chars (no padding)
    assert all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for c in s)


def test_verify_code_now(totp: TotpService) -> None:
    """現在時刻で生成したコードは検証成功。"""
    secret = totp.generate_secret()
    now = datetime(2026, 5, 14, 12, 0, 0)
    code = totp.generate_code(secret, now=now)
    assert totp.verify_code(secret, code, now=now) is True


def test_verify_code_within_window(totp: TotpService) -> None:
    """±1 step (±30s) ずれた時刻のコードは window 内で受理。"""
    secret = totp.generate_secret()
    base = datetime(2026, 5, 14, 12, 0, 0)
    # 30 秒前に生成したコードを現在で検証
    code_past = totp.generate_code(secret, now=base - timedelta(seconds=30))
    assert totp.verify_code(secret, code_past, now=base, window=TOTP_WINDOW) is True


def test_verify_code_outside_window(totp: TotpService) -> None:
    """±2 step 以上ずれたコードは拒否。"""
    secret = totp.generate_secret()
    base = datetime(2026, 5, 14, 12, 0, 0)
    code_old = totp.generate_code(secret, now=base - timedelta(seconds=120))
    assert totp.verify_code(secret, code_old, now=base, window=TOTP_WINDOW) is False


def test_verify_code_rejects_non_numeric(totp: TotpService) -> None:
    """数字以外の入力は False。"""
    secret = totp.generate_secret()
    now = datetime(2026, 5, 14, 12, 0, 0)
    assert totp.verify_code(secret, "abcdef", now=now) is False
    assert totp.verify_code(secret, "12345", now=now) is False  # 5 桁
    assert totp.verify_code(secret, "", now=now) is False


def test_verify_code_invalid_secret_returns_false(totp: TotpService) -> None:
    """不正な Base32 secret でも False を返す (例外なし)。"""
    now = datetime(2026, 5, 14, 12, 0, 0)
    assert totp.verify_code("not-base32!!", "123456", now=now) is False


def test_provisioning_uri_contains_required_fields(totp: TotpService) -> None:
    """provisioning_uri が otpauth:// スキームと必要パラメータを含む。"""
    secret = totp.generate_secret()
    uri = totp.provisioning_uri(secret, "alice", issuer="FL Test")
    assert uri.startswith("otpauth://totp/")
    assert "secret=" in uri
    assert "issuer=FL%20Test" in uri
    assert "algorithm=SHA1" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


def test_provisioning_uri_requires_username(totp: TotpService) -> None:
    """username が空なら ValueError。"""
    with pytest.raises(ValueError):
        totp.provisioning_uri("ABCDEFGH", "")
