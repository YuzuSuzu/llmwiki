"""ACL 関連テーブルの低レベル CRUD (T15 Phase 9b)。

対象テーブル:
    - ``file_acls`` / ``feature_acls`` / ``folder_acls``
    - ``acl_sync_state`` (FR-15 Hybrid 同期 drift 検出)
    - ``acl_cache`` (L2 キャッシュ、TTL 15 分)
    - ``acl_invalidation_queue`` (NFR-S-22 SID 再利用 / NTFS 変更通知)

設計方針:
    ``db.raw`` は ``domain`` を import しない (layered contract)。
    raw DTO (``AclCacheRecord`` 等) を返し、上位層 (acl.db_gateways) で
    ドメインモデルへ変換する。Pure SQL + bind param。

参照:
- ``db/migrations/versions/20260514_0001_initial_schema.py`` (DDL)
- doc/output/02_functional_design.md v0.4 §4.1
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


# ============================================================================
# DTO
# ============================================================================


@dataclass(frozen=True)
class FileAclInsert:
    """``file_acls`` 1 件分の入力 DTO。"""

    file_id: int
    sid: str
    perm: str  # 'allow' | 'deny'
    source: str = "ntfs"


@dataclass(frozen=True)
class FeatureAclInsert:
    """``feature_acls`` 1 件分の入力 DTO (BLK-1 / FR-17)。"""

    feature_id: int
    sid: str
    perm: str  # 'allow' | 'deny'
    derived_from: str = "file_acl_intersection"


@dataclass(frozen=True)
class AclCacheEntry:
    """``acl_cache`` の 1 件 (put_many 用)。"""

    sid: str
    file_id: int
    can_read: bool


@dataclass(frozen=True)
class AclCacheRecord:
    """``acl_cache`` テーブル 1 行の raw 表現。"""

    cache_id: int
    sid: str
    file_id: int
    can_read: bool
    evaluated_at: str  # ISO8601


@dataclass(frozen=True)
class AclSyncStateRecord:
    """``acl_sync_state`` 1 行の raw 表現。"""

    path: str
    ntfs_sd_hash: str
    last_synced_at: str
    drift_detected: bool


@dataclass(frozen=True)
class AclInvalidationRecord:
    """``acl_invalidation_queue`` 1 行の raw 表現。"""

    queue_id: int
    sid: str | None
    file_id: int | None
    reason: str
    enqueued_at: str
    processed_at: str | None


# ============================================================================
# file_acls
# ============================================================================


def insert_file_acl(
    engine: Engine,
    *,
    file_id: int,
    sid: str,
    perm: str,
    source: str = "ntfs",
) -> int:
    """``file_acls`` に 1 行 INSERT する。重複は UNIQUE 違反でスキップ。

    Returns:
        新規 ``acl_id`` (重複時は 0)。
    """
    if perm not in ("allow", "deny"):
        raise ValueError(f"perm must be 'allow' or 'deny', got {perm!r}")
    sql = text(
        """
        INSERT OR IGNORE INTO file_acls (file_id, sid, perm, source)
        VALUES (:fid, :sid, :perm, :source)
        """
    )
    with engine.begin() as conn:
        result = conn.execute(
            sql,
            {"fid": int(file_id), "sid": sid, "perm": perm, "source": source},
        )
    return int(result.lastrowid or 0)


def bulk_insert_file_acls(
    engine: Engine, entries: Sequence[FileAclInsert]
) -> int:
    """``file_acls`` に複数行 INSERT する (Hybrid push、重複は無視)。

    Returns:
        ``rowcount`` ベースの追加件数 (SQLite では合計値、UNIQUE 競合分は除く)。
    """
    if not entries:
        return 0
    sql = text(
        """
        INSERT OR IGNORE INTO file_acls (file_id, sid, perm, source)
        VALUES (:fid, :sid, :perm, :source)
        """
    )
    params = [
        {"fid": int(e.file_id), "sid": e.sid, "perm": e.perm, "source": e.source}
        for e in entries
    ]
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.rowcount or 0)


def delete_file_acls_for_file(engine: Engine, file_id: int) -> int:
    """指定 file_id の全 ACE を削除する (Hybrid push の上書き準備)。"""
    sql = text("DELETE FROM file_acls WHERE file_id = :fid")
    with engine.begin() as conn:
        result = conn.execute(sql, {"fid": int(file_id)})
    return int(result.rowcount or 0)


def get_file_acls_for_sid(engine: Engine, sid: str) -> list[int]:
    """``sid`` が ``allow`` を持つ ``file_id`` 列を返す (deny 除外済み)。

    Returns:
        ``file_id`` のリスト。
    """
    sql = text(
        """
        SELECT DISTINCT file_id
        FROM file_acls
        WHERE sid = :sid AND perm = 'allow'
          AND file_id NOT IN (
              SELECT file_id FROM file_acls WHERE sid = :sid AND perm = 'deny'
          )
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"sid": sid}).fetchall()
    return [int(r[0]) for r in rows]


