"""TOTP (RFC 6238) ドメインサービス (T07 Phase 9a)。

標準ライブラリのみで実装する (``hmac`` / ``hashlib`` / ``base64`` / ``secrets``)。
追加依存 ``pyotp`` は採用しない (PoC 簡潔性 / 監査容易性)。

仕様:
- アルゴリズム: SHA-1 (RFC 6238 既定、authenticator 互換性のため)
- 桁数: 6 桁
- step: 30 秒
- secret: 20 バイト (160 bit)、Base32 エンコード

参照:
- doc/output/01_requirements.md v1.0 NFR-S-05 (認証必須) / NFR-S-26 (step-up MFA)
- doc/output/02_functional_design.md v0.4 §2 StepUpService
"""

from __future__ import annotations

import base64
import calendar
import hashlib
import hmac
import logging
import secrets
import struct
from datetime import UTC, datetime
from urllib.parse import quote

logger = logging.getLogger(__name__)


def _utc_posix_seconds(now: datetime) -> int:
    """``datetime`` を **常に UTC として扱い** POSIX 秒に変換する (T24-D)。

    Python の ``datetime.timestamp()`` は tz-naive datetime を
    「ローカルタイム」として解釈してしまう (POSIX 仕様)。サーバが JST
    (UTC+9) の Windows 上で動く場合、naive UTC を渡すと POSIX 秒が
    9 時間ずれ、外部 authenticator アプリ (Google Authenticator 等) が
    生成する正しい TOTP コードが恒久的に拒否される。

    本関数は防御コードとして:
        - tz-aware: ``astimezone(UTC).timestamp()`` で UTC 起点の POSIX 秒
        - tz-naive: ``calendar.timegm(utctimetuple())`` で
                    「naive を UTC とみなした」POSIX 秒
    のいずれにも一致する整数秒を返す。これにより上流 ``Clock`` 実装が
    aware / naive どちらでも (テスト Fake 含め) 同じ結果になる。

    Args:
        now: 現在時刻 (UTC を意図したもの)。

    Returns:
        UTC エポック秒 (整数)。
    """
    if now.tzinfo is None:
        # naive datetime を「UTC として」秒変換する (calendar.timegm は UTC 前提)
        return calendar.timegm(now.utctimetuple())
    # aware: UTC に正規化してから POSIX 秒を取る
    return int(now.astimezone(UTC).timestamp())

#: TOTP secret のバイト長 (RFC 4226 推奨 160bit)
_SECRET_BYTES: int = 20
#: TOTP step (秒、RFC 6238 既定)
_TOTP_STEP_SECONDS: int = 30
#: TOTP 桁数
_TOTP_DIGITS: int = 6
#: TOTP 検証 window (±N step、N=1 で 90 秒許容)
TOTP_WINDOW: int = 1


class TotpService:
    """RFC 6238 TOTP の secret 生成 / 検証 / provisioning URI 生成。"""

    def __init__(
        self,
        *,
        step_seconds: int = _TOTP_STEP_SECONDS,
        digits: int = _TOTP_DIGITS,
    ) -> None:
        """初期化。

        Args:
            step_seconds: TOTP step (既定 30 秒)。
            digits: コード桁数 (既定 6)。
        """
        if step_seconds <= 0:
            raise ValueError("step_seconds must be positive")
        if digits not in (6, 7, 8):
            raise ValueError("digits must be 6, 7, or 8")
        self._step_seconds = int(step_seconds)
        self._digits = int(digits)

    def generate_secret(self) -> str:
        """新しい Base32 エンコード TOTP secret を返す (パディング除去)。"""
        raw = secrets.token_bytes(_SECRET_BYTES)
        encoded = base64.b32encode(raw).decode("ascii").rstrip("=")
        return encoded

    def _decode_secret(self, secret: str) -> bytes:
        """Base32 secret をバイト列に戻す。

        Raises:
            ValueError: 不正な Base32 文字列。
        """
        normalized = secret.strip().upper().replace(" ", "")
        # Base32 は 8 の倍数長にパディングする必要がある
        padding = (-len(normalized)) % 8
        try:
            return base64.b32decode(normalized + "=" * padding)
        except Exception as exc:
            raise ValueError("invalid base32 totp secret") from exc

    def _compute_code(self, secret_bytes: bytes, counter: int) -> str:
        """HOTP 計算 (RFC 4226 §5.3) を実行して 6 桁の TOTP を返す。"""
        msg = struct.pack(">Q", counter)
        mac = hmac.new(secret_bytes, msg, hashlib.sha1).digest()
        offset = mac[-1] & 0x0F
        binary_code = (
            (mac[offset] & 0x7F) << 24
            | (mac[offset + 1] & 0xFF) << 16
            | (mac[offset + 2] & 0xFF) << 8
            | (mac[offset + 3] & 0xFF)
        )
        modulo = 10**self._digits
        return str(binary_code % modulo).zfill(self._digits)

    def generate_code(self, secret: str, *, now: datetime) -> str:
        """指定時刻における現在の TOTP コードを返す (テスト / デバッグ用)。

        Args:
            secret: Base32 secret。
            now: 評価時刻 (UTC 想定。tz-aware/naive 双方を受け付け、
                naive は **UTC として解釈** する)。

        Returns:
            ``digits`` 桁の数字文字列。
        """
        # T24-D: tz-naive datetime の timestamp() ローカル解釈ズレを回避
        timestamp = _utc_posix_seconds(now)
        counter = timestamp // self._step_seconds
        return self._compute_code(self._decode_secret(secret), counter)

    def verify_code(
        self,
        secret: str,
        code: str,
        *,
        now: datetime,
        window: int = TOTP_WINDOW,
    ) -> bool:
        """提示された TOTP コードが受理可能か判定する。

        Args:
            secret: Base32 secret。
            code: ユーザ提示コード (6 桁数字文字列)。
            now: 評価時刻 (UTC 想定。tz-aware/naive 双方を受け付け、
                naive は **UTC として解釈** する)。
            window: ±N step まで許容 (clock drift 吸収)。

        Returns:
            一致したら ``True``、不一致 / 形式不正なら ``False``。
        """
        if not code or not code.isdigit() or len(code) != self._digits:
            return False
        if window < 0:
            raise ValueError("window must be non-negative")

        try:
            key = self._decode_secret(secret)
        except ValueError:
            return False

        # T24-D: tz-naive datetime の timestamp() ローカル解釈ズレを回避
        timestamp = _utc_posix_seconds(now)
        counter = timestamp // self._step_seconds
        for delta in range(-window, window + 1):
            candidate = self._compute_code(key, counter + delta)
            # 定数時間比較
            if hmac.compare_digest(candidate, code):
                return True
        return False

    def provisioning_uri(
        self,
        secret: str,
        username: str,
        *,
        issuer: str = "Feature Locator",
    ) -> str:
        """authenticator アプリ向け ``otpauth://`` URI を生成する。

        Args:
            secret: Base32 secret。
            username: ラベルに使うユーザ名。
            issuer: 表示する発行者名。

        Returns:
            ``otpauth://totp/<issuer>:<user>?secret=...&issuer=...&...``
        """
        if not username:
            raise ValueError("username must not be empty")
        if not secret:
            raise ValueError("secret must not be empty")
        label = f"{issuer}:{username}"
        query = (
            f"secret={quote(secret)}"
            f"&issuer={quote(issuer)}"
            f"&algorithm=SHA1"
            f"&digits={self._digits}"
            f"&period={self._step_seconds}"
        )
        return f"otpauth://totp/{quote(label)}?{query}"
