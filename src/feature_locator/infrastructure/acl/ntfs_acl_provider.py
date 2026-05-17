"""NtfsAclProvider (Windows 固定具象、T15 Phase 9b、NFR-C-08)。

``win32security`` を用いて NTFS DACL を取得し、``AclProvider`` Protocol
を満たす。pywin32 不在環境では本モジュールの import 自体は成功するが、
``NtfsAclProvider`` のメソッド呼び出し時に ``RuntimeError`` を送出する
(テストは fixture で ``FakeAclProvider`` に差し替える前提)。

参照:
- doc/output/01_requirements.md v1.0 FR-15 / FR-16 / NFR-S-12 (Fail Closed)
- doc/output/04_architecture.md v0.4 §11 (3 層ACL キャッシュ)
- tests/spikes/spike_01_ntfs_acl_throughput.py (pywin32 呼出パターン)
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from feature_locator.domain.models.acl import AclEntry, EffectiveRights
from feature_locator.infrastructure.time.utc_clock import aware_utc_now

logger = logging.getLogger(__name__)

#: pywin32 がインポートできたかのフラグ。
_PYWIN32_AVAILABLE: bool = False
_win32security: Any = None
_ntsecuritycon: Any = None

try:
    import ntsecuritycon as _ntsecuritycon_module  # type: ignore[import-not-found]
    import win32security as _win32security_module  # type: ignore[import-not-found]

    _win32security = _win32security_module
    _ntsecuritycon = _ntsecuritycon_module
    _PYWIN32_AVAILABLE = True
except ImportError:
    logger.info("pywin32 not available; NtfsAclProvider will raise on call")


def _utcnow() -> datetime:
    """**tz-aware UTC** を返す (T24-J、Issue P1 #1)。

    旧実装は tz-naive を返していたが、``Clock`` Port 本番化と整合させ
    aware UTC で統一。``EffectiveRights.evaluated_at`` / ``AclEntry.synced_at``
    の消費側 (L2 cache / acl_repo) では ``ensure_aware_utc`` で
    naive レガシー値も受理する。
    """
    return aware_utc_now()


class NtfsAclProvider:
    """``AclProvider`` Protocol の Windows 固定具象実装。

    Notes:
        本実装は ``spike_01_ntfs_acl_throughput`` の評価ロジックを踏襲し、
        ユーザ SID 直指定 ACE のみ評価する。グループメンバーシップの解決
        (LookupAccountSid + token 評価) は T16 ハードニングで拡張予定。
    """

    def __init__(self, *, allow_missing_pywin32: bool = False) -> None:
        """初期化。

        Args:
            allow_missing_pywin32: ``True`` のとき pywin32 不在でも
                インスタンス化は可能 (メソッド呼出時に ``RuntimeError``)。
        """
        self._allow_missing = allow_missing_pywin32
        if not _PYWIN32_AVAILABLE and not allow_missing_pywin32:
            # pywin32 がなくても import_lint / 静的解析を妨げないため、
            # 本番起動経路では明示的にエラーを上げる。
            raise RuntimeError(
                "NtfsAclProvider requires pywin32 (Windows). "
                "Use FakeAclProvider in tests or pass allow_missing_pywin32=True."
            )

    @property
    def available(self) -> bool:
        """pywin32 が利用可能か。"""
        return _PYWIN32_AVAILABLE

    def _require_pywin32(self) -> None:
        """pywin32 が無いと続行不能な操作のガード。"""
        if not _PYWIN32_AVAILABLE:
            raise RuntimeError("pywin32 is not available on this host")

    def get_effective_rights(self, path: Path, sid: str) -> EffectiveRights:
        """指定パスに対する SID の effective rights を取得する (NFR-P-11)。

        Args:
            path: 対象ファイル/フォルダの絶対パス。
            sid: Windows SID 文字列。

        Returns:
            ``EffectiveRights``。

        Raises:
            RuntimeError: pywin32 不在。
            FileNotFoundError: パスが存在しない。
            PermissionError: SD 取得拒否 (Fail Closed NFR-S-12)。
        """
        self._require_pywin32()
        if not path.exists():
            raise FileNotFoundError(str(path))

        try:
            sd = _win32security.GetFileSecurity(
                str(path), _win32security.DACL_SECURITY_INFORMATION
            )
        except Exception as exc:
            logger.warning(
                "GetFileSecurity failed",
                extra={"path": str(path), "error": str(exc)},
            )
            raise PermissionError(f"cannot read SD: {path}") from exc

        dacl = sd.GetSecurityDescriptorDacl()
        if dacl is None:
            # DACL 無し = フルアクセス許可と解釈 (spike_01 と同様)
            return EffectiveRights(sid=sid, can_read=True, evaluated_at=_utcnow())

        target_sid = _win32security.ConvertStringSidToSid(sid)
        allow_mask = 0
        deny_mask = 0
        for i in range(dacl.GetAceCount()):
            ace_type, _ace_flags, mask, ace_sid = _unpack_ace(dacl.GetAce(i))
            if ace_sid != target_sid:
                continue
            if ace_type == _win32security.ACCESS_DENIED_ACE_TYPE:
                deny_mask |= mask
            elif ace_type == _win32security.ACCESS_ALLOWED_ACE_TYPE:
                allow_mask |= mask

        effective = allow_mask & ~deny_mask
        can_read = bool(effective & _ntsecuritycon.FILE_GENERIC_READ)
        return EffectiveRights(sid=sid, can_read=can_read, evaluated_at=_utcnow())

    def get_security_descriptor_hash(self, path: Path) -> str:
        """NTFS Security Descriptor 全体の SHA256 hex (drift 検出用)。"""
        self._require_pywin32()
        if not path.exists():
            raise FileNotFoundError(str(path))

        flags = (
            _win32security.OWNER_SECURITY_INFORMATION
            | _win32security.GROUP_SECURITY_INFORMATION
            | _win32security.DACL_SECURITY_INFORMATION
        )
        try:
            sd = _win32security.GetFileSecurity(str(path), flags)
        except Exception as exc:
            logger.warning(
                "GetFileSecurity (hash) failed",
                extra={"path": str(path), "error": str(exc)},
            )
            raise PermissionError(f"cannot read SD for hash: {path}") from exc

        # pywin32 SD は GetSecurityDescriptorAsString が無いため、SDDL に変換
        sddl = _win32security.ConvertSecurityDescriptorToStringSecurityDescriptor(
            sd, 1, flags  # SDDL_REVISION_1
        )
        return hashlib.sha256(sddl.encode("utf-8")).hexdigest()

    def enumerate_aces(self, path: Path) -> Iterable[AclEntry]:
        """対象パスの DACL から ACE を列挙する (Hybrid push 用)。

        Args:
            path: 対象パス。

        Yields:
            ``AclEntry`` (``file_id`` は 0、呼出側で差し替える)。
        """
        self._require_pywin32()
        if not path.exists():
            raise FileNotFoundError(str(path))

        try:
            sd = _win32security.GetFileSecurity(
                str(path), _win32security.DACL_SECURITY_INFORMATION
            )
        except Exception as exc:
            logger.warning(
                "GetFileSecurity (enumerate) failed",
                extra={"path": str(path), "error": str(exc)},
            )
            raise PermissionError(f"cannot enumerate SD: {path}") from exc

        dacl = sd.GetSecurityDescriptorDacl()
        if dacl is None:
            return  # ACE 無し

        now = _utcnow()
        for i in range(dacl.GetAceCount()):
            ace_type, _flags, _mask, ace_sid = _unpack_ace(dacl.GetAce(i))
            try:
                sid_str = _win32security.ConvertSidToStringSid(ace_sid)
            except Exception as exc:
                logger.debug(
                    "ConvertSidToStringSid failed; skipping ACE",
                    extra={"index": i, "error": str(exc)},
                )
                continue
            if ace_type == _win32security.ACCESS_DENIED_ACE_TYPE:
                perm = "deny"
            elif ace_type == _win32security.ACCESS_ALLOWED_ACE_TYPE:
                perm = "allow"
            else:
                # 監査 ACE 等は無視
                continue
            yield AclEntry(
                file_id=0,
                sid=sid_str,
                perm=perm,
                source="ntfs",
                synced_at=now,
            )


def _unpack_ace(ace_tuple: tuple) -> tuple[int, int, int, Any]:
    """pywin32 ``dacl.GetAce(i)`` 戻り値を分解する (spike_01 と同じ)。"""
    (ace_type, ace_flags), mask, sid = ace_tuple
    return ace_type, ace_flags, mask, sid
