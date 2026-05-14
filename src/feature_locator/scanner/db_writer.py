"""Scanner → DB 永続化ヘルパ (T06 Phase 1)。

``application.scanner_service`` から ``db.raw`` を直接 import すると
``.importlinter`` 契約に違反する (application → db.raw 禁止) ため、
本モジュールが間接層となり ``scanner`` 配下から ``db.raw`` を呼び出す。

責務:
- ``fetch_existing``: 差分検知用に既存レコードを取得。
- ``persist_scan_diff``: 差分を ``files`` / ``change_log`` に反映。

トランザクション境界は ``files_repo.bulk_upsert`` / ``mark_deleted`` /
``change_log_repo.bulk_insert`` がそれぞれ自身で ``engine.begin()``
する設計 (個別 commit、失敗時は当該操作のみロールバック)。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence

from sqlalchemy.engine import Engine

from feature_locator.config import TargetRoot
from feature_locator.db.raw import change_log_repo, files_repo
from feature_locator.scanner.differ import ScanDiff

logger = logging.getLogger(__name__)


def fetch_existing(engine: Engine, root_paths: Iterable[str]) -> list[files_repo.FileRecord]:
    """指定 root 配下の既存 active レコードを取得する。

    Args:
        engine: SQLAlchemy ``Engine``。
        root_paths: target_roots の絶対パス列。

    Returns:
        ``FileRecord`` 列。
    """
    return files_repo.list_active_under_roots(engine, list(root_paths))


def fetch_pending_conversion(
    engine: Engine, *, limit: int | None = None
) -> list[files_repo.FileRecord]:
    """conversion_status が pending / failed_retryable の active ファイルを返す。

    T08 Phase 2: ConverterService が ``application`` 層から直接 ``db.raw``
    を import できないため、scanner 経由のヘルパとして提供する。
    """
    return files_repo.get_files_pending_conversion(engine, limit=limit)


def persist_conversion_results(
    engine: Engine, updates: Sequence[files_repo.ConversionUpdate]
) -> int:
    """変換結果を ``files`` に一括反映する (T08 Phase 2)。"""
    return files_repo.bulk_update_conversion_results(engine, updates)


def make_conversion_update(
    file_id: int,
    *,
    converted_path: str | None,
    conversion_status: str,
    conversion_error: str | None = None,
) -> files_repo.ConversionUpdate:
    """``ConversionUpdate`` のファクトリ。

    ``application`` 層が ``db.raw.files_repo`` を直接 import せずに済むよう
    薄いラッパとして提供する。
    """
    return files_repo.ConversionUpdate(
        file_id=file_id,
        converted_path=converted_path,
        conversion_status=conversion_status,
        conversion_error=conversion_error,
    )


# ---------------------------------------------------------------------------
# T09 Phase 3 機能抽出向け追記 (既存 API は変更しない)
# ---------------------------------------------------------------------------


def fetch_pending_extraction(engine: Engine) -> list[files_repo.FileRecord]:
    """機能抽出待ちファイル列 (body NULL の success) を返す。

    T09 Phase 3: ExtractorService が ``application`` 層から直接 ``db.raw``
    を import できないため、scanner 経由のヘルパとして提供する。
    """
    return files_repo.get_files_pending_extraction(engine)


def persist_classification(
    engine: Engine,
    file_id: int,
    *,
    category: str | None,
    classifier_version: int = 1,
) -> int:
    """``files.classifier_category`` のみ更新する (T09 Phase 3)。"""
    return files_repo.bulk_update_file_body(
        engine,
        [
            files_repo.FileBodyUpdate(
                file_id=file_id,
                body="",
                classifier_category=category,
                classifier_version=classifier_version,
            )
        ],
    )


def make_body_update(
    file_id: int,
    *,
    body: str,
    classifier_category: str | None,
    classifier_version: int = 1,
) -> files_repo.FileBodyUpdate:
    """``FileBodyUpdate`` のファクトリ (application 層が raw を触らないため)。"""
    return files_repo.FileBodyUpdate(
        file_id=file_id,
        body=body,
        classifier_category=classifier_category,
        classifier_version=classifier_version,
    )


def _to_upserts(diff: ScanDiff) -> list[files_repo.FileUpsert]:
    """``ScanDiff`` から ``files`` 上書き対象を抽出する。"""
    out: list[files_repo.FileUpsert] = []
    for entry in (*diff.added, *diff.modified):
        if entry.crawled is None:
            continue
        cf = entry.crawled
        out.append(
            files_repo.FileUpsert(
                source_path=cf.source_path,
                folder_path=cf.folder_path,
                file_name=cf.file_name,
                extension=cf.extension,
                size_bytes=cf.size_bytes,
                modified_at=cf.modified_at,
                sha256=entry.new_sha256,
            )
        )
    return out


def persist_scan_diff(
    engine: Engine,
    diff: ScanDiff,
    *,
    run_id: str,
    target_roots: Sequence[TargetRoot],
) -> dict[str, int]:
    """差分を ``files`` / ``change_log`` に反映する。

    Args:
        engine: SQLAlchemy ``Engine``。
        diff: ``differ.diff_against_db`` の結果。
        run_id: スキャン run の識別子。
        target_roots: フォルダ作成時の label 解決に使う。

    Returns:
        ``{"upserted_files": n, "deleted_files": m, "change_log_rows": k}``。
    """
    # root_label 解決: 最初の root の label を folders.label の既定とする
    # (個別フォルダの正確な label は別途バックフィルする想定)。
    label = target_roots[0].label if target_roots else None

    # 1. files upsert
    upserts = _to_upserts(diff)
    upsert_stats = files_repo.bulk_upsert(engine, upserts, root_label=label)

    # 2. mark_deleted
    deleted_paths = [
        e.previous.source_path for e in diff.deleted if e.previous is not None
    ]
    deleted_count = files_repo.mark_deleted(engine, deleted_paths)

    # 3. change_log
    records = diff.to_change_records()
    inserted = change_log_repo.bulk_insert(engine, run_id, records)

    logger.info(
        "persist_scan_diff done",
        extra={
            "run_id": run_id,
            "upserted_files": upsert_stats.get("inserted", 0)
            + upsert_stats.get("updated", 0),
            "deleted_files": deleted_count,
            "change_log_rows": inserted,
        },
    )
    return {
        "upserted_files": upsert_stats.get("inserted", 0) + upsert_stats.get("updated", 0),
        "deleted_files": deleted_count,
        "change_log_rows": inserted,
    }
