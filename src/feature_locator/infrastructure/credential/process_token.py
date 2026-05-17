"""呼出プロセスの実 SID を OS トークンから取得するヘルパ (T24-O P2 #2)。

OBO (On-Behalf-Of) CLI の admin SID 自己申告攻撃を防ぐため、
``OpenProcessToken`` + ``GetTokenInformation(TokenUser)`` で実 SID を
取得し、CLI で渡される ``--admin-sid`` 値と突合する。

設計:
    - ``get_current_process_sid()`` のみを公開 (純粋関数、副作用なし)
    - pywin32 (``win32security`` / ``win32api``) が import 不能なら
      ``None`` を返す (例外を投げない)。CLI 側で fail-secure / fail-safe
      を判断する (``FL_ENV=production`` なら必須化、それ以外は warning)
    - 既存 ``sid_resolver.py`` / ``dpapi_provider.py`` と同様の
      ``try/except ImportError`` パターンに揃える

参照:
    - T24-H 監査レポート P2 #2: OBO 認可が admin SID 自己申告のみ
    - NFR-S-04 (Windows トークン検証), FR-18 (OBO 認可)
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: pywin32 (``win32security`` + ``win32api``) インポート可否フラグ。
_PYWIN32_AVAILABLE: bool = False
_win32security: Any = None
_win32api: Any = None

try:
    import win32api as _win32api_module  # type: ignore[import-not-found,unused-ignore]
    import win32security as _win32security_module  # type: ignore[import-not-found,unused-ignore]

    _win32api = _win32api_module
    _win32security = _win32security_module
    _PYWIN32_AVAILABLE = True
except ImportError:
    # 例外を握り潰さず INFO ログだけ残す。CLI 側で fail-secure 判定。
    logger.info(
        "pywin32 (win32security/win32api) not available; "
        "get_current_process_sid() will return None"
    )


#: ``OpenProcessToken`` に渡す access right。``TOKEN_QUERY`` のみで十分。
#: pywin32 が無い環境でも import エラーにしないよう、定数として保持する
#: (実値は ``win32security.TOKEN_QUERY`` と同値 ``0x0008``)。
_TOKEN_QUERY: int = 0x0008


def pywin32_available() -> bool:
    """pywin32 (``win32security`` + ``win32api``) が利用可能か。

    Returns:
        両モジュールが import できていれば ``True``。
        テスト / production guard 判定で参照する。
    """
    return _PYWIN32_AVAILABLE


def get_current_process_sid() -> str | None:
    """現在のプロセスの実行ユーザの SID 文字列を返す。

    実装手順:
        1. ``win32api.GetCurrentProcess()`` でプロセスハンドル取得
        2. ``win32security.OpenProcessToken(handle, TOKEN_QUERY)`` で
           プロセストークン取得
        3. ``win32security.GetTokenInformation(token, TokenUser)`` で
           ``(SID_AND_ATTRIBUTES,)`` を取得
        4. ``win32security.ConvertSidToStringSid(sid)`` で文字列化

    Returns:
        ``S-1-5-21-...`` 形式の SID 文字列。pywin32 未インストール
        または取得失敗時は ``None``。

    Notes:
        - 例外は握り潰し、INFO ログのみ残す。呼出側で None を
          fail-secure か fail-safe か判断する責務を持つ。
        - 戻り値の SID は OS から得た実値であり、CLI 引数の自己申告
          値と異なる可能性がある → 呼出側で必ず突合すること。
    """
    if not _PYWIN32_AVAILABLE or _win32security is None or _win32api is None:
        return None
    try:
        # GetCurrentProcess は擬似ハンドル (-1)。OpenProcessToken に渡す。
        process_handle = _win32api.GetCurrentProcess()
        token = _win32security.OpenProcessToken(process_handle, _TOKEN_QUERY)
        try:
            # TokenUser は ``win32security.TokenUser`` の整数定数。
            # 戻り値は ``(sid, attributes)`` tuple。
            token_user = _win32security.GetTokenInformation(
                token, _win32security.TokenUser
            )
            sid_obj = token_user[0]
            sid_str = _win32security.ConvertSidToStringSid(sid_obj)
            return str(sid_str) if sid_str else None
        finally:
            # トークンハンドルは明示的に閉じる (PyHANDLE は GC 任せだが
            # 早期解放で auditor を満たす)。
            try:
                token.Close()
            except Exception:
                # Close 失敗は本質的な失敗ではない。診断ログのみ。
                logger.debug("get_current_process_sid: token.Close() failed")
    except Exception as exc:
        # pywin32 はネイティブ例外を投げ得る (pywintypes.error 等)。
        # 個別 except では補足しきれないため広めに捕捉し、ログに型名を残す。
        logger.info(
            "get_current_process_sid: failed to obtain SID",
            extra={"error_type": type(exc).__name__, "error": str(exc)[:160]},
        )
        return None
