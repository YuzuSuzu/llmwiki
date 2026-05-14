"""``files`` / ``folders`` テーブルの低レベル CRUD (T06 Phase 1)。

SQLAlchemy Core (text + bindparam) で生 SQL を実行する。
api / application 層からの直接 import は ``.importlinter`` で禁止 (NFR-M-10)。
``scanner`` モジュール経由でのみ呼び出すこと。

参照:
- 02_functional_design.md v0.4 §3.1 files テーブル
- 04_architecture.md v0.4 §10 ERD
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FileRecord:
    """``files`` テーブル 1 行の読み出しビュー。"""

    file_id: int
    source_path: str
    folder_id: int
    file_name: str
    extension: str
    size_bytes: int | None
    modified_at: str | None
    sha256: str | None
    status: str
    converted_path: str | None = None
    conversion_status: str = "pending"
    conversion_error: str | None = None


@dataclass(frozen=True)
class ConversionUpdate:
    """1 件分の conversion 結果更新入力 (T08 Phase 2)。"""

    file_id: int
    converted_path: str | None
    conversion_status: str
    conversion_error: str | None = None


@dataclass(frozen=True)
class FileUpsert:
    """bulk_upsert に渡す 1 件分の入力。"""

    source_path: str
    folder_path: str
    file_name: str
    extension: str
    size_bytes: int
    modified_at: str
    sha256: str | None = None
    converted_path: str | None = None


def _get_or_create_folder(conn: Connection, folder_path: str, label: str | None) -> int:
    """``folders`` テーブルから folder_id を取得 (なければ作成)。

    Args:
        conn: 進行中のトランザクション接続。
        folder_path: フォルダ絶対パス。
        label: ``target_root.label`` (新規作成時のみ反映)。

    Returns:
        ``folder_id``。
    """
    row = conn.execute(
        text("SELECT folder_id FROM folders WHERE folder_path = :path"),
        {"path": folder_path},
    ).fetchone()
    if row is not None:
        return int(row[0])
    result = conn.execute(
        text(
            "INSERT INTO folders (folder_path, label) VALUES (:path, :label) "
            "RETURNING folder_id"
        ),
        {"path": folder_path, "label": label},
    )
    new_id = result.scalar_one()
    return int(new_id)


def bulk_upsert(
    engine: Engine,
    records: Sequence[FileUpsert],
    *,
    root_label: str | None = None,
) -> dict[str, int]:
    """``files`` テーブルへの bulk upsert。

    既存レコード (``source_path`` UNIQUE) があれば
    ``size_bytes`` / ``modified_at`` / ``sha256`` / ``converted_path``
    / ``status='active'`` を更新する。

    Args:
        engine: SQLAlchemy ``Engine``。
        records: upsert 対象。
        root_label: 新規フォルダ作成時に付与する label。

    Returns:
        ``{"inserted": n, "updated": m, "folders_created": k}`` の統計。
    """
    if not records:
        return {"inserted": 0, "updated": 0, "folders_created": 0}

    inserted = 0
    updated = 0
    folders_seen: set[str] = set()
    folder_cache: dict[str, int] = {}

    upsert_sql = text(
        """
        INSERT INTO files (
            source_path, folder_id, file_name, extension,
            size_bytes, modified_at, sha256, converted_path, status, updated_at
        ) VALUES (
            :source_path, :folder_id, :file_name, :extension,
            :size_bytes, :modified_at, :sha256, :converted_path, 'active', CURRENT_TIMESTAMP
        )
        ON CONFLICT(source_path) DO UPDATE SET
            size_bytes = excluded.size_bytes,
            modified_at = excluded.modified_at,
            sha256 = COALESCE(excluded.sha256, files.sha256),
            converted_path = COALESCE(excluded.converted_path, files.converted_path),
            status = 'active',
            updated_at = CURRENT_TIMESTAMP
        """
    )

    with engine.begin() as conn:
        for rec in records:
            folder_id = folder_cache.get(rec.folder_path)
            if folder_id is None:
                before = conn.execute(
                    text("SELECT 1 FROM folders WHERE folder_path = :p"),
                    {"p": rec.folder_path},
                ).fetchone()
                folder_id = _get_or_create_folder(conn, rec.folder_path, root_label)
                folder_cache[rec.folder_path] = folder_id
                if before is None:
                    folders_seen.add(rec.folder_path)

            existed = conn.execute(
                text("SELECT 1 FROM files WHERE source_path = :p"),
                {"p": rec.source_path},
            ).fetchone()
            conn.execute(
                upsert_sql,
                {
                    "source_path": rec.source_path,
                    "folder_id": folder_id,
                    "file_name": rec.file_name,
                    "extension": rec.extension,
                    "size_bytes": rec.size_bytes,
                    "modified_at": rec.modified_at,
                    "sha256": rec.sha256,
                    "converted_path": rec.converted_path,
                },
            )
            if existed is None:
                inserted += 1
            else:
                updated += 1

    return {
        "inserted": inserted,
        "updated": updated,
        "folders_created": len(folders_seen),
    }


def mark_deleted(engine: Engine, source_paths: Iterable[str]) -> int:
    """``status='deleted'`` で論理削除する。

    Args:
        engine: SQLAlchemy ``Engine``。
        source_paths: 削除フラグを立てるパス列。

    Returns:
        更新行数。
    """
    paths = [p for p in source_paths if p]
    if not paths:
        return 0
    affected = 0
    with engine.begin() as conn:
        for path in paths:
            res = conn.execute(
                text(
                    "UPDATE files SET status = 'deleted', updated_at = CURRENT_TIMESTAMP "
                    "WHERE source_path = :p AND status != 'deleted'"
                ),
                {"p": path},
            )
            affected += res.rowcount or 0
    return affected


def list_by_folder(engine: Engine, folder_path: str) -> list[FileRecord]:
    """フォルダパス配下の既存ファイル一覧を取得 (差分検知用)。

    Args:
        engine: SQLAlchemy ``Engine``。
        folder_path: 検索対象のフォルダパス。

    Returns:
        ``status='active'`` の ``FileRecord`` 列。
    """
    sql = text(
        """
        SELECT f.file_id, f.source_path, f.folder_id, f.file_name, f.extension,
               f.size_bytes, f.modified_at, f.sha256, f.status, f.converted_path,
               f.conversion_status, f.conversion_error
        FROM files f
        JOIN folders fo ON fo.folder_id = f.folder_id
        WHERE fo.folder_path = :p AND f.status = 'active'
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"p": folder_path}).fetchall()
    return [_row_to_record(r) for r in rows]


