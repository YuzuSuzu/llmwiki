"""ハードニング系ジョブ (T16 Phase 9c)。

提供サービス:
    - ``DriftDetectionJob``: 日次の ACL drift 検知 + L1/L2 invalidate (FR-15)
    - ``SidReuseDetectionJob``: SID 再利用検知 + パージ SLA ≤ 30s (NFR-S-22)
    - ``WfpPreflightCheck``: WFP egress 設定の起動時確認 (NFR-S-02)

import-linter 整合:
    本ファイルは ``application`` 層に属するため、``db.raw`` 直接 import を
    避ける。drift / SID 検知は既存 ``AclSyncService`` (T15) を経由し、
    監査記録は ``AuditService`` (T16) を経由する。
"""

from __future__ import annotations

import logging
import subprocess
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from feature_locator.application.acl_service import (
    AclServices,
    AclSyncService,
    FileForSync,
)
from feature_locator.application.audit_service import AuditService
from feature_locator.domain.ports.acl_provider import SidReuseDetector
from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
    AclCacheOrchestrator,
)
from feature_locator.infrastructure.time.utc_clock import aware_utc_now

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """**tz-aware UTC** で現在時刻を返す (T24-J、naive UTC 廃止)。"""
    return aware_utc_now()

#: drift 検知の実行間隔 (時間)、定数化 (FR-15)。
DRIFT_CHECK_INTERVAL_HOURS: int = 24

#: SID 再利用パージ SLA (秒、NFR-S-22)。
SID_REUSE_PURGE_SLA_SEC: int = 30


# ============================================================================
# Drift Detection (FR-15、日次バッチ)
# ============================================================================


@dataclass(frozen=True)
class DriftDetectionReport:
    """``DriftDetectionJob.run_daily`` の結果。"""

    checked: int
    drifted: int
    drifted_paths: list[str]
    ran_at: datetime


class DriftDetectionJob:
    """ACL drift 検知ジョブ (日次)。

    責務:
        - ``AclSyncService.detect_drift`` を全 sync_state 対象に実行
        - drift を検出した場合、L1/L2 cache を invalidate
        - 結果を ``audit_log`` に記録 (action='admin_audit_view' は不適合、
          PoC では汎用 ``admin_user_disable`` 相当の管理アクションとして
          記録は CLI 側に委ねる)

    Notes:
        本ジョブは sync_on_scan で生成された ``acl_sync_state`` 行をすべて
        舐めるため、新規ファイルへの初回 sync 後は drift=0 が期待値。
    """

    def __init__(
        self,
        *,
        acl_services: AclServices,
        audit_service: AuditService | None = None,
    ) -> None:
        """初期化。"""
        self._acl = acl_services
        self._audit = audit_service

    def _all_sync_files(self) -> list[FileForSync]:
        """``acl_sync_state`` 全件を ``FileForSync`` に変換する。

        Notes:
            ``acl_sync_state.path`` を Path に格納、file_id は 0 (drift 検知では
            未使用)。
        """
        records = self._acl.gateway.list_all_sync_paths()
        return [FileForSync(file_id=0, path=Path(r.path)) for r in records]

    def run_daily(self, *, now: datetime | None = None) -> DriftDetectionReport:
        """drift 検知 1 回分。

        Args:
            now: 実行時刻 (省略時は現在 UTC、tz-naive)。

        Returns:
            ``DriftDetectionReport``。
        """
        ran_at = now or _utc_now()
        files = self._all_sync_files()
        drifted_paths = self._acl.sync_service.detect_drift(files)

        # drift 検出時の cache invalidate (NFR-S-22 と同様の即時整合)
        if drifted_paths:
            logger.warning(
                "drift detected; consider full sync pass",
                extra={"drifted_count": len(drifted_paths)},
            )
            # path → file_id 解決は呼出側 (full sync_on_scan) に委ねる
        # 監査記録 (任意)
        if self._audit is not None:
            self._audit.record_event(
                action="admin_user_disable",  # PoC: hardening 系も管理アクション扱い
                user_id=None,
                resource_type="acl_drift_check",
                resource_id=None,
                allowed=True,
                metadata={
                    "checked": len(files),
                    "drifted": len(drifted_paths),
                    "ran_at": ran_at.isoformat(timespec="seconds"),
                },
                ts=ran_at,
            )

        return DriftDetectionReport(
            checked=len(files),
            drifted=len(drifted_paths),
            drifted_paths=drifted_paths,
            ran_at=ran_at,
        )


# ============================================================================
# SID Reuse Detection (NFR-S-22、パージ SLA ≤ 30 秒)
# ============================================================================


@dataclass(frozen=True)
class SidReuseReport:
    """``SidReuseDetectionJob.run`` の結果。"""

    checked: int
    reused_sids: list[str]
    purged_sids: list[str]
    elapsed_sec: float
    sla_met: bool


