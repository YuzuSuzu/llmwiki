"""DB との差分検知 (T06 Phase 1)。

戦略 (FD §4.1):
1. ``files`` テーブルから既存レコードを ``source_path`` で索引化。
2. クローラから得た ``CrawledFile`` と ``mtime`` + ``size`` を高速比較。
3. 一致しない場合のみ sha256 計算 (4MB チャンク)。
4. 旧 sha256 != 新 sha256 で ``modified`` 確定。

集計結果 ``ScanDiff`` には added / modified / unchanged / deleted のリストと
すぐ change_log へ INSERT できる ``ChangeRecord`` 列を含む。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from feature_locator.db.raw.change_log_repo import ChangeRecord
from feature_locator.db.raw.files_repo import FileRecord
from feature_locator.scanner.crawler import CrawledFile
from feature_locator.scanner.hashing import hash_file_with_retry
from feature_locator.scanner.staging import StagingArea, needs_staging

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DiffEntry:
    """1 ファイルの差分。"""

    crawled: CrawledFile | None
    previous: FileRecord | None
    change_type: str  # added/modified/unchanged/deleted
    new_sha256: str | None = None
    old_sha256: str | None = None


@dataclass
class ScanDiff:
    """差分検知の集計結果。"""

    added: list[DiffEntry] = field(default_factory=list)
    modified: list[DiffEntry] = field(default_factory=list)
    unchanged: list[DiffEntry] = field(default_factory=list)
    deleted: list[DiffEntry] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)

    @property
    def total_changes(self) -> int:
        """変更ありの合計件数。"""
        return len(self.added) + len(self.modified) + len(self.deleted)

    def to_change_records(self) -> list[ChangeRecord]:
        """``change_log`` 挿入用の ``ChangeRecord`` 列に変換する。"""
        out: list[ChangeRecord] = []
        for e in self.added:
            assert e.crawled is not None
            out.append(
                ChangeRecord(
                    source_path=e.crawled.source_path,
                    change_type="added",
                    new_sha256=e.new_sha256,
                )
            )
        for e in self.modified:
            assert e.crawled is not None
            out.append(
                ChangeRecord(
                    source_path=e.crawled.source_path,
                    change_type="modified",
                    old_sha256=e.old_sha256,
                    new_sha256=e.new_sha256,
                )
            )
        for e in self.deleted:
            assert e.previous is not None
            out.append(
                ChangeRecord(
                    source_path=e.previous.source_path,
                    change_type="deleted",
                    old_sha256=e.old_sha256,
                )
            )
        return out


def _quick_unchanged(crawled: CrawledFile, prev: FileRecord) -> bool:
    """mtime + size の高速比較で「変更なし候補」を判定する。

    Args:
        crawled: クローラの最新メタデータ。
        prev: DB の既存レコード。

    Returns:
        ``size_bytes`` と ``modified_at`` が一致するなら True。
    """
    if prev.size_bytes is None or prev.modified_at is None:
        return False
    if int(prev.size_bytes) != int(crawled.size_bytes):
        return False
    return str(prev.modified_at) == str(crawled.modified_at)


def diff_against_db(
    crawled_files: Iterable[CrawledFile],
    existing_records: Iterable[FileRecord],
    *,
    staging: StagingArea | None = None,
    compute_hashes: bool = True,
) -> ScanDiff:
    """クローラ結果と DB 既存レコードを突き合わせて差分を算出する。

    Args:
        crawled_files: ``crawler.crawl_*`` の出力。
        existing_records: ``files_repo.list_active_under_roots`` の出力等。
        staging: Office 系のロック回避用 staging。``None`` ならハッシュ計算で
            ``PermissionError`` が出た時にエラーを記録してスキップ。
        compute_hashes: False の場合は新規 / 変更でも sha256 を計算しない
            (テスト時の高速化向け)。

    Returns:
        ``ScanDiff``: added / modified / unchanged / deleted の分類結果。
    """
    diff = ScanDiff()
    prev_map: dict[str, FileRecord] = {r.source_path: r for r in existing_records}
    seen: set[str] = set()

    for cf in crawled_files:
        seen.add(cf.source_path)
        prev = prev_map.get(cf.source_path)

        if prev is None:
            new_sha = _safe_hash(cf, staging) if compute_hashes else None
            if compute_hashes and new_sha is None:
                diff.errors.append({"path": cf.source_path, "phase": "hash_added"})
                continue
            diff.added.append(
                DiffEntry(crawled=cf, previous=None, change_type="added", new_sha256=new_sha)
            )
            continue

        if _quick_unchanged(cf, prev):
            diff.unchanged.append(
                DiffEntry(
                    crawled=cf,
                    previous=prev,
                    change_type="unchanged",
                    old_sha256=prev.sha256,
                    new_sha256=prev.sha256,
                )
            )
            continue

        # mtime/size が違うので sha256 で精査
        new_sha = _safe_hash(cf, staging) if compute_hashes else None
        if compute_hashes and new_sha is None:
            diff.errors.append({"path": cf.source_path, "phase": "hash_modified"})
            continue

        if compute_hashes and prev.sha256 is not None and new_sha == prev.sha256:
            # mtime だけ更新されていた (touch 等) → 実質変更なし
            diff.unchanged.append(
                DiffEntry(
                    crawled=cf,
                    previous=prev,
                    change_type="unchanged",
                    old_sha256=prev.sha256,
                    new_sha256=new_sha,
                )
            )
        else:
            diff.modified.append(
                DiffEntry(
                    crawled=cf,
                    previous=prev,
                    change_type="modified",
                    old_sha256=prev.sha256,
                    new_sha256=new_sha,
                )
            )

    # DB にあったが crawl で見つからなかった = deleted
    for path, prev in prev_map.items():
        if path in seen:
            continue
        diff.deleted.append(
            DiffEntry(
                crawled=None, previous=prev, change_type="deleted", old_sha256=prev.sha256
            )
        )

    logger.info(
        "diff_against_db done",
        extra={
            "added": len(diff.added),
            "modified": len(diff.modified),
            "unchanged": len(diff.unchanged),
            "deleted": len(diff.deleted),
            "errors": len(diff.errors),
        },
    )
    return diff


def _safe_hash(cf: CrawledFile, staging: StagingArea | None) -> str | None:
    """sha256 計算 + 失敗時のフォールバック。

    Office 系で ``PermissionError`` が出た場合は staging を経由して再試行する。
    最終的に失敗した場合は警告ログを残して ``None`` を返す。
    """
    copier = staging if (staging is not None and needs_staging(cf.source_path)) else None
    try:
        sha, _ = hash_file_with_retry(cf.source_path, staging_copier=copier)
        return sha
    except (OSError, PermissionError) as exc:
        logger.warning(
            "_safe_hash: failed",
            extra={"path": cf.source_path, "error": str(exc)},
        )
        return None
