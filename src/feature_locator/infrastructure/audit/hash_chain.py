"""Hash chain 監査ログ writer (T16 Phase 9c、NFR-S-13)。

責務:
    - 直前行の ``row_hash`` を読み、新規行の ``prev_hash`` に格納
    - ``row_hash = sha256(prev_hash + canonical_payload)`` を計算
    - チェーン全体の検証 (``verify_chain``)

canonical_payload:
    フィールドキーをソートして JSON 連結することで、フィールド順序に依存しない
    決定論的 hash を生成する (NFR-S-13 改ざん検知の根拠)。

参照:
- doc/output/01_requirements.md v1.0 NFR-S-13
- doc/output/04_architecture.md v0.4 §11
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from feature_locator.audit.db_gateways import (
    AuditInsert,
    AuditMetaInsert,
    SqlAlchemyAuditGateway,
)
from feature_locator.infrastructure.time.utc_clock import aware_utc_now

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """**tz-aware UTC** で現在時刻を返す (T24-J、Issue P1 #1)。

    Notes:
        ``audit_log.ts`` は SQLite TEXT に ISO 8601 文字列で保存される。
        本関数は ``+00:00`` 接尾辞付き文字列を生成し、過去 (naive 出力) の
        既存行も hash payload に含む ``ts`` 文字列は **行ごとの自記録** で
        あるため row_hash 再計算と整合する (verify_chain は ``row.ts`` を
        そのまま payload に詰め直す)。
    """
    return aware_utc_now()

#: hash chain の起点 (creation genesis)。SQL 上の prev_hash NOT NULL を満たす。
HASH_CHAIN_GENESIS: str = "0" * 64


@dataclass(frozen=True)
class ChainVerificationResult:
    """``verify_chain`` の結果。"""

    ok: bool
    checked_rows: int
    first_broken_audit_id: int | None
    error_message: str | None


def _canonical_payload(payload: dict[str, Any]) -> str:
    """payload を決定論的 JSON 文字列に正規化する。

    Args:
        payload: hash 対象の dict。None は除外せず明示的に保持。

    Returns:
        ソート済キーの JSON 文字列 (空白なし、ensure_ascii=False)。
    """
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def compute_row_hash(*, prev_hash: str, payload: dict[str, Any]) -> str:
    """``sha256(prev_hash || canonical_payload)`` を 16 進文字列で返す。

    Args:
        prev_hash: 直前行の ``row_hash`` (genesis なら ``HASH_CHAIN_GENESIS``)。
        payload: hash 対象の dict (action / user_id 等)。

    Returns:
        SHA-256 hex (64 文字)。
    """
    body = prev_hash + "|" + _canonical_payload(payload)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class HashChainAuditWriter:
    """``audit_log`` への hash chain 担保 writer。

    ``insert_audit_row`` は次の不変条件を満たす:
        1. ``prev_hash`` は直前行の ``row_hash`` (テーブル空なら GENESIS)
        2. ``row_hash`` は ``compute_row_hash(prev_hash, payload)`` と一致

    Notes:
        単一プロセスからの直列書込みを想定 (FD-M2 writer 単一化)。
        本クラスは ``threading.RLock`` で ``append`` / ``append_meta`` を直列化し、
        AuditMiddleware など async 並列呼出でも prev_hash → row_hash の不整合
        (NFR-S-13 偽陽性) を防ぐ。検証ジョブとの共存のため re-entrant lock。
    """

    def __init__(self, gateway: SqlAlchemyAuditGateway) -> None:
        """Args: gateway: ``SqlAlchemyAuditGateway``。"""
        self._gw = gateway
        #: writer / verifier の直列化用 re-entrant lock。
        self._chain_lock: threading.RLock = threading.RLock()

    def append(
        self,
        *,
        action: str,
        user_id: int | None,
        resource_type: str | None,
        resource_id: int | None,
        allowed: bool,
        query_hash: str | None = None,
        metadata: dict[str, Any] | None = None,
        ts: datetime | None = None,
    ) -> int:
        """新規行を append し ``audit_id`` を返す。

        Args:
            action: ``audit_log.CHECK`` 制約に従う action。
            user_id: 実行ユーザ ID (system は None)。
            resource_type: 対象リソース種別 (``file`` / ``feature`` 等)。
            resource_id: 対象 ID。
            allowed: 許可なら True (1)、拒否なら False (0)。
            query_hash: クエリ平文 hash (NFR-S-14)。
            metadata: 追加メタデータ dict (JSON 保存)。
            ts: 書込時刻 (None で現在時刻)。

        Returns:
            新規 ``audit_id``。

        Notes:
            ``_chain_lock`` で ``get_last_audit_row`` → ``insert_audit_row`` を
            critical section として保護し、並列書込み時の prev_hash 取得競合
            (NFR-S-13 整合性違反偽陽性) を防ぐ。
        """
        with self._chain_lock:
            last = self._gw.get_last_audit_row()
            prev_hash = last.row_hash if last is not None else HASH_CHAIN_GENESIS
            metadata_dict = dict(metadata) if metadata else {}
            ts_str = (ts or _utc_now()).isoformat(timespec="seconds")

            payload = {
                "action": action,
                "user_id": user_id,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "allowed": bool(allowed),
                "query_hash": query_hash,
                "metadata": metadata_dict,
                "ts": ts_str,
            }
            row_hash = compute_row_hash(prev_hash=prev_hash, payload=payload)
            metadata_json = json.dumps(
                metadata_dict, sort_keys=True, ensure_ascii=False, default=str
            )

            entry = AuditInsert(
                user_id=user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                allowed=bool(allowed),
                query_hash=query_hash,
                metadata_json=metadata_json,
                prev_hash=prev_hash,
                row_hash=row_hash,
                ts=ts_str,
            )
            return self._gw.insert_audit_row(entry)

    def append_meta(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        target_range: str | None = None,
        ts: datetime | None = None,
    ) -> int:
        """``audit_meta_log`` に hash chain で append する (監査閲覧操作)。

        Notes:
            ``append`` と同じ ``_chain_lock`` で直列化する (NFR-S-13)。
        """
        with self._chain_lock:
            last_hash = self._gw.get_last_audit_meta_hash() or HASH_CHAIN_GENESIS
            ts_str = (ts or _utc_now()).isoformat(timespec="seconds")
            payload = {
                "actor_user_id": actor_user_id,
                "action": action,
                "target_range": target_range,
                "ts": ts_str,
            }
            row_hash = compute_row_hash(prev_hash=last_hash, payload=payload)
            entry = AuditMetaInsert(
                actor_user_id=actor_user_id,
                action=action,
                target_range=target_range,
                prev_hash=last_hash,
                row_hash=row_hash,
                ts=ts_str,
            )
            return self._gw.insert_audit_meta(entry)


def verify_chain(
    gateway: SqlAlchemyAuditGateway,
    *,
    from_audit_id: int | None = None,
    expected_prev_hash: str | None = None,
    allow_anchor_accept: bool = False,
) -> ChainVerificationResult:
    """``audit_log`` チェーン全体の整合性を検証する。

    Args:
        gateway: ``SqlAlchemyAuditGateway``。
        from_audit_id: 検証開始 ``audit_id`` (None なら全件)。
        expected_prev_hash: 起点行で期待される ``prev_hash`` (anchor)。
            ``from_audit_id`` 指定時に外部 anchor から提供することで、
            起点直前の改ざんも検知可能になる (Major-T16-4)。
        allow_anchor_accept: True の場合のみ、``from_audit_id`` 指定 +
            ``expected_prev_hash=None`` で「起点行の prev_hash を anchor として受け入れる」
            後方互換挙動を許可する (R2-M-4)。デフォルト False (NFR-S-13 厳格化)。
            ``from_audit_id=None`` (全件検証) の場合は、起点行が genesis であることを
            前提に anchor accept は常に許可される (genesis は固定値のため改ざん検知に影響なし)。

    Returns:
        ``ChainVerificationResult``。

    Notes:
        - ``from_audit_id`` 指定時に ``expected_prev_hash=None`` かつ
          ``allow_anchor_accept=False`` の場合は ``ok=False`` を返し、
          途中再開検証時の anchor 漏れによる改ざんすり抜けを防ぐ (R2-M-4)。
        - 1 件目で不一致 → ``first_broken_audit_id`` に該当 ID を格納し ``ok=False``。
    """
    checked = 0
    prev_hash: str | None = expected_prev_hash
    for row in gateway.iter_audit_rows(from_id=from_audit_id):
        # 起点行の prev_hash 期待値
        if prev_hash is None:
            if from_audit_id is not None and not allow_anchor_accept:
                return ChainVerificationResult(
                    ok=False,
                    checked_rows=checked,
                    first_broken_audit_id=row.audit_id,
                    error_message=(
                        "from_audit_id requires expected_prev_hash "
                        "(or pass allow_anchor_accept=True to use row.prev_hash)"
                    ),
                )
            prev_hash = row.prev_hash  # anchor accept (genesis 起点 or 明示許可時)
        if row.prev_hash != prev_hash:
            return ChainVerificationResult(
                ok=False,
                checked_rows=checked,
                first_broken_audit_id=row.audit_id,
                error_message=(
                    f"prev_hash mismatch at audit_id={row.audit_id}: "
                    f"expected {prev_hash[:8]}.. got {row.prev_hash[:8]}.."
                ),
            )
        # row_hash 再計算
        try:
            payload_metadata: dict[str, Any] = (
                json.loads(row.metadata_json) if row.metadata_json else {}
            )
        except json.JSONDecodeError:
            return ChainVerificationResult(
                ok=False,
                checked_rows=checked,
                first_broken_audit_id=row.audit_id,
                error_message=f"metadata JSON corrupt at audit_id={row.audit_id}",
            )
        payload = {
            "action": row.action,
            "user_id": row.user_id,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "allowed": bool(row.allowed),
            "query_hash": row.query_hash,
            "metadata": payload_metadata,
            "ts": row.ts,
        }
        expected = compute_row_hash(prev_hash=row.prev_hash, payload=payload)
        if expected != row.row_hash:
            return ChainVerificationResult(
                ok=False,
                checked_rows=checked,
                first_broken_audit_id=row.audit_id,
                error_message=(
                    f"row_hash mismatch at audit_id={row.audit_id}: "
                    f"expected {expected[:8]}.. got {row.row_hash[:8]}.."
                ),
            )
        prev_hash = row.row_hash
        checked += 1

    return ChainVerificationResult(
        ok=True, checked_rows=checked, first_broken_audit_id=None, error_message=None
    )
