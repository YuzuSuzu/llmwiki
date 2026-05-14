"""Windows username → SID 解決の具象実装 (T07 Phase 9a)。

``pywin32`` の ``win32security.LookupAccountName`` を用いる。
``pywin32`` が無い環境 (Linux CI、テスト等) でも本モジュールの import が
失敗しないように try/except で吸収する。利用不能な状態で ``resolve_*``
を呼ぶと ``None`` を返す (例外を投げない、404 相当)。

参照:
- doc/output/01_requirements.md v1.0 FR-16 (SID マッピング)
- doc/output/02_functional_design.md v0.4 §2 AuthN ミドルウェア
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: pywin32 がインポートできたかのフラグ
_PYWIN32_AVAILABLE: bool = False
_win32security: Any = None

try:
    import win32security as _win32security_module  # type: ignore[import-not-found]

    _win32security = _win32security_module
    _PYWIN32_AVAILABLE = True
except ImportError:
    logger.info("pywin32 not available; SID resolution will return None")


class LookupAccountSidResolver:
    """``win32security.LookupAccountName`` 経由の SidResolver 実装。"""

    def __init__(self, *, system_name: str | None = None) -> None:
        """初期化。

        Args:
            system_name: 対象システム名 (``None`` でローカル / 既定 DC)。
        """
        self._system_name = system_name

    @property
    def available(self) -> bool:
        """pywin32 が利用可能か。"""
        return _PYWIN32_AVAILABLE

    def resolve_username_to_sid(self, username: str) -> str | None:
        """ログイン名から SID 文字列を取得する。

        Args:
            username: ``DOMAIN\\user`` / ``user`` / UPN 形式。

        Returns:
            ``S-1-5-21-...`` SID 文字列。利用不能環境や未解決時は ``None``。
        """
        if not username:
            return None
        if not _PYWIN32_AVAILABLE or _win32security is None:
            return None
        try:
            sid_obj, _domain, _type = _win32security.LookupAccountName(
                self._system_name, username
            )
            return _win32security.ConvertSidToStringSid(sid_obj)
        except Exception as exc:
            logger.info(
                "LookupAccountName failed",
                extra={"username": username, "error": str(exc)},
            )
            return None