def list_active_under_roots(engine: Engine, root_paths: Iterable[str]) -> list[FileRecord]:
    """指定 root 配下の active ファイル全件を取得する (削除検知用)。

    Args:
        engine: SQLAlchemy ``Engine``。
        root_paths: target_roots の絶対パス列。

    Returns:
        ``status='active'`` の ``FileRecord`` 列 (どの root にも属さないものは除外)。

    Notes:
        Windows と POSIX で path separator が異なるため、LIKE 比較は
        ``REPLACE(source_path, '\\', '/')`` で正規化したうえでマッチさせる。
    """
    # 比較用に root を / 区切りに正規化 (末尾の区切りは取り除いてから %)
    roots = []
    for r in root_paths:
        if not r:
            continue
        normalized = r.replace("\\", "/").rstrip("/")
        if normalized:
            roots.append(normalized)
    if not roots:
        return []

    # NOTE: 動的に生成しているのは ":p0 OR :p1 ..." の placeholder のみで、
    #       ユーザ入力は params 経由で bind される (S608 は false positive)。
    clauses = " OR ".join(
        f"REPLACE(f.source_path, '\\', '/') LIKE :p{i}" for i in range(len(roots))
    )
    where_clause = f"WHERE f.status = 'active' AND ({clauses})"
    query = (
        "SELECT f.file_id, f.source_path, f.folder_id, f.file_name, f.extension, "
        "f.size_bytes, f.modified_at, f.sha256, f.status, f.converted_path, "
        "f.conversion_status, f.conversion_error "
        "FROM files f " + where_clause
    )
    sql = text(query)
    params = {f"p{i}": f"{r}%" for i, r in enumerate(roots)}
    with engine.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_record(r) for r in rows]