def upsert_feature_acl(
    engine: Engine,
    *,
    feature_id: int,
    sid: str,
    perm: str = "allow",
    derived_from: str = "file_acl_intersection",
) -> int:
    """``feature_acls`` を 1 件 UPSERT する (FR-17 積集合派生)。

    BLK-1 (T20 監査): feature_acls 一次テーブル populate のための writer。
    UNIQUE(feature_id, sid, perm) を活用、重複は INSERT OR IGNORE で素通り。

    Args:
        engine: SQLAlchemy ``Engine``。
        feature_id: 対象 ``features.feature_id``。
        sid: 対象 SID。
        perm: ``'allow'`` または ``'deny'``。
        derived_from: 派生元 (``file_acl_intersection`` 等)。

    Returns:
        新規 ``acl_id`` (重複時は 0)。
    """
    if perm not in ("allow", "deny"):
        raise ValueError(f"perm must be 'allow' or 'deny', got {perm!r}")
    sql = text(
        """
        INSERT OR IGNORE INTO feature_acls (
            feature_id, sid, perm, derived_from
        ) VALUES (
            :fid, :sid, :perm, :derived
        )
        """
    )
    with engine.begin() as conn:
        result = conn.execute(
            sql,
            {
                "fid": int(feature_id),
                "sid": sid,
                "perm": perm,
                "derived": derived_from,
            },
        )
        # SQLite INSERT OR IGNORE は重複時 rowcount=0 になる (lastrowid は
        # 前回の INSERT 値を残すため信頼不能)。rowcount=0 のときは 0 を返す。
        if (result.rowcount or 0) == 0:
            return 0
    return int(result.lastrowid or 0)


def bulk_upsert_feature_acls(
    engine: Engine,
    entries: Sequence[FeatureAclInsert],
) -> int:
    """``feature_acls`` 複数行 INSERT OR IGNORE (BLK-1, FR-17)。

    Args:
        engine: SQLAlchemy ``Engine``。
        entries: 投入対象 DTO 列。

    Returns:
        実際に挿入された件数 (``rowcount`` 合計)。
    """
    if not entries:
        return 0
    sql = text(
        """
        INSERT OR IGNORE INTO feature_acls (
            feature_id, sid, perm, derived_from
        ) VALUES (
            :fid, :sid, :perm, :derived
        )
        """
    )
    params = [
        {
            "fid": int(e.feature_id),
            "sid": e.sid,
            "perm": e.perm,
            "derived": e.derived_from,
        }
        for e in entries
    ]
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.rowcount or 0)


def count_feature_acls(engine: Engine) -> int:
    """``feature_acls`` 総件数 (BLK-1 populate idempotency 判定用)。"""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM feature_acls")).fetchone()
    return int(row[0]) if row is not None else 0


