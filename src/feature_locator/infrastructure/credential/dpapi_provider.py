"""DPAPI シークレット保管プロバイダ (T16 Phase 9c、NFR-S-18 / NFR-S-23)。

Windows DPAPI (``CryptProtectData`` / ``CryptUnprotectData``) を用いて
TOTP secret / Anchor 鍵 / Backup 鍵を機密保管する。

設計:
    - ``DpapiCredentialProvider`` (Windows + pywin32 必須、本番用)
    - pywin32 不在環境では ``RuntimeError``、テストは ``FakeCredentialProvider``
      (XOR / static key) を fixture で差し替え
    - ``protect(plain, scope)``: ``machine`` / ``user`` を切替
    - 既存 ``LookupAccountSidResolver`` と同じディレクトリに配置

参照:
- doc/output/01_requirements.md v1.0 NFR-S-18 / NFR-S-23
"""

from __future__ import annotations

import logging
import os
from typing import Any, Literal, Protocol

logger = logging.getLogger(__name__)

#: スコープ列挙 (DPAPI ``CRYPTPROTECT_LOCAL_MACHINE`` を切替)。
DpapiScope = Literal["machine", "user"]

#: pywin32 (``win32crypt``) インポート可否フラグ。
_PYWIN32_CRYPT_AVAILABLE: bool = False
_win32crypt: Any = None

try:
    import win32crypt as _win32crypt_module  # type: ignore[import-not-found]

    _win32crypt = _win32crypt_module
    _PYWIN32_CRYPT_AVAILABLE = True
except ImportError:
    logger.info("pywin32 (win32crypt) not available; DpapiCredentialProvider disabled")


#: ``CryptProtectData`` の ``CRYPTPROTECT_LOCAL_MACHINE`` フラグ値。
_CRYPTPROTECT_LOCAL_MACHINE: int = 0x4

#: ``CryptProtectData`` の ``CRYPTPROTECT_UI_FORBIDDEN`` フラグ値 (対話禁止)。
_CRYPTPROTECT_UI_FORBIDDEN: int = 0x1

#: DPAPI OptionalEntropy 環境変数名 (Major-T16-3 / Minor-T16-5)。
#: 設定されていれば ``utf-8`` バイト列を entropy として用いることで、
#: 同一マシン上の他プロセスからの ``CryptUnprotectData`` を防ぐ。
_DPAPI_ENTROPY_ENV: str = "FL_DPAPI_ENTROPY"


def _resolve_entropy() -> bytes | None:
    """``FL_DPAPI_ENTROPY`` を解決する (未設定なら None)。"""
    raw = os.environ.get(_DPAPI_ENTROPY_ENV)
    if not raw:
        return None
    return raw.encode("utf-8")


class CredentialProvider(Protocol):
    """シークレット保管 Port (テストで Fake に差し替え)。"""

    def protect(self, plain: bytes, *, scope: DpapiScope = "machine") -> bytes:
        """平文を暗号化済 bytes に変換する。"""
        ...

    def unprotect(self, blob: bytes) -> bytes:
        """暗号化 bytes を平文に戻す。"""
        ...


class DpapiCredentialProvider:
    """Windows DPAPI 具象。pywin32 不在環境では ``RuntimeError``。"""

    def __init__(self, *, allow_missing_pywin32: bool = False) -> None:
        """Args: allow_missing_pywin32: True なら import 失敗を許容 (smoke 用)。"""
        if not _PYWIN32_CRYPT_AVAILABLE and not allow_missing_pywin32:
            raise RuntimeError(
                "pywin32 (win32crypt) is required for DpapiCredentialProvider"
            )

    @property
    def available(self) -> bool:
        """pywin32 が利用可能か。"""
        return _PYWIN32_CRYPT_AVAILABLE

    def protect(self, plain: bytes, *, scope: DpapiScope = "machine") -> bytes:
        """``CryptProtectData`` で暗号化する。

        Args:
            plain: 平文バイト列 (例: TOTP secret の utf-8 bytes)。
            scope: ``machine`` (DPAPI_LOCAL_MACHINE) / ``user`` (default)。

        Returns:
            DPAPI blob bytes。

        Raises:
            RuntimeError: pywin32 が無い環境。
            ValueError: ``plain`` が空。
        """
        if not plain:
            raise ValueError("plain must be non-empty")
        if not _PYWIN32_CRYPT_AVAILABLE or _win32crypt is None:
            raise RuntimeError("pywin32 not available; cannot DPAPI protect")
        flags = _CRYPTPROTECT_UI_FORBIDDEN
        if scope == "machine":
            flags |= _CRYPTPROTECT_LOCAL_MACHINE
        # CryptProtectData(DataIn, DataDescr, OptionalEntropy, Reserved, PromptStruct, Flags)
        # entropy が設定されていれば同マシン上の他プロセスからの復号を防ぐ (Major-T16-3)。
        entropy = _resolve_entropy()
        blob = _win32crypt.CryptProtectData(
            plain, "feature_locator", entropy, None, None, flags
        )
        return bytes(blob)

    def unprotect(self, blob: bytes) -> bytes:
        """``CryptUnprotectData`` で復号する。

        Returns:
            復号済バイト列。

        Raises:
            RuntimeError: pywin32 が無い環境、または復号失敗。
        """
        if not blob:
            raise ValueError("blob must be non-empty")
        if not _PYWIN32_CRYPT_AVAILABLE or _win32crypt is None:
            raise RuntimeError("pywin32 not available; cannot DPAPI unprotect")
        try:
            # entropy が protect 時に使われていれば、復号にも同じ entropy が必要 (Major-T16-3)。
            entropy = _resolve_entropy()
            _desc, data = _win32crypt.CryptUnprotectData(
                blob, entropy, None, None, _CRYPTPROTECT_UI_FORBIDDEN
            )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"CryptUnprotectData failed: {exc}") from exc
        return bytes(data)


class FakeCredentialProvider:
    """テスト用 ``CredentialProvider`` (XOR + static key、本番禁止)。

    本実装は **DPAPI と互換性なし**。pywin32 不在 CI / unit テストでの
    ``store`` / ``retrieve`` 動作を検証する目的のみに使う。
    """

    #: XOR 用静的キー (テスト専用、本番に流用しないこと)。
    _STATIC_KEY: bytes = b"feature_locator_test_dpapi_key__"

    def protect(self, plain: bytes, *, scope: DpapiScope = "machine") -> bytes:
        """XOR で偽暗号化する (scope は無視)。"""
        if not plain:
            raise ValueError("plain must be non-empty")
        key = (self._STATIC_KEY * ((len(plain) // len(self._STATIC_KEY)) + 1))[
            : len(plain)
        ]
        return bytes(a ^ b for a, b in zip(plain, key, strict=False))

    def unprotect(self, blob: bytes) -> bytes:
        """XOR で復号する。"""
        if not blob:
            raise ValueError("blob must be non-empty")
        return self.protect(blob)
