"""FakeAclProvider / FakeSidReuseDetector (T15 Phase 9b、テスト用)。

決定論的な辞書ベースの ACL を返す。``NtfsAclProvider`` の代わりに DI で
差し替えることで、Windows / pywin32 を使わずに 3 層キャッシュ層を
網羅的にテストできる。
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from feature_locator.domain.models.acl import AclEntry, EffectiveRights
from feature_locator.infrastructure.time.utc_clock import aware_utc_now

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    """**tz-aware UTC** を返す (T24-J、本番 ``NtfsAclProvider`` と整合)。"""
    return aware_utc_now()


@dataclass
class FakeAclProvider:
    """辞書ベースの ``AclProvider`` フェイク。

    Attributes:
        allow_map: ``(path_str, sid)`` で allow 設定された組合せ。
        deny_map: ``(path_str, sid)`` で deny 設定された組合せ。
        sd_hash_map: パスごとに固定 hash を返したい場合のオーバーライド。
        existing_paths: ``Path.exists`` をモックする集合 (空のときは実 FS を見ない)。
    """

    allow_map: dict[tuple[str, str], bool] = field(default_factory=dict)
    deny_map: dict[tuple[str, str], bool] = field(default_factory=dict)
    sd_hash_map: dict[str, str] = field(default_factory=dict)
    existing_paths: set[str] = field(default_factory=set)

    @staticmethod
    def _norm(path: Path | str) -> str:
        """OS 非依存に path 文字列を正規化する (区切り文字を ``/`` に統一)。"""
        return str(path).replace("\\", "/")

    def grant(self, path: Path | str, sid: str) -> None:
        """``(path, sid)`` に allow ACE を登録する。"""
        norm = self._norm(path)
        self.allow_map[(norm, sid)] = True
        self.existing_paths.add(norm)

    def revoke(self, path: Path | str, sid: str) -> None:
        """``(path, sid)`` の allow を取り消す。"""
        self.allow_map.pop((self._norm(path), sid), None)

    def deny(self, path: Path | str, sid: str) -> None:
        """``(path, sid)`` に deny ACE を登録する。"""
        norm = self._norm(path)
        self.deny_map[(norm, sid)] = True
        self.existing_paths.add(norm)

    def set_sd_hash(self, path: Path | str, sd_hash: str) -> None:
        """drift 検出テスト用に SD hash を上書きする。"""
        norm = self._norm(path)
        self.sd_hash_map[norm] = sd_hash
        self.existing_paths.add(norm)

    def _exists(self, path: Path) -> bool:
        """テスト用 path 存在チェック (existing_paths を優先)。"""
        if self.existing_paths:
            return self._norm(path) in self.existing_paths
        return path.exists()

    def get_effective_rights(self, path: Path, sid: str) -> EffectiveRights:
        """allow 登録があり deny されていなければ ``can_read=True``。"""
        if not self._exists(path):
            raise FileNotFoundError(str(path))
        key = (self._norm(path), sid)
        denied = self.deny_map.get(key, False)
        allowed = self.allow_map.get(key, False)
        return EffectiveRights(
            sid=sid,
            can_read=allowed and not denied,
            evaluated_at=_utcnow(),
        )

    def get_security_descriptor_hash(self, path: Path) -> str:
        """登録された hash か、(path, allow_map, deny_map) 由来の決定論 hash。"""
        if not self._exists(path):
            raise FileNotFoundError(str(path))
        norm = self._norm(path)
        if norm in self.sd_hash_map:
            return self.sd_hash_map[norm]
        # 決定論: ACL 状態を含めて hash 化
        relevant = [
            f"allow:{p}:{s}"
            for (p, s) in sorted(self.allow_map)
            if p == norm
        ] + [
            f"deny:{p}:{s}"
            for (p, s) in sorted(self.deny_map)
            if p == norm
        ]
        payload = norm + "|" + "|".join(relevant)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def enumerate_aces(self, path: Path) -> Iterable[AclEntry]:
        """allow_map / deny_map から ACE 列を返す。"""
        if not self._exists(path):
            raise FileNotFoundError(str(path))
        norm = self._norm(path)
        now = _utcnow()
        for (p, sid), _ok in self.allow_map.items():
            if p == norm:
                yield AclEntry(
                    file_id=0, sid=sid, perm="allow", source="ntfs", synced_at=now
                )
        for (p, sid), _ok in self.deny_map.items():
            if p == norm:
                yield AclEntry(
                    file_id=0, sid=sid, perm="deny", source="ntfs", synced_at=now
                )


@dataclass
class FakeSidReuseDetector:
    """テスト用 ``SidReuseDetector`` 実装。

    Attributes:
        reused_sids: 再利用と判定する SID 集合。
    """

    reused_sids: set[str] = field(default_factory=set)

    def mark_reused(self, sid: str) -> None:
        """`sid` を再利用フラグ ON にする。"""
        self.reused_sids.add(sid)

    def is_reused(self, sid: str) -> bool:
        """登録された SID なら True。"""
        return sid in self.reused_sids
