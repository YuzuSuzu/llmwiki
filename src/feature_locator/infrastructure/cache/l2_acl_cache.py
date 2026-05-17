"""L2 ACL キャッシュ (SQLite ``acl_cache`` アダプタ、T15 Phase 9b)。

TTL 15 分を ``evaluated_at`` 列で管理する。
本体の SQL は ``acl.db_gateways.SqlAlchemyAclGateway`` 経由で行うため、
本クラス自体は薄いラッパ + TTL 判定ロジックに留める。

参照:
- doc/output/04_architecture.md v0.4 §11 ADR-005
- ``db.raw.acl_repo`` (UPSERT / lookup)
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from feature_locator.acl.db_gateways import SqlAlchemyAclGateway
from feature_locator.db.raw.acl_repo import AclCacheEntry, AclCacheRecord
from feature_locator.domain.ports.clock import Clock
from feature_locator.infrastructure.time.utc_clock import ensure_aware_utc

logger = logging.getLogger(__name__)

#: L2 TTL (秒)、ADR-005 既定 15 分。
L2_TTL_SECONDS: int = 900


class L2AclCache:
    """SQLite ``acl_cache`` テーブルアダプタ。

    Notes:
        ``lookup`` 系は TTL 切れエントリも返すが、``can_read`` の値域は
        ``True``/``False``/``None`` (= miss) を区別する。Orchestrator が
        ``None`` を見たら L3 に降りる。
    """

    def __init__(
        self,
        gateway: SqlAlchemyAclGateway,
        *,
        clock: Clock,
        ttl_seconds: int = L2_TTL_SECONDS,
    ) -> None:
        """初期化。

        Args:
            gateway: ``acl.db_gateways.SqlAlchemyAclGateway``。
            clock: ``Clock`` Port (TTL 判定の決定論性)。
            ttl_seconds: L2 TTL (秒)。
        """
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._gateway = gateway
        self._clock = clock
        self._ttl = timedelta(seconds=ttl_seconds)

    def _parse_evaluated_at(self, raw: str) -> datetime | None:
        """SQLite ``CURRENT_TIMESTAMP`` 文字列 → ``datetime``。"""
        try:
            return datetime.fromisoformat(raw.replace(" ", "T"))
        except ValueError:
            logger.warning("invalid evaluated_at format", extra={"value": raw})
            return None

    def _is_fresh(self, rec: AclCacheRecord) -> bool:
        """TTL 内なら ``True``。

        T24-J: ``Clock`` Port 本番実装が aware UTC を返すため、SQLite
        ``CURRENT_TIMESTAMP`` 由来の naive ISO 文字列をパースした結果は
        ``ensure_aware_utc`` で UTC として解釈し、aware-naive 比較
        TypeError を防ぐ。
        """
        evaluated = self._parse_evaluated_at(rec.evaluated_at)
        if evaluated is None:
            return False
        # naive UTC (legacy DB レコード) または aware UTC のいずれも受理
        evaluated_aware = ensure_aware_utc(evaluated)
        now_aware = ensure_aware_utc(self._clock.now())
        return now_aware - evaluated_aware < self._ttl

    def lookup(self, sid: str, file_id: int) -> bool | None:
        """単一の ``(sid, file_id)`` を引く。

        Returns:
            ``True`` (allow) / ``False`` (deny) / ``None`` (miss or TTL 切れ)。
        """
        hits = self._gateway.lookup_acl_cache(sid, [file_id])
        rec = hits.get(int(file_id))
        if rec is None:
            return None
        if not self._is_fresh(rec):
            return None
        return rec.can_read

    def lookup_many(
        self, sid: str, file_ids: Iterable[int]
    ) -> dict[int, bool]:
        """bulk lookup (TTL 切れ / miss は dict から除外)。"""
        records = self._gateway.lookup_acl_cache(sid, file_ids)
        result: dict[int, bool] = {}
        for fid, rec in records.items():
            if self._is_fresh(rec):
                result[fid] = rec.can_read
        return result

    def lookup_visible_file_ids(self, sid: str) -> list[int] | None:
        """指定 SID の全エントリから ``can_read=True`` の file_id 列を返す。

        Returns:
            TTL 内のレコードが 1 件でもあればリスト (空でも返す)。
            全くキャッシュが無い場合は ``None`` (= cold start、L1 構築不能)。
        """
        records = self._gateway.lookup_acl_cache_all_for_sid(sid)
        if not records:
            return None
        fresh = [r for r in records if self._is_fresh(r)]
        if not fresh:
            return None
        return [r.file_id for r in fresh if r.can_read]

    def put_many(self, entries: Sequence[AclCacheEntry]) -> int:
        """L2 UPSERT。"""
        return self._gateway.put_acl_cache_many(entries)

    def invalidate_sid(self, sid: str) -> int:
        """指定 SID の全行を削除 (NFR-S-22)。"""
        return self._gateway.invalidate_acl_cache_sid(sid)

    def invalidate_files(self, file_ids: Iterable[int]) -> int:
        """指定 file_id の全行を削除。"""
        return self._gateway.invalidate_acl_cache_files(file_ids)

    def purge_expired(self) -> int:
        """TTL 切れエントリを物理削除する (バッチ用)。"""
        return self._gateway.purge_expired_acl_cache(int(self._ttl.total_seconds()))
