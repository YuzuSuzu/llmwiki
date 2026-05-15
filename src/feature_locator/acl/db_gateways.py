"""ACL gateway 具象 (T15 Phase 9b)。

``application`` 層から見たときの ``AclRepository`` 役。``auth.db_gateways``
と同じ設計で、``db.raw.acl_repo`` を委譲する。``domain`` レイヤから見ても
``application`` レイヤから見ても、本モジュールは ``feature_locator.acl``
パッケージ (非レイヤ glue) として ``db.raw`` 直接 import を回避する。

参照:
- ``.importlinter`` `no_raw_db_from_application` 契約
- ``auth/db_gateways.py`` (同じパターン)
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy.engine import Engine

from feature_locator.db.raw import acl_repo
from feature_locator.db.raw.acl_repo import (
    AclCacheEntry,
    AclCacheRecord,
    AclInvalidationRecord,
    AclSyncStateRecord,
    FeatureAclInsert,
    FileAclInsert,
)
from feature_locator.domain.models.acl import AclInvalidationItem, AclSyncRecord

# Re-export raw DTOs so application layer can use them without violating
# the import-linter ``no_raw_db_from_application`` contract.
__all__ = [
    "AclCacheEntry",
    "AclCacheRecord",
    "AclInvalidationRecord",
    "AclSyncStateRecord",
    "FeatureAclInsert",
    "FileAclInsert",
    "SqlAlchemyAclGateway",
]

logger = logging.getLogger(__name__)


def _parse_iso(value: str | None) -> datetime | None:
    """ISO8601 文字列 → ``datetime`` (None セーフ)。"""
    if not value:
        return None
    # SQLite CURRENT_TIMESTAMP は ``YYYY-MM-DD HH:MM:SS`` 形式
    try:
        return datetime.fromisoformat(value.replace(" ", "T"))
    except ValueError:
        logger.warning("invalid timestamp in db", extra={"value": value})
        return None


def _record_to_sync(rec: AclSyncStateRecord) -> AclSyncRecord:
    """raw → domain (AclSyncRecord) 変換。"""
    parsed = _parse_iso(rec.last_synced_at) or datetime.fromtimestamp(0)
    return AclSyncRecord(
        path=rec.path,
        ntfs_sd_hash=rec.ntfs_sd_hash,
        last_synced_at=parsed,
        drift_detected=rec.drift_detected,
    )


def _record_to_invalidation(rec: AclInvalidationRecord) -> AclInvalidationItem:
    """raw → domain (AclInvalidationItem) 変換。"""
    enq = _parse_iso(rec.enqueued_at) or datetime.fromtimestamp(0)
    return AclInvalidationItem(
        queue_id=rec.queue_id,
        sid=rec.sid,
        file_id=rec.file_id,
        reason=rec.reason,
        enqueued_at=enq,
        processed_at=_parse_iso(rec.processed_at),
    )


class SqlAlchemyAclGateway:
    """``acl_repo`` をラップし application 層に提供する。

    本 gateway は ``db.raw`` を application から隠蔽するためだけの薄い層。
    トランザクション境界は ``acl_repo`` の各関数が自前で持つ。
    """

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- file_acls -------------------------------------------------------
    def bulk_insert_file_acls(self, entries: Sequence[FileAclInsert]) -> int:
        """``file_acls`` の bulk insert。"""
        return acl_repo.bulk_insert_file_acls(self._engine, entries)

    def delete_file_acls_for_file(self, file_id: int) -> int:
        """指定 file_id の ACE を全削除。"""
        return acl_repo.delete_file_acls_for_file(self._engine, file_id)

    def get_file_acls_for_sid(self, sid: str) -> list[int]:
        """SID が allow される file_id 列。"""
        return acl_repo.get_file_acls_for_sid(self._engine, sid)

    def get_feature_acls_for_sid(self, sid: str) -> list[int]:
        """SID が allow される feature_id 列。"""
        return acl_repo.get_feature_acls_for_sid(self._engine, sid)

    def upsert_feature_acl(
        self,
        *,
        feature_id: int,
        sid: str,
        perm: str = "allow",
        derived_from: str = "file_acl_intersection",
    ) -> int:
        """``feature_acls`` を 1 件 UPSERT する (BLK-1, FR-17)。"""
        return acl_repo.upsert_feature_acl(
            self._engine,
            feature_id=feature_id,
            sid=sid,
            perm=perm,
            derived_from=derived_from,
        )

    def bulk_upsert_feature_acls(
        self, entries: Sequence[FeatureAclInsert]
    ) -> int:
        """``feature_acls`` 複数行 UPSERT (BLK-1, FR-17)。"""
        return acl_repo.bulk_upsert_feature_acls(self._engine, entries)

    def populate_feature_acls_from_intersection(self) -> int:
        """``file_acls`` と ``feature_mentions`` の積集合から派生 populate (BLK-1)。"""
        return acl_repo.populate_feature_acls_from_intersection(self._engine)

    def count_feature_acls(self) -> int:
        """``feature_acls`` 総件数 (idempotency 判定用)。"""
        return acl_repo.count_feature_acls(self._engine)

    def get_feature_ids_for_file_ids(
        self, file_ids: Iterable[int]
    ) -> list[int]:
        """指定 ``file_ids`` に紐づく ``feature_id`` 集合 (R1-C-1)。"""
        return acl_repo.get_feature_ids_for_file_ids(self._engine, file_ids)

    def get_folder_acls_for_sid(self, sid: str) -> list[int]:
        """SID が allow される folder_id 列。"""
        return acl_repo.get_folder_acls_for_sid(self._engine, sid)

    # ---- acl_sync_state --------------------------------------------------
    def upsert_acl_sync_state(
        self, *, path: str, ntfs_sd_hash: str, drift_detected: bool = False
    ) -> None:
        """sync state を UPSERT。"""
        acl_repo.upsert_acl_sync_state(
            self._engine,
            path=path,
            ntfs_sd_hash=ntfs_sd_hash,
            drift_detected=drift_detected,
        )

    def get_acl_sync_state(self, path: str) -> AclSyncRecord | None:
        """1 件取得 (domain 変換済)。"""
        rec = acl_repo.get_acl_sync_state(self._engine, path)
        return _record_to_sync(rec) if rec is not None else None

    def get_drifted_paths(self) -> list[str]:
        """drift_detected=1 のパス一覧。"""
        return acl_repo.get_drifted_paths(self._engine)

    def list_all_sync_paths(self) -> list[AclSyncRecord]:
        """sync state 全件 (drift 検知バッチ用)。"""
        return [_record_to_sync(r) for r in acl_repo.list_all_sync_paths(self._engine)]

    # ---- acl_cache (L2) --------------------------------------------------
    def lookup_acl_cache(
        self, sid: str, file_ids: Iterable[int]
    ) -> dict[int, AclCacheRecord]:
        """L2 acl_cache を bulk 検索。"""
        return acl_repo.lookup_acl_cache(self._engine, sid, file_ids)

    def lookup_acl_cache_all_for_sid(self, sid: str) -> list[AclCacheRecord]:
        """SID 全件 (L1 構築用)。"""
        return acl_repo.lookup_acl_cache_all_for_sid(self._engine, sid)

    def put_acl_cache_many(self, entries: Sequence[AclCacheEntry]) -> int:
        """L2 UPSERT。"""
        return acl_repo.put_acl_cache_many(self._engine, entries)

    def invalidate_acl_cache_sid(self, sid: str) -> int:
        """SID 全消し (NFR-S-22)。"""
        return acl_repo.invalidate_acl_cache_sid(self._engine, sid)

    def invalidate_acl_cache_files(self, file_ids: Iterable[int]) -> int:
        """file_id 列を bulk 消し。"""
        return acl_repo.invalidate_acl_cache_files(self._engine, file_ids)

    def purge_expired_acl_cache(self, ttl_seconds: int) -> int:
        """TTL 超過分を削除。"""
        return acl_repo.purge_expired_acl_cache(self._engine, ttl_seconds)

    # ---- acl_invalidation_queue -----------------------------------------
    def enqueue_invalidation(
        self, *, sid: str | None, file_id: int | None, reason: str
    ) -> int:
        """無効化キューに投入。"""
        return acl_repo.enqueue_invalidation(
            self._engine, sid=sid, file_id=file_id, reason=reason
        )

    def dequeue_invalidations(
        self, *, limit: int = 100
    ) -> list[AclInvalidationItem]:
        """未処理キューを取得 (domain 変換済)。"""
        rows = acl_repo.dequeue_invalidations(self._engine, limit=limit)
        return [_record_to_invalidation(r) for r in rows]

    def mark_invalidations_processed(self, queue_ids: Iterable[int]) -> int:
        """指定 queue_id を処理済にマーク。"""
        return acl_repo.mark_invalidations_processed(self._engine, queue_ids)

    def count_pending_invalidations(self) -> int:
        """未処理件数 (監視用)。"""
        return acl_repo.count_pending_invalidations(self._engine)
