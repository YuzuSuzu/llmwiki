"""3 層 ACL キャッシュ統合 (T15 Phase 9b、ADR-005)。

クエリ動線:
    1. L1 (in-process BitMap) → ヒットすれば即返却
    2. L2 (SQLite ``acl_cache``) → bulk lookup で BitMap を構築 → L1 に put
    3. L3 (NTFS pull verify) → 非同期: ``acl_invalidation_queue`` に SID
       無効化を投入し、Hybrid 同期スレッド (``AclSyncService.process_invalidation_queue``)
       が次サイクルで rebuild を担う。

Fail Closed (NFR-S-12):
    どの段でも例外が出たら ``AclResolutionError`` を上げ、呼出側 (Query API)
    で空集合相当を返す。"deny by default"。

参照:
- doc/output/04_architecture.md v0.4 §11 / ADR-005
- doc/output/01_requirements.md v1.0 NFR-S-12 / NFR-P-04
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from pyroaring import BitMap  # type: ignore[import-not-found]

from feature_locator.acl.db_gateways import SqlAlchemyAclGateway
from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache
from feature_locator.infrastructure.cache.l2_acl_cache import L2AclCache

logger = logging.getLogger(__name__)


class AclResolutionError(RuntimeError):
    """3 層解決失敗 (Fail Closed のシグナル)。"""


class AclCacheOrchestrator:
    """L1 → L2 → L3 (queue) を統合する orchestrator。"""

    def __init__(
        self,
        *,
        l1: L1BitmapCache,
        l2: L2AclCache,
        gateway: SqlAlchemyAclGateway,
    ) -> None:
        """初期化。

        Args:
            l1: ``L1BitmapCache``。
            l2: ``L2AclCache``。
            gateway: ``SqlAlchemyAclGateway`` (L3 トリガと ACL 一次解決)。
        """
        self._l1 = l1
        self._l2 = l2
        self._gateway = gateway

    async def resolve_visible_file_ids(self, sid: str) -> BitMap:
        """指定 SID が READ 可能な file_id BitMap を返す。

        Args:
            sid: 対象 SID。

        Returns:
            ``pyroaring.BitMap``。

        Raises:
            AclResolutionError: 3 層すべて解決不能 (Fail Closed)。
        """
        return await self._l1.get_or_build(sid, self._build_from_l2_or_db)

    async def _build_from_l2_or_db(self, sid: str) -> BitMap:
        """L2 → DB (file_acls) の順で BitMap を構築する。"""
        # まず L2 を見る
        try:
            visible = self._l2.lookup_visible_file_ids(sid)
        except Exception as exc:
            logger.warning(
                "L2 lookup failed; falling back to DB",
                extra={"sid": sid, "error": str(exc)},
            )
            visible = None

        if visible is not None:
            return BitMap(visible)

        # L2 が cold start: DB の file_acls (Hybrid push 済) から再構築
        try:
            ids = self._gateway.get_file_acls_for_sid(sid)
        except Exception as exc:
            logger.error(
                "DB resolution failed; enqueue L3 invalidation",
                extra={"sid": sid, "error": str(exc)},
            )
            try:
                self._gateway.enqueue_invalidation(
                    sid=sid, file_id=None, reason="db_resolution_failed"
                )
            except Exception:
                logger.exception("enqueue_invalidation failed")
            raise AclResolutionError(f"cannot resolve ACL for sid={sid}") from exc

        # L2 ウォームアップ用 entries 投入は呼出側 (AclQueryService) で行う
        # ことも可能だが、cold start の連続を防ぐためここでもエンキューする
        if not ids:
            # 可視ファイル無し: 空 BitMap を返す (deny by default ではない、
            # "ACL が登録されていない" と "ACL が空" は同義として扱う)
            return BitMap()

        return BitMap(ids)

    def invalidate_sid(self, sid: str) -> None:
        """L1/L2 から該当 SID を即時 invalidate する (NFR-S-22)。"""
        self._l1.invalidate(sid)
        try:
            self._l2.invalidate_sid(sid)
        except Exception as exc:
            logger.warning(
                "L2 invalidate_sid failed",
                extra={"sid": sid, "error": str(exc)},
            )

    def invalidate_files(self, file_ids: Iterable[int]) -> None:
        """L2 から file_id 列を invalidate し、L1 は全消し (粗粒度)。"""
        ids = list(file_ids)
        if not ids:
            return
        try:
            self._l2.invalidate_files(ids)
        except Exception as exc:
            logger.warning(
                "L2 invalidate_files failed",
                extra={"file_ids": len(ids), "error": str(exc)},
            )
        # L1 は file 粒度を持たないため、全 SID 影響と見なし invalidate_all。
        self._l1.invalidate_all()

    def get_l1_stats(self) -> dict[str, int]:
        """L1 BitMap の統計を取得する (T24-BM-b / TR-DB-9)。

        Returns:
            ``{"sid_count": N, "total_file_ids": M, "hit_count": H, "miss_count": K}``

        Notes:
            観測系 (``observability/metrics.py``) からのみ呼ぶ前提。
            戻り値は snapshot で、書込側との race は許容する。
        """
        return {
            "sid_count": self._l1.size(),
            "total_file_ids": self._l1.total_file_ids(),
            "hit_count": self._l1.hit_count,
            "miss_count": self._l1.miss_count,
        }