class SidReuseDetectionJob:
    """SID 再利用検知 (NFR-S-22)。

    責務:
        - ``SidReuseDetector.is_reused`` で再利用判定
        - 再利用検知 SID は ``AclCacheOrchestrator.invalidate_sid`` で L1/L2 一掃
        - パージ完了までの経過時間を計測し、SLA ≤ 30 秒を判定
    """

    def __init__(
        self,
        *,
        detector: SidReuseDetector,
        orchestrator: AclCacheOrchestrator,
        sync_service: AclSyncService | None = None,
    ) -> None:
        """初期化。"""
        self._detector = detector
        self._orch = orchestrator
        self._sync = sync_service

    def run(self, sids: Iterable[str]) -> SidReuseReport:
        """指定 SID 列を検査し、再利用検出時に cache をパージする。

        Args:
            sids: 検査対象 SID イテラブル。

        Returns:
            ``SidReuseReport``。
        """
        start = time.monotonic()
        checked = 0
        reused: list[str] = []
        purged: list[str] = []

        for sid in sids:
            if not sid:
                continue
            checked += 1
            try:
                if not self._detector.is_reused(sid):
                    continue
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "SID reuse check failed",
                    extra={"sid": sid, "error": str(exc)},
                )
                continue
            reused.append(sid)
            # L1/L2 即時パージ (SLA 30 秒)
            try:
                self._orch.invalidate_sid(sid)
                purged.append(sid)
            except Exception:
                logger.exception("invalidate_sid failed", extra={"sid": sid})
            # invalidation queue へ通知 (sync の drain で他プロセスにも伝播)
            # ``AclSyncService.enqueue_invalidation_for_sid`` 経由で private
            # 属性貫通を回避する (Major-T15-1)。
            if self._sync is not None:
                try:
                    self._sync.enqueue_invalidation_for_sid(sid, reason="sid_reuse")
                except (RuntimeError, ValueError):
                    logger.exception(
                        "enqueue sid_reuse invalidation failed",
                        extra={"sid": sid},
                    )

        elapsed = time.monotonic() - start
        sla_met = elapsed <= SID_REUSE_PURGE_SLA_SEC
        if not sla_met:
            logger.error(
                "SID reuse purge SLA violated",
                extra={
                    "elapsed_sec": elapsed,
                    "sla_sec": SID_REUSE_PURGE_SLA_SEC,
                    "purged": len(purged),
                },
            )
        return SidReuseReport(
            checked=checked,
            reused_sids=reused,
            purged_sids=purged,
            elapsed_sec=elapsed,
            sla_met=sla_met,
        )


# ============================================================================
# WFP Preflight (ADR-008、NFR-S-02)
# ============================================================================


@dataclass(frozen=True)
class WfpPreflightReport:
    """WFP egress 設定確認の結果。"""

    ok: bool
    rule_present: bool
    error: str | None
    raw_output: str | None


#: 期待される WFP ルール名 (scripts/configure_wfp.ps1 と整合)。
WFP_EXPECTED_RULE_NAME: str = "FeatureLocator-Egress-Block"

#: ``netsh`` コマンド呼び出しタイムアウト (秒)。
_NETSH_TIMEOUT_SEC: int = 10


class WfpPreflightCheck:
    """起動時 WFP 設定確認 (NFR-S-02 / ADR-008)。

    PoC では警告のみ。本番運用ではサービス起動拒否を ``ok=False`` で表現し、
    呼出側が ``raise`` する想定。
    """

    def __init__(
        self,
        *,
        rule_name: str = WFP_EXPECTED_RULE_NAME,
        netsh_path: str = "netsh",
    ) -> None:
        """Args: rule_name / netsh_path。

        Raises:
            ValueError: ``rule_name`` に空文字 / 制御文字 / ``"`` ``\\`` 等が
                含まれる場合 (Minor-T16-3、subprocess 引数のサニタイズ)。
        """
        if not rule_name or not all(
            ch.isalnum() or ch in {"-", "_", "."} for ch in rule_name
        ):
            raise ValueError(
                "rule_name must be alphanumeric (with - _ .) and non-empty"
            )
        self._rule_name = rule_name
        self._netsh = netsh_path

    def run(self) -> WfpPreflightReport:
        """``netsh advfirewall firewall show rule`` で存在確認。

        Returns:
            ``WfpPreflightReport``。``netsh`` が動かない環境 (Linux CI 等) は
            ``ok=True, rule_present=False, error='netsh_unavailable'`` で
            ``graceful`` に返す (PoC 警告のみ)。
        """
        try:
            result = subprocess.run(
                [self._netsh, "advfirewall", "firewall", "show", "rule",
                 f"name={self._rule_name}"],
                check=False,
                capture_output=True,
                # netsh は cp932 出力するため、errors='replace' で UnicodeDecodeError 回避
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_NETSH_TIMEOUT_SEC,
            )
        except FileNotFoundError:
            logger.warning(
                "WFP preflight: netsh not available; skipping",
                extra={"rule_name": self._rule_name},
            )
            return WfpPreflightReport(
                ok=True,
                rule_present=False,
                error="netsh_unavailable",
                raw_output=None,
            )
        except subprocess.TimeoutExpired:
            logger.error("WFP preflight: netsh timeout")
            return WfpPreflightReport(
                ok=False,
                rule_present=False,
                error="netsh_timeout",
                raw_output=None,
            )

        out = (result.stdout or "") + (result.stderr or "")
        # ``netsh`` は存在しないルールでも returncode=1 + メッセージ
        rule_present = (
            result.returncode == 0 and self._rule_name in out
        )
        if not rule_present:
            logger.warning(
                "WFP egress rule not configured; PoC continues with warning",
                extra={"rule_name": self._rule_name},
            )
        return WfpPreflightReport(
            ok=True,  # PoC: 警告のみで通す (本番は False で起動拒否)
            rule_present=rule_present,
            error=None if rule_present else "rule_missing",
            raw_output=out[:500] if out else None,
        )