def _row_to_record(r: Any) -> FileRecord:
    """SELECT 結果 1 行を ``FileRecord`` に変換するヘルパ。"""
    return FileRecord(
        file_id=int(r[0]),
        source_path=str(r[1]),
        folder_id=int(r[2]),
        file_name=str(r[3]),
        extension=str(r[4]),
        size_bytes=int(r[5]) if r[5] is not None else None,
        modified_at=str(r[6]) if r[6] is not None else None,
        sha256=str(r[7]) if r[7] is not None else None,
        status=str(r[8]),
        converted_path=str(r[9]) if r[9] is not None else None,
        conversion_status=str(r[10]) if r[10] is not None else "pending",
        conversion_error=str(r[11]) if r[11] is not None else None,
    )


#: ``conversion_status`` で許可される値 (T08 Phase 2)。
CONVERSION_STATUSES: frozenset[str] = frozenset(
    {"pending", "success", "failed", "failed_retryable", "too_large", "unsupported"}
)

#: ``run_once`` 起動時に「再試行対象」とみなすステータス。
PENDING_CONVERSION_STATUSES: frozenset[str] = frozenset(
    {"pending", "failed_retryable"}
)


def get_files_pending_conversion(
    engine: Engine, *, limit: int | None = None
) -> list[FileRecord]:
    """変換待ち / 再試行対象の active ファイル一覧を取得する (T08)。

    Args:
        engine: SQLAlchemy ``Engine``。
        limit: 取得上限 (None で無制限)。

    Returns:
        ``conversion_status`` が ``pending`` / ``failed_retryable`` で
        ``status='active'`` の ``FileRecord`` 列。
    """
    # NOTE: ``IN`` 句の値は ``PENDING_CONVERSION_STATUSES`` を bindparam で展開し、
    #       SQL リテラルとの二重メンテを避ける (Minor-2 解消)。
    base_sql = (
        "SELECT f.file_id, f.source_path, f.folder_id, f.file_name, f.extension, "
        "f.size_bytes, f.modified_at, f.sha256, f.status, f.converted_path, "
        "f.conversion_status, f.conversion_error "
        "FROM files f "
        "WHERE f.status = 'active' "
        "AND f.conversion_status IN :statuses "
        "ORDER BY f.file_id"
    )
    params: dict[str, Any] = {"statuses": tuple(sorted(PENDING_CONVERSION_STATUSES))}
    # LIMIT もバインドパラメータ化 (Major-1: f-string 連結禁止)。
    if limit is not None and int(limit) > 0:
        base_sql += " LIMIT :limit"
        params["limit"] = int(limit)
    stmt = text(base_sql).bindparams(bindparam("statuses", expanding=True))
    with engine.connect() as conn:
        rows = conn.execute(stmt, params).fetchall()
    return [_row_to_record(r) for r in rows]


def update_conversion_result(
    engine: Engine,
    file_id: int,
    *,
    converted_path: str | None,
    conversion_status: str,
    conversion_error: str | None = None,
) -> int:
    """1 ファイル分の変換結果を ``files`` に反映する。

    Args:
        engine: SQLAlchemy ``Engine``。
        file_id: 対象 file_id。
        converted_path: 変換後 ``.md`` パス。失敗時は ``None``。
        conversion_status: ``CONVERSION_STATUSES`` のいずれか。
        conversion_error: ``ConversionErrorKind`` 等の文字列。

    Returns:
        更新行数 (0 or 1)。

    Raises:
        ValueError: 不正な ``conversion_status``。
    """
    if conversion_status not in CONVERSION_STATUSES:
        raise ValueError(
            f"invalid conversion_status: {conversion_status!r} "
            f"(allowed: {sorted(CONVERSION_STATUSES)})"
        )
    sql = text(
        """
        UPDATE files
           SET converted_path = :converted_path,
               conversion_status = :conversion_status,
               conversion_error = :conversion_error,
               updated_at = CURRENT_TIMESTAMP
         WHERE file_id = :file_id
        """
    )
    with engine.begin() as conn:
        res = conn.execute(
            sql,
            {
                "converted_path": converted_path,
                "conversion_status": conversion_status,
                "conversion_error": conversion_error,
                "file_id": int(file_id),
            },
        )
    return int(res.rowcount or 0)


@dataclass(frozen=True)
class FileBodyUpdate:
    """``files.body`` + ``classifier_category`` の 1 件分更新 DTO (T09 Phase 3)。

    FTS5 raw_fts は ``raw_fts_after_update_content`` トリガにより自動同期される。
    """

    file_id: int
    body: str
    classifier_category: str | None = None
    classifier_version: int = 1