def populate_feature_acls_from_intersection(engine: Engine) -> int:
    """``file_acls`` と ``feature_mentions`` の積集合から ``feature_acls`` を派生 populate する。

    BLK-1 (T20 監査 / FR-17): 機能 ACL は file ACL の積集合から導出される。
    Wiki / extraction 完了後にバッチで一次テーブルを構築することで
    ``AclQueryService.get_visible_feature_ids`` のフォールバック (file_acls
    → JOIN) を一次テーブル参照に切替可能になる (NFR-P-01 600ms SLA 担保)。

    実装ロジック (idempotent):
        feature_acls (feature_id, sid, perm='allow') について
            sid が file_acl.allow を持つ全 file_id のうち、
            その feature_id の feature_mentions と JOIN したものが
            「(feature_id, sid) で allow」と判定される。
        deny は file_acl.deny がいずれかの mention file_id にあれば deny 優先。

    Args:
        engine: SQLAlchemy ``Engine``。

    Returns:
        ``feature_acls`` に新規 INSERT された件数。
    """
    # allow: feature の少なくとも 1 つの mention に sid が allow を持つ
    allow_sql = text(
        """
        INSERT OR IGNORE INTO feature_acls (feature_id, sid, perm, derived_from)
        SELECT DISTINCT m.feature_id, fa.sid, 'allow', 'file_acl_intersection'
          FROM feature_mentions m
          JOIN file_acls fa ON fa.file_id = m.file_id
         WHERE fa.perm = 'allow'
           AND m.feature_id IS NOT NULL
        """
    )
    # deny: 同上で deny 行を派生
    deny_sql = text(
        """
        INSERT OR IGNORE INTO feature_acls (feature_id, sid, perm, derived_from)
        SELECT DISTINCT m.feature_id, fa.sid, 'deny', 'file_acl_intersection'
          FROM feature_mentions m
          JOIN file_acls fa ON fa.file_id = m.file_id
         WHERE fa.perm = 'deny'
           AND m.feature_id IS NOT NULL
        """
    )
    inserted = 0
    with engine.begin() as conn:
        r1 = conn.execute(allow_sql)
        inserted += int(r1.rowcount or 0)
        r2 = conn.execute(deny_sql)
        inserted += int(r2.rowcount or 0)
    return inserted


def get_feature_acls_for_sid(engine: Engine, sid: str) -> list[int]:
    """``sid`` が ``allow`` を持つ ``feature_id`` 列を返す。"""
    sql = text(
        """
        SELECT DISTINCT feature_id
        FROM feature_acls
        WHERE sid = :sid AND perm = 'allow'
          AND feature_id NOT IN (
              SELECT feature_id FROM feature_acls WHERE sid = :sid AND perm = 'deny'
          )
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"sid": sid}).fetchall()
    return [int(r[0]) for r in rows]


def get_feature_ids_for_file_ids(
    engine: Engine, file_ids: Iterable[int]
) -> list[int]:
    """指定 ``file_ids`` に紐づく ``feature_id`` 集合を返す (R1-C-1)。

    LLM Pre 検証で「ACL 可視 file_id から派生する feature 可視集合」を
    独立に組み立てるために用いる。``feature_mentions`` JOIN を使う。

    Args:
        engine: SQLAlchemy ``Engine``。
        file_ids: 対象 file_id 列 (空なら ``[]`` を返す)。

    Returns:
        重複排除済み ``feature_id`` 列。
    """
    ids = [int(f) for f in file_ids if f is not None]
    if not ids:
        return []
    # SQLite IN 句は bind パラメータ列で展開する
    placeholders = ",".join(f":f{i}" for i in range(len(ids)))
    params = {f"f{i}": v for i, v in enumerate(ids)}
    sql = text(
        f"""
        SELECT DISTINCT m.feature_id
          FROM feature_mentions m
         WHERE m.feature_id IS NOT NULL
           AND m.file_id IN ({placeholders})
        """  # noqa: S608 — placeholders はループ生成、値は bind param
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [int(r[0]) for r in rows]


def get_folder_acls_for_sid(engine: Engine, sid: str) -> list[int]:
    """``sid`` が ``allow`` を持つ ``folder_id`` 列を返す。"""
    sql = text(
        """
        SELECT DISTINCT folder_id
        FROM folder_acls
        WHERE sid = :sid AND perm = 'allow'
          AND folder_id NOT IN (
              SELECT folder_id FROM folder_acls WHERE sid = :sid AND perm = 'deny'
          )
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"sid": sid}).fetchall()
    return [int(r[0]) for r in rows]


# ============================================================================
# acl_sync_state
# ============================================================================


def upsert_acl_sync_state(
    engine: Engine,
    *,
    path: str,
    ntfs_sd_hash: str,
    drift_detected: bool = False,
) -> None:
    """``acl_sync_state`` UPSERT (drift_detected も同時更新)。"""
    sql = text(
        """
        INSERT INTO acl_sync_state (path, ntfs_sd_hash, drift_detected, last_synced_at)
        VALUES (:p, :h, :d, CURRENT_TIMESTAMP)
        ON CONFLICT(path) DO UPDATE SET
            ntfs_sd_hash = excluded.ntfs_sd_hash,
            drift_detected = excluded.drift_detected,
            last_synced_at = CURRENT_TIMESTAMP
        """
    )
    with engine.begin() as conn:
        conn.execute(sql, {"p": path, "h": ntfs_sd_hash, "d": 1 if drift_detected else 0})


