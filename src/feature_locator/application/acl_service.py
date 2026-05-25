"""ACL アプリケーションサービス (T15 Phase 9b)。

提供サービス:
    - ``AclSyncService`` (FR-15 NTFS Hybrid 同期 + invalidation queue drain)
    - ``AclQueryService`` (3 層キャッシュ越しの可視性問い合わせ)
    - ``AclServices`` DI ファクトリ (``AuthServices`` 同型)

import-linter 整合:
    本ファイルは ``application`` 層に属するため、``db.raw`` を直接 import
    しない。``feature_locator.acl.db_gateways.SqlAlchemyAclGateway``
    + ``feature_locator.infrastructure.{acl,cache}`` 経由でアクセスする。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from pyroaring import BitMap  # type: ignore[import-not-found]
from sqlalchemy.engine import Engine

from feature_locator.acl.db_gateways import (
    FileAclInsert,
    SqlAlchemyAclGateway,
)
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.acl import AclInvalidationItem
from feature_locator.domain.ports.acl_provider import AclProvider, SidReuseDetector
from feature_locator.domain.ports.clock import Clock
from feature_locator.infrastructure.acl.ntfs_acl_provider import NtfsAclProvider
from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
    AclCacheOrchestrator,
    AclResolutionError,
)
from feature_locator.infrastructure.cache.l1_bitmap_cache import (
    L1_MAX_SIDS,
    L1_TTL_SECONDS,
    L1BitmapCache,
)
from feature_locator.infrastructure.cache.l2_acl_cache import (
    L2_TTL_SECONDS,
    L2AclCache,
)
from feature_locator.infrastructure.time.utc_clock import UtcClock as _UtcClock

logger = logging.getLogger(__name__)

#: 1 サイクルで処理する invalidation queue の最大件数 (FR-15)。
QUEUE_BATCH: int = 100

#: NFR-S-22 SID 再利用パージ SLA (秒)。本値はメトリクス参照用 (本実装は同期)。
SID_REUSE_PURGE_SLA_SEC: int = 30


# T24-J: ``_UtcClock`` は ``infrastructure.time.UtcClock`` に集約された。
# 旧名 (``application.acl_service._UtcClock``) は上の import 文で再 export し、
# 既存 caller (``build_acl_services`` の default 等) と互換。
# 旧実装は naive UTC を返していたが、L1/L2 cache の TTL 判定で aware/naive
# 比較 TypeError を起こすリスクを孕んでいたため (Issue P1 #1)、aware UTC へ
# 統一した (L1/L2 側にも defensive な ``ensure_aware_utc`` 正規化を追加)。


# ============================================================================
# Sync (Hybrid push + pull verify)
# ============================================================================


@dataclass(frozen=True)
class FileForSync:
    """Hybrid push 同期 1 件分の入力。

    Attributes:
        file_id: ``files.file_id``。
        path: NTFS 上の絶対パス。
    """

    file_id: int
    path: Path


@dataclass(frozen=True)
class SyncReport:
    """``sync_on_scan`` の集計レポート。"""

    files_synced: int
    ace_inserted: int
    drift_paths: list[str]
    errors: list[dict[str, str]]


class AclSyncService:
    """NTFS Hybrid 同期 (FR-15) の調整役。

    責務:
        - ``sync_on_scan``: スキャン直後に file 単位で ``file_acls`` を上書き
          + ``acl_sync_state`` に SD hash を記録。
        - ``pull_verify``: 指定 SID/path について NTFS から強制再評価。
        - ``process_invalidation_queue``: queue を drain して L1/L2 を消す。
        - ``detect_drift``: 既存 sync_state と NTFS 現値を突合。
    """

    def __init__(
        self,
        *,
        gateway: SqlAlchemyAclGateway,
        provider: AclProvider,
        orchestrator: AclCacheOrchestrator,
        clock: Clock,
        sid_reuse_detector: SidReuseDetector | None = None,
    ) -> None:
        """初期化。"""
        self._gw = gateway
        self._provider = provider
        self._orch = orchestrator
        self._clock = clock
        self._sid_reuse = sid_reuse_detector

    def sync_on_scan(self, files: Sequence[FileForSync]) -> SyncReport:
        """スキャン直後の Hybrid push。

        Args:
            files: 同期対象 ``FileForSync`` 列。

        Returns:
            ``SyncReport``。
        """
        errors: list[dict[str, str]] = []
        drift_paths: list[str] = []
        total_aces = 0

        for f in files:
            try:
                aces = list(self._provider.enumerate_aces(f.path))
            except FileNotFoundError:
                errors.append({"path": str(f.path), "error": "not_found"})
                continue
            except PermissionError as exc:
                errors.append({"path": str(f.path), "error": str(exc)})
                continue
            except Exception as exc:
                logger.exception(
                    "enumerate_aces failed", extra={"path": str(f.path)}
                )
                errors.append({"path": str(f.path), "error": str(exc)})
                continue

            entries = [
                FileAclInsert(
                    file_id=int(f.file_id),
                    sid=ace.sid,
                    perm=ace.perm,
                    source="ntfs",
                )
                for ace in aces
            ]
            # 全件置換 (上書き) + L2 invalidate
            self._gw.delete_file_acls_for_file(int(f.file_id))
            inserted = self._gw.bulk_insert_file_acls(entries)
            total_aces += inserted

            # SD hash を取得し sync_state を UPSERT (drift 検知用ベースライン)
            try:
                sd_hash = self._provider.get_security_descriptor_hash(f.path)
            except Exception as exc:
                logger.warning(
                    "get_security_descriptor_hash failed",
                    extra={"path": str(f.path), "error": str(exc)},
                )
                continue

            previous = self._gw.get_acl_sync_state(str(f.path))
            if previous is not None and previous.ntfs_sd_hash != sd_hash:
                drift_paths.append(str(f.path))

            self._gw.upsert_acl_sync_state(
                path=str(f.path),
                ntfs_sd_hash=sd_hash,
                drift_detected=False,  # push 直後は最新と見なす
            )

            # 影響する SID の L1/L2 を invalidate (キャッシュ整合)
            for sid in {ace.sid for ace in aces}:
                self._orch.invalidate_sid(sid)

        return SyncReport(
            files_synced=len(files) - len(errors),
            ace_inserted=total_aces,
            drift_paths=drift_paths,
            errors=errors,
        )

    def pull_verify(self, files: Sequence[FileForSync]) -> SyncReport:
        """NTFS 値を真実とみなして強制再評価する (drift_job タグで保存)。

        sync_on_scan との差分は ``source='drift_job'`` で記録すること。
        """
        errors: list[dict[str, str]] = []
        drift_paths: list[str] = []
        total_aces = 0

        for f in files:
            try:
                aces = list(self._provider.enumerate_aces(f.path))
            except (FileNotFoundError, PermissionError) as exc:
                errors.append({"path": str(f.path), "error": str(exc)})
                continue

            entries = [
                FileAclInsert(
                    file_id=int(f.file_id),
                    sid=ace.sid,
                    perm=ace.perm,
                    source="drift_job",
                )
                for ace in aces
            ]
            self._gw.delete_file_acls_for_file(int(f.file_id))
            inserted = self._gw.bulk_insert_file_acls(entries)
            total_aces += inserted

            try:
                sd_hash = self._provider.get_security_descriptor_hash(f.path)
            except Exception as exc:
                errors.append({"path": str(f.path), "error": str(exc)})
                continue

            previous = self._gw.get_acl_sync_state(str(f.path))
            drift = bool(previous is not None and previous.ntfs_sd_hash != sd_hash)
            if drift:
                drift_paths.append(str(f.path))
            self._gw.upsert_acl_sync_state(
                path=str(f.path),
                ntfs_sd_hash=sd_hash,
                drift_detected=drift,
            )

            for sid in {ace.sid for ace in aces}:
                self._orch.invalidate_sid(sid)

        return SyncReport(
            files_synced=len(files) - len(errors),
            ace_inserted=total_aces,
            drift_paths=drift_paths,
            errors=errors,
        )

    def enqueue_invalidation_for_sid(self, sid: str, *, reason: str) -> None:
        """指定 SID に対する invalidation を queue に enqueue する。

        Major-T15-1 の private 貫通解消用 thin wrapper。
        SID 再利用検知ジョブなど外部の hardening service から呼ばれる前提で、
        gateway 直接アクセス (``_gw``) を避けるための公開メソッド。

        Args:
            sid: 対象 SID。
            reason: enqueue 理由 (``sid_reuse`` など)。
        """
        if not sid:
            raise ValueError("sid must not be empty")
        self._gw.enqueue_invalidation(sid=sid, file_id=None, reason=reason)

    def process_invalidation_queue(self, *, limit: int = QUEUE_BATCH) -> int:
        """``acl_invalidation_queue`` を drain して L1/L2 を invalidate する。

        Returns:
            処理した件数。
        """
        items = self._gw.dequeue_invalidations(limit=limit)
        if not items:
            return 0

        processed_ids: list[int] = []
        for item in items:
            self._apply_invalidation(item)
            processed_ids.append(item.queue_id)
        if processed_ids:
            self._gw.mark_invalidations_processed(processed_ids)
        logger.info(
            "invalidation queue drained",
            extra={"processed": len(processed_ids), "limit": limit},
        )
        return len(processed_ids)

    def _apply_invalidation(self, item: AclInvalidationItem) -> None:
        """1 件分の無効化を L1/L2 + DB に適用する。"""
        if item.sid is not None:
            # SID 再利用検知: 該当 SID の file_acls / cache / L1 を全消し
            if self._sid_reuse is not None and self._sid_reuse.is_reused(item.sid):
                logger.warning(
                    "SID reuse detected; purging",
                    extra={"sid": item.sid, "reason": item.reason},
                )
            self._orch.invalidate_sid(item.sid)
        if item.file_id is not None:
            self._orch.invalidate_files([item.file_id])

    def detect_drift(self, files: Iterable[FileForSync]) -> list[str]:
        """sync_state の SD hash と NTFS 現値を突合し drift パスを返す。

        Args:
            files: 検査対象。

        Returns:
            drift 検出パス列 (``drift_detected`` フラグも DB に反映)。
        """
        drift: list[str] = []
        for f in files:
            existing = self._gw.get_acl_sync_state(str(f.path))
            if existing is None:
                continue
            try:
                current = self._provider.get_security_descriptor_hash(f.path)
            except (FileNotFoundError, PermissionError):
                continue
            if current != existing.ntfs_sd_hash:
                drift.append(str(f.path))
                self._gw.upsert_acl_sync_state(
                    path=str(f.path),
                    ntfs_sd_hash=existing.ntfs_sd_hash,  # 旧 hash 維持
                    drift_detected=True,
                )
        logger.info("drift detection done", extra={"drift_count": len(drift)})

        # T24-BE (TR-INC-5): drift 検知を application service 層で incident emit (CLI から移動)。
        if drift:
            try:
                from feature_locator.observability import Category, Severity, emit_incident
                emit_incident(
                    severity=Severity.MEDIUM if len(drift) < 10 else Severity.HIGH,
                    category=Category.ACL_DRIFT,
                    title=f"NTFS ACL drift {len(drift)} 件検知",
                    detail={
                        "drifted_count": len(drift),
                        "sample_paths": drift[:5],
                    },
                    source="application.acl_service.AclSyncService.detect_drift",
                    runbook="doc/runbooks/acl_sync.md#44-drift-ntfs-との乖離-検知",
                )
            except Exception:
                logger.exception(
                    "incident_emit_failed",
                    extra={"event": "incident.emit_failed", "trigger": "acl_service.detect_drift"},
                )

        return drift


# ============================================================================
# Query
# ============================================================================


class AclQueryService:
    """ACL クエリのアプリケーション窓口 (Query API から呼ばれる、T12 連携)。"""

    def __init__(
        self,
        *,
        orchestrator: AclCacheOrchestrator,
        gateway: SqlAlchemyAclGateway,
        drift_filter: Callable[[], set[int]] | None = None,
    ) -> None:
        """初期化。

        Args:
            drift_filter: T24-BW-5。``acl_sync_state.drift_detected=1`` の
                file_id 集合を返す callable (optional)。指定があれば
                ``get_visible_file_ids`` の結果から除外する。
                None の場合は filter を適用しない (既存挙動)。
        """
        self._orch = orchestrator
        self._gw = gateway
        self._drift_filter = drift_filter

    async def get_visible_file_ids(self, sid: str) -> set[int]:
        """指定 SID の可視 file_id 集合を返す (3 層キャッシュ越し)。

        T24-BW-5: ``drift_filter`` が DI されていれば、ACL 同期未完了
        (drift_detected=1) のファイルを除外する。ACL 変更後に scan が
        まだ走っていない期間のリーク防止。

        Raises:
            AclResolutionError: Fail Closed (NFR-S-12)。
        """
        if not sid:
            raise ValueError("sid must not be empty")
        bm: BitMap = await self._orch.resolve_visible_file_ids(sid)
        visible = set(bm)
        if self._drift_filter is not None:
            try:
                drifted = self._drift_filter()
                if drifted:
                    before = len(visible)
                    visible -= drifted
                    if before != len(visible):
                        logger.info(
                            "acl drift filter applied",
                            extra={
                                "sid": sid,
                                "removed": before - len(visible),
                            },
                        )
            except Exception as exc:
                # drift filter 失敗時は fail-safe で素の集合を返す
                # (本来の ACL 結果を維持、追加フィルタは諦める)
                logger.warning(
                    "drift filter failed; returning unfiltered visible set",
                    extra={"sid": sid, "error": str(exc)[:120]},
                )
        return visible

    async def check_file_access(self, sid: str, file_id: int) -> bool:
        """1 ファイルだけの可視性。"""
        if not sid:
            return False
        try:
            bm = await self._orch.resolve_visible_file_ids(sid)
        except AclResolutionError:
            return False
        return int(file_id) in bm

    async def get_visible_feature_ids(self, sid: str) -> set[int]:
        """SID の可視 feature_id 集合を返す (R1-C-1 LLM Pre 検証用)。

        実装方針 (優先順位):
            1. ``feature_acls`` テーブル (積集合派生、FR-17) を最初に確認する。
               明示的に登録されている場合はその集合のみを返す
               (LLM Pre 検証で「不可視 feature が context に紛れる」攻撃を
               検出可能にする独立データソース)。
            2. ``feature_acls`` が空の場合は ``visible_file_ids`` → feature_mentions
               JOIN で派生集合を作る (フォールバック)。
            3. すべて失敗したら空集合 (Fail Closed)。

        Notes:
            ``structured_results`` 由来で feature_id を集めるとトートロジーに
            なり Pre 検証が常に通過する (R1-C-1)。本メソッドは ACL 側の
            独立データソースから集合を作ることを保証する。
        """
        if not sid:
            raise ValueError("sid must not be empty")
        # 1) feature_acls を直接見る (積集合派生済の独立ソース)
        try:
            direct = self._gw.get_feature_acls_for_sid(sid)
            if direct:
                return {int(fid) for fid in direct}
        except Exception as exc:
            logger.warning(
                "feature_acls lookup failed in get_visible_feature_ids",
                extra={"sid": sid, "error": str(exc)[:120]},
            )
        # 2) フォールバック: visible_file_ids → feature_mentions JOIN
        try:
            bm: BitMap = await self._orch.resolve_visible_file_ids(sid)
        except Exception as exc:
            logger.warning(
                "resolve_visible_file_ids failed in get_visible_feature_ids",
                extra={"sid": sid, "error": str(exc)[:120]},
            )
            return set()
        file_ids = list(bm)
        if not file_ids:
            return set()
        try:
            return {
                int(fid)
                for fid in self._gw.get_feature_ids_for_file_ids(file_ids)
            }
        except Exception as exc:
            logger.warning(
                "get_visible_feature_ids derivation failed",
                extra={"sid": sid, "error": str(exc)[:120]},
            )
            return set()  # Fail Closed

    def check_feature_access(self, sid: str, feature_id: int) -> bool:
        """機能 ACL は積集合派生 (FR-17)、直接 ``feature_acls`` を引く同期版。"""
        if not sid:
            return False
        try:
            ids = self._gw.get_feature_acls_for_sid(sid)
        except Exception as exc:
            logger.warning(
                "check_feature_access failed",
                extra={"sid": sid, "feature_id": feature_id, "error": str(exc)},
            )
            return False
        return int(feature_id) in set(ids)


# ============================================================================
# DI / Factory
# ============================================================================


@dataclass(frozen=True)
class AclServices:
    """ACL DI 一式 (``AuthServices`` と同じ設計)。"""

    engine: Engine
    gateway: SqlAlchemyAclGateway
    provider: AclProvider
    l1: L1BitmapCache
    l2: L2AclCache
    orchestrator: AclCacheOrchestrator
    sync_service: AclSyncService
    query_service: AclQueryService
    clock: Clock


def build_acl_services(
    engine: Engine,
    *,
    provider: AclProvider | None = None,
    clock: Clock | None = None,
    sid_reuse_detector: SidReuseDetector | None = None,
    l1_ttl_seconds: int = L1_TTL_SECONDS,
    l1_max_sids: int = L1_MAX_SIDS,
    l2_ttl_seconds: int = L2_TTL_SECONDS,
) -> AclServices:
    """``Engine`` + (任意の) 差し替えポートから ``AclServices`` を構築する。"""
    real_clock: Clock = clock or _UtcClock()
    real_provider: AclProvider = provider or NtfsAclProvider(allow_missing_pywin32=True)

    gateway = SqlAlchemyAclGateway(engine)
    l1 = L1BitmapCache(
        clock=real_clock,
        ttl_seconds=l1_ttl_seconds,
        max_sids=l1_max_sids,
    )
    l2 = L2AclCache(gateway, clock=real_clock, ttl_seconds=l2_ttl_seconds)
    orchestrator = AclCacheOrchestrator(l1=l1, l2=l2, gateway=gateway)
    sync_service = AclSyncService(
        gateway=gateway,
        provider=real_provider,
        orchestrator=orchestrator,
        clock=real_clock,
        sid_reuse_detector=sid_reuse_detector,
    )
    query_service = AclQueryService(orchestrator=orchestrator, gateway=gateway)

    return AclServices(
        engine=engine,
        gateway=gateway,
        provider=real_provider,
        l1=l1,
        l2=l2,
        orchestrator=orchestrator,
        sync_service=sync_service,
        query_service=query_service,
        clock=real_clock,
    )


def acl_services_from_db_path(
    db_path: str | Path | None = None,
    **overrides: object,
) -> AclServices:
    """DB パスから ``AclServices`` を構築する (CLI / 統合テスト用)。"""
    path = str(db_path) if db_path is not None else get_default_db_path()
    engine = create_app_engine(path)
    return build_acl_services(engine, **overrides)  # type: ignore[arg-type]