def get_files_pending_extraction(
    engine: Engine, *, limit: int | None = None
) -> list[FileRecord]:
    """機能抽出待ちファイル列を返す (T09 Phase 3)。

    条件: ``status='active'`` AND ``conversion_status='success'`` AND ``body IS NULL``。
    """
    base_sql = (
        "SELECT f.file_id, f.source_path, f.folder_id, f.file_name, f.extension, "
        "f.size_bytes, f.modified_at, f.sha256, f.status, f.converted_path, "
        "f.conversion_status, f.conversion_error "
        "FROM files f "
        "WHERE f.status = 'active' "
        "AND f.conversion_status = 'success' "
        "AND f.body IS NULL "
        "ORDER BY f.file_id"
    )
    if limit is not None and int(limit) > 0:
        base_sql += f" LIMIT {int(limit)}"
    with engine.connect() as conn:
        rows = conn.execute(text(base_sql)).fetchall()
    return [_row_to_record(r) for r in rows]


def get_folder_path_for_file(engine: Engine, file_id: int) -> str | None:
    """指定 file_id の folder_path を返す (mention 集計用)。"""
    sql = text(
        "SELECT fo.folder_path FROM files f "
        "JOIN folders fo ON fo.folder_id = f.folder_id "
        "WHERE f.file_id = :fid"
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"fid": int(file_id)}).fetchone()
    return str(row[0]) if row is not None else None


def bulk_update_file_body(
    engine: Engine, updates: Sequence[FileBodyUpdate]
) -> int:
    """``files.body`` + ``classifier_category`` を一括更新する (T09 Phase 3)。

    raw_fts は ``raw_fts_after_update_content`` トリガで同期される。

    Returns:
        実際に更新された行数。
    """
    if not updates:
        return 0
    sql = text(
        """
        UPDATE files
           SET body = :body,
               classifier_category = :cat,
               classifier_version = :ver,
               updated_at = CURRENT_TIMESTAMP
         WHERE file_id = :file_id
        """
    )
    affected = 0
    with engine.begin() as conn:
        for u in updates:
            res = conn.execute(
                sql,
                {
                    "body": u.body,
                    "cat": u.classifier_category,
                    "ver": int(u.classifier_version),
                    "file_id": int(u.file_id),
                },
            )
            affected += int(res.rowcount or 0)
    return affected


def count_active_files_with_body(engine: Engine) -> int:
    """``body`` が NULL でない active ファイル数を返す (raw_fts 整合性検査用)。"""
    sql = text(
        "SELECT COUNT(*) FROM files "
        "WHERE status = 'active' AND body IS NOT NULL AND body != ''"
    )
    with engine.connect() as conn:
        row = conn.execute(sql).fetchone()
    return int(row[0]) if row is not None else 0


def count_raw_fts_rows(engine: Engine) -> int:
    """``raw_fts`` の行数を返す (整合性検査用、空 content 含む)。"""
    sql = text("SELECT COUNT(*) FROM raw_fts WHERE content != ''")
    with engine.connect() as conn:
        row = conn.execute(sql).fetchone()
    return int(row[0]) if row is not None else 0


def bulk_update_conversion_results(
    engine: Engine, updates: Sequence[ConversionUpdate]
) -> int:
    """複数の変換結果を 1 トランザクションで反映する (busy_timeout 短縮目的)。

    Args:
        engine: SQLAlchemy ``Engine``。
        updates: 更新エントリ列。

    Returns:
        実際に更新された行数の合計。

    Raises:
        ValueError: 不正な ``conversion_status`` が含まれる。
    """
    if not updates:
        return 0
    for u in updates:
        if u.conversion_status not in CONVERSION_STATUSES:
            raise ValueError(
                f"invalid conversion_status: {u.conversion_status!r} "
                f"(allowed: {sorted(CONVERSION_STATUSES)})"
            )

    sql = text(
        """
        UPDATE files
           SET converted_path = :converted_path,
               conversion_status = :conversion_status,
               conversion_error = :conversion_error,
               updated_at = CURRENT_TIMESTAMP
         WHERE file_id = :file_id
        """
    )
    affected = 0
    with engine.begin() as conn:
        for u in updates:
            res = conn.execute(
                sql,
                {
                    "converted_path": u.converted_path,
                    "conversion_status": u.conversion_status,
                    "conversion_error": u.conversion_error,
                    "file_id": int(u.file_id),
                },
            )
            affected += int(res.rowcount or 0)
    return affected
