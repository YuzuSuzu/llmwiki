"""ACL ドメインモデル (T15 Phase 9b)。

NTFS Hybrid 同期 / 3 層キャッシュで取り扱う凍結 dataclass を集約する。

出典:
- doc/output/01_requirements.md v1.0 FR-15 / FR-16 / FR-17 / FR-20 / NFR-S-22
- doc/output/02_functional_design.md v0.4 §4.1 (NTFS Hybrid 同期)
- doc/output/04_architecture.md v0.4 §11 (3 層 ACL キャッシュ) / ADR-005

凍結 dataclass を使う理由:
    ACL 評価結果は「評価時点のスナップショット」。状態遷移
    (drift 検出 / invalidate / 再評価) は repo + service 経由で行う。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

#: ``file_acls.perm`` の値域。
AclPermission = Literal["allow", "deny"]

#: ``file_acls.source`` の値域 (FR-15 Hybrid 同期、drift 補正は ``drift_job``)。
AclSource = Literal["ntfs", "drift_job"]


@dataclass(frozen=True)
class AclEntry:
    """``file_acls`` テーブル 1 行のドメインビュー。

    Attributes:
        file_id: 対象ファイル ID。
        sid: Windows SID 文字列。
        perm: ``allow`` または ``deny``。
        source: ``ntfs`` (Hybrid push) / ``drift_job`` (pull verify) のいずれか。
        synced_at: 最終同期時刻 (ISO8601 文字列で受け取り、ここでは datetime)。
    """

    file_id: int
    sid: str
    perm: AclPermission
    source: AclSource
    synced_at: datetime


@dataclass(frozen=True)
class EffectiveRights:
    """指定 SID に対する評価済の可視性スナップショット (NFR-P-11)。

    Attributes:
        sid: Windows SID 文字列。
        can_read: NTFS 上で当該 SID が READ 可能かどうか。
        evaluated_at: 評価時刻 (UTC、tz-naive)。
    """

    sid: str
    can_read: bool
    evaluated_at: datetime


@dataclass(frozen=True)
class AclSyncRecord:
    """``acl_sync_state`` テーブル 1 行のドメインビュー (FR-15)。

    Attributes:
        path: 対象パス (file または folder の絶対パス)。
        ntfs_sd_hash: NTFS Security Descriptor の SHA256 hex。
        last_synced_at: 最終同期時刻。
        drift_detected: pull verify で差分検出された場合 True。
    """

    path: str
    ntfs_sd_hash: str
    last_synced_at: datetime
    drift_detected: bool


@dataclass(frozen=True)
class AclInvalidationItem:
    """``acl_invalidation_queue`` の 1 件 (NFR-S-22 / FR-15)。

    Attributes:
        queue_id: 自動採番 ID。
        sid: SID (NULL 可、全 SID 対象なら None)。
        file_id: file_id (NULL 可、全 file 対象なら None)。
        reason: ``sid_reuse`` / ``ntfs_change`` / ``drift`` 等の自由文字列。
        enqueued_at: キュー投入時刻。
        processed_at: drain 完了時刻 (未処理は ``None``)。
    """

    queue_id: int
    sid: str | None
    file_id: int | None
    reason: str
    enqueued_at: datetime
    processed_at: datetime | None