def get_acl_sync_state(engine: Engine, path: str) -> AclSyncStateRecord | None:
    """``path`` の sync state を取得する。"""
    sql = text(
        "SELECT path, ntfs_sd_hash, last_synced_at, drift_detected "
        "FROM acl_sync_state WHERE path = :p"
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"p": path}).fetchone()
    if row is None:
        return None
    return AclSyncStateRecord(
        path=str(row[0]),
        ntfs_sd_hash=str(row[1]),
        last_synced_at=str(row[2]),
        drift_detected=bool(int(row[3])),
    )


def get_drifted_paths(engine: Engine) -> list[str]:
    """drift_detected=1 のパス列を返す (FR-15 監視ジョブ用)。"""
    sql = text(
        "SELECT path FROM acl_sync_state WHERE drift_detected = 1 "
        "ORDER BY last_synced_at"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [str(r[0]) for r in rows]


def list_all_sync_paths(engine: Engine) -> list[AclSyncStateRecord]:
    """acl_sync_state 全件を返す (drift 検知バッチ用)。"""
    sql = text(
        "SELECT path, ntfs_sd_hash, last_synced_at, drift_detected "
        "FROM acl_sync_state"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [
        AclSyncStateRecord(
            path=str(r[0]),
            ntfs_sd_hash=str(r[1]),
            last_synced_at=str(r[2]),
            drift_detected=bool(int(r[3])),
        )
        for r in rows
    ]


# ============================================================================
# acl_cache (L2)
# ============================================================================


def lookup_acl_cache(
    engine: Engine, sid: str, file_ids: Iterable[int]
) -> dict[int, AclCacheRecord]:
    """L2 acl_cache を bulk 検索する。

    Args:
        engine: SQLAlchemy ``Engine``。
        sid: 対象 SID。
        file_ids: 検索対象 ``file_id`` 列。

    Returns:
        ``file_id → AclCacheRecord`` の辞書 (見つかった分のみ)。
    """
    ids = [int(fid) for fid in file_ids]
    if not ids:
        return {}
    # IN 句は :id0, :id1, ... の手動展開で構築する (SQLite + 大量 ID 対応)。
    placeholders = ",".join(f":id{i}" for i in range(len(ids)))
    sql_expanded = text(
        f"SELECT cache_id, sid, file_id, can_read, evaluated_at "  # noqa: S608
        f"FROM acl_cache WHERE sid = :sid AND file_id IN ({placeholders})"
    )
    params: dict[str, object] = {"sid": sid}
    for i, fid in enumerate(ids):
        params[f"id{i}"] = fid
    with engine.connect() as conn:
        rows = conn.execute(sql_expanded, params).fetchall()
    return {
        int(r[2]): AclCacheRecord(
            cache_id=int(r[0]),
            sid=str(r[1]),
            file_id=int(r[2]),
            can_read=bool(int(r[3])),
            evaluated_at=str(r[4]),
        )
        for r in rows
    }


def lookup_acl_cache_all_for_sid(
    engine: Engine, sid: str
) -> list[AclCacheRecord]:
    """指定 SID の全 acl_cache 行を返す (L1 構築用)。"""
    sql = text(
        "SELECT cache_id, sid, file_id, can_read, evaluated_at "
        "FROM acl_cache WHERE sid = :sid"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"sid": sid}).fetchall()
    return [
        AclCacheRecord(
            cache_id=int(r[0]),
            sid=str(r[1]),
            file_id=int(r[2]),
            can_read=bool(int(r[3])),
            evaluated_at=str(r[4]),
        )
        for r in rows
    ]


def put_acl_cache_many(engine: Engine, entries: Sequence[AclCacheEntry]) -> int:
    """``acl_cache`` UPSERT (TTL は ``evaluated_at`` で計測する前提)。"""
    if not entries:
        return 0
    sql = text(
        """
        INSERT INTO acl_cache (sid, file_id, can_read, evaluated_at)
        VALUES (:sid, :fid, :can_read, CURRENT_TIMESTAMP)
        ON CONFLICT(sid, file_id) DO UPDATE SET
            can_read = excluded.can_read,
            evaluated_at = CURRENT_TIMESTAMP
        """
    )
    params = [
        {"sid": e.sid, "fid": int(e.file_id), "can_read": 1 if e.can_read else 0}
        for e in entries
    ]
    with engine.begin() as conn:
        result = conn.execute(sql, params)
    return int(result.rowcount or 0)


def invalidate_acl_cache_sid(engine: Engine, sid: str) -> int:
    """指定 SID の acl_cache を全削除する (NFR-S-22)。"""
    sql = text("DELETE FROM acl_cache WHERE sid = :sid")
    with engine.begin() as conn:
        result = conn.execute(sql, {"sid": sid})
    return int(result.rowcount or 0)


def invalidate_acl_cache_files(engine: Engine, file_ids: Iterable[int]) -> int:
    """指定 ``file_id`` 列の acl_cache 行を一括削除する。"""
    ids = [int(fid) for fid in file_ids]
    if not ids:
        return 0
    placeholders = ",".join(f":id{i}" for i in range(len(ids)))
    sql_expanded = text(
        f"DELETE FROM acl_cache WHERE file_id IN ({placeholders})"  # noqa: S608
    )
    params = {f"id{i}": fid for i, fid in enumerate(ids)}
    with engine.begin() as conn:
        result = conn.execute(sql_expanded, params)
    return int(result.rowcount or 0)


def purge_expired_acl_cache(engine: Engine, ttl_seconds: int) -> int:
    """``evaluated_at`` が TTL を過ぎたエントリを削除する。"""
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    sql = text(
        "DELETE FROM acl_cache WHERE evaluated_at < datetime('now', :delta)"
    )
    with engine.begin() as conn:
        result = conn.execute(sql, {"delta": f"-{int(ttl_seconds)} seconds"})
    return int(result.rowcount or 0)


# ============================================================================
# acl_invalidation_queue
# ============================================================================


def enqueue_invalidation(
    engine: Engine,
    *,
    sid: str | None,
    file_id: int | None,
    reason: str,
) -> int:
    """ACL 無効化要求をキューに投入する。

    Returns:
        ``queue_id``。
    """
    if not reason:
        raise ValueError("reason must not be empty")
    sql = text(
        """
        INSERT INTO acl_invalidation_queue (sid, file_id, reason)
        VALUES (:sid, :fid, :reason)
        RETURNING queue_id
        """
    )
    with engine.begin() as conn:
        new_id = conn.execute(
            sql,
            {"sid": sid, "fid": int(file_id) if file_id is not None else None, "reason": reason},
        ).scalar_one()
    return int(new_id)


def dequeue_invalidations(
    engine: Engine, *, limit: int = 100
) -> list[AclInvalidationRecord]:
    """未処理キューを ``limit`` 件まで取得する (FIFO、processed_at IS NULL)。"""
    if limit <= 0:
        raise ValueError("limit must be positive")
    sql = text(
        """
        SELECT queue_id, sid, file_id, reason, enqueued_at, processed_at
        FROM acl_invalidation_queue
        WHERE processed_at IS NULL
        ORDER BY queue_id
        LIMIT :lim
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"lim": int(limit)}).fetchall()
    return [
        AclInvalidationRecord(
            queue_id=int(r[0]),
            sid=str(r[1]) if r[1] is not None else None,
            file_id=int(r[2]) if r[2] is not None else None,
            reason=str(r[3]),
            enqueued_at=str(r[4]),
            processed_at=str(r[5]) if r[5] is not None else None,
        )
        for r in rows
    ]


def mark_invalidations_processed(
    engine: Engine, queue_ids: Iterable[int]
) -> int:
    """指定キュー ID 群を処理済 (processed_at = now) に更新する。"""
    ids = [int(q) for q in queue_ids]
    if not ids:
        return 0
    placeholders = ",".join(f":id{i}" for i in range(len(ids)))
    sql_expanded = text(
        f"UPDATE acl_invalidation_queue SET processed_at = CURRENT_TIMESTAMP "  # noqa: S608
        f"WHERE queue_id IN ({placeholders}) AND processed_at IS NULL"
    )
    params = {f"id{i}": q for i, q in enumerate(ids)}
    with engine.begin() as conn:
        result = conn.execute(sql_expanded, params)
    return int(result.rowcount or 0)


def count_pending_invalidations(engine: Engine) -> int:
    """未処理キューの件数を返す (監視用)。"""
    sql = text(
        "SELECT COUNT(*) FROM acl_invalidation_queue WHERE processed_at IS NULL"
    )
    with engine.connect() as conn:
        row = conn.execute(sql).fetchone()
    return int(row[0]) if row is not None else 0
