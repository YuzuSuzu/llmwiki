"""TOTP secret を DPAPI で wrap/unwrap するラッパ (T16 Phase 9c、NFR-S-23)。

T07 の ``users.totp_secret`` 列に直接平文を入れていた状態を解消する。
本ラッパは ``users_repo`` を touch せず、application 層の保存 / 取得時に
``store`` / ``retrieve`` を挟む形で使う想定 (UserAdminService 拡張で結線)。

設計上の位置づけ:
    ``feature_locator.auth`` (非レイヤ glue) に置く。``infrastructure``
    から ``CredentialProvider`` を import するため、レイヤ違反にならない。
"""

from __future__ import annotations

import base64
import logging

from feature_locator.infrastructure.credential.dpapi_provider import (
    CredentialProvider,
    DpapiScope,
)

logger = logging.getLogger(__name__)


class TotpSecretStorage:
    """TOTP Base32 secret を DPAPI で wrap/unwrap するヘルパ。

    DB の ``users.totp_secret`` 列 (TEXT) に保存する都合上、wrap 後 bytes は
    ``base64`` で文字列化する。retrieve 時は逆変換し Base32 平文 secret を返す。
    """

    def __init__(
        self,
        provider: CredentialProvider,
        *,
        scope: DpapiScope = "machine",
    ) -> None:
        """Args: provider: DPAPI / Fake provider。scope: ``machine`` / ``user``。"""
        self._provider = provider
        self._scope = scope

    def store(self, plain_secret: str) -> str:
        """Base32 secret を DPAPI 暗号化済 base64 文字列に変換する。

        Args:
            plain_secret: Base32 エンコード TOTP secret。

        Returns:
            DPAPI 暗号化済 → base64 文字列 (DB に保存する値)。

        Raises:
            ValueError: ``plain_secret`` が空。
        """
        if not plain_secret:
            raise ValueError("plain_secret must be non-empty")
        blob = self._provider.protect(
            plain_secret.encode("utf-8"), scope=self._scope
        )
        return base64.b64encode(blob).decode("ascii")

    def retrieve(self, stored_value: str) -> str:
        """DB 保存値から平文 Base32 secret を復元する。

        Args:
            stored_value: ``store`` で得た base64 文字列。

        Returns:
            Base32 secret。

        Raises:
            ValueError: ``stored_value`` が空 / base64 でない。
            RuntimeError: 復号失敗 (provider 側起因)。
        """
        if not stored_value:
            raise ValueError("stored_value must be non-empty")
        try:
            blob = base64.b64decode(stored_value.encode("ascii"))
        except Exception as exc:
            raise ValueError(f"invalid base64 stored value: {exc}") from exc
        plain = self._provider.unprotect(blob)
        return plain.decode("utf-8")
