"""AclProvider Port (T15 Phase 9b、ADR-014 Hexagonal)。

NTFS DACL 取得 / SID 解決を抽象化する。具象は
``infrastructure.acl.ntfs_acl_provider.NtfsAclProvider`` (pywin32) で、
テストでは ``infrastructure.acl.fake_acl_provider.FakeAclProvider`` を注入する。

設計方針:
    Port は ``domain`` 層に置き ``infrastructure`` を import しない (DIP)。
    NFR-S-22 SID 再利用検知 (パージ SLA ≤ 30s) のための補助 Port
    ``SidReuseDetector`` を併設する。

出典:
- doc/output/01_requirements.md v1.0 FR-15 / FR-16 / NFR-S-22
- doc/output/04_architecture.md v0.4 ADR-014 Hexagonal
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from feature_locator.domain.models.acl import AclEntry, EffectiveRights


class AclProvider(Protocol):
    """NTFS ACL 取得抽象境界 (ADR-014)。

    実装は Windows + pywin32 を前提とした
    ``infrastructure.acl.ntfs_acl_provider.NtfsAclProvider``。
    """

    def get_effective_rights(self, path: Path, sid: str) -> EffectiveRights:
        """指定パスに対する SID の effective rights を取得する。

        Args:
            path: 対象ファイル/フォルダの絶対パス。
            sid: Windows SID 文字列。

        Returns:
            ``EffectiveRights`` (can_read 含む)。

        Raises:
            FileNotFoundError: パスが存在しない。
            PermissionError: SD 取得時に拒否された (NFR-S-12 Fail Closed)。
            RuntimeError: pywin32 等の前提が満たされない環境。
        """
        ...

    def get_security_descriptor_hash(self, path: Path) -> str:
        """NTFS Security Descriptor 全体の hash (drift 検出用) を返す。

        Args:
            path: 対象パス。

        Returns:
            SHA256 hex 文字列。
        """
        ...

    def enumerate_aces(self, path: Path) -> Iterable[AclEntry]:
        """対象パスの DACL から ACE を列挙する。

        Args:
            path: 対象パス。

        Returns:
            ``AclEntry`` のイテラブル。``file_id`` は呼出側で埋める想定で
            ここでは 0 を入れる (Hybrid push 側で正しい file_id に差し替え)。
        """
        ...


class SidReuseDetector(Protocol):
    """SID 再利用検知 Port (NFR-S-22)。

    tombstone テーブルまたは LookupAccountSid の存在性で再利用を判定する。
    """

    def is_reused(self, sid: str) -> bool:
        """指定 SID が再利用 (= 別アカウントへ割り当て直し) されたか。

        Args:
            sid: チェック対象 SID。

        Returns:
            再利用と判定した場合 ``True``。
        """
        ...
