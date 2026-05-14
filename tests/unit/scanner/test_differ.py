"""differ.diff_against_db のユニットテスト (T06 Phase 1)。

in-memory SQLite ではなく ``FileRecord`` を直接組み立てて高速検証する
(SQLAlchemy + Alembic を経由する end-to-end は test_scanner_service に集約)。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from feature_locator.db.raw.files_repo import FileRecord
from feature_locator.scanner.crawler import CrawledFile
from feature_locator.scanner.differ import diff_against_db


def _make_crawled(
    tmp_path: Path,
    name: str,
    content: bytes,
    mtime_iso: str,
) -> CrawledFile:
    """テスト用の実ファイル + CrawledFile を作る。"""
    p = tmp_path / name
    p.write_bytes(content)
    return CrawledFile(
        source_path=str(p),
        root_label="test",
        folder_path=str(tmp_path),
        file_name=name,
        extension=p.suffix.lower(),
        size_bytes=len(content),
        modified_at=mtime_iso,
    )


def _make_record(crawled: CrawledFile, sha256: str | None) -> FileRecord:
    """対応する既存 DB レコードを作る。"""
    return FileRecord(
        file_id=1,
        source_path=crawled.source_path,
        folder_id=1,
        file_name=crawled.file_name,
        extension=crawled.extension,
        size_bytes=crawled.size_bytes,
        modified_at=crawled.modified_at,
        sha256=sha256,
        status="active",
    )


def test_unchanged_when_size_and_mtime_match(tmp_path: Path) -> None:
    """size + mtime が一致するレコードは unchanged 分類。"""
    cf = _make_crawled(tmp_path, "a.md", b"abc", "2026-05-14T00:00:00+00:00")
    prev = _make_record(cf, sha256=hashlib.sha256(b"abc").hexdigest())

    diff = diff_against_db([cf], [prev])
    assert len(diff.unchanged) == 1
    assert len(diff.modified) == 0
    assert len(diff.added) == 0
    assert len(diff.deleted) == 0


def test_added_when_no_previous(tmp_path: Path) -> None:
    """既存レコードに無いものは added 分類。"""
    cf = _make_crawled(tmp_path, "new.md", b"new", "2026-05-14T00:00:00+00:00")
    diff = diff_against_db([cf], [])
    assert len(diff.added) == 1
    assert diff.added[0].new_sha256 == hashlib.sha256(b"new").hexdigest()


def test_modified_when_size_changes(tmp_path: Path) -> None:
    """size が変わると modified 分類で sha256 が更新される。"""
    cf = _make_crawled(tmp_path, "b.md", b"updated-content", "2026-05-14T00:00:00+00:00")
    prev = FileRecord(
        file_id=2,
        source_path=cf.source_path,
        folder_id=1,
        file_name="b.md",
        extension=".md",
        size_bytes=3,  # 旧サイズ
        modified_at="2026-05-13T00:00:00+00:00",
        sha256=hashlib.sha256(b"old").hexdigest(),
        status="active",
    )
    diff = diff_against_db([cf], [prev])
    assert len(diff.modified) == 1
    assert diff.modified[0].new_sha256 == hashlib.sha256(b"updated-content").hexdigest()
    assert diff.modified[0].old_sha256 == prev.sha256


def test_deleted_when_path_missing_in_crawl(tmp_path: Path) -> None:
    """クロール結果に無い既存レコードは deleted 分類。"""
    cf = _make_crawled(tmp_path, "kept.md", b"kept", "2026-05-14T00:00:00+00:00")
    prev_kept = _make_record(cf, sha256=hashlib.sha256(b"kept").hexdigest())
    prev_gone = FileRecord(
        file_id=99,
        source_path=str(tmp_path / "gone.md"),
        folder_id=1,
        file_name="gone.md",
        extension=".md",
        size_bytes=3,
        modified_at="2026-05-01T00:00:00+00:00",
        sha256="deadbeef",
        status="active",
    )
    diff = diff_against_db([cf], [prev_kept, prev_gone])
    assert len(diff.unchanged) == 1
    assert len(diff.deleted) == 1
    assert diff.deleted[0].previous is not None
    assert diff.deleted[0].previous.source_path == prev_gone.source_path


def test_touch_only_keeps_unchanged_when_sha256_same(tmp_path: Path) -> None:
    """mtime だけ変わったが sha256 が同じ場合は unchanged 分類 (touch のみ)。"""
    cf = _make_crawled(tmp_path, "t.md", b"same-content", "2026-05-14T12:00:00+00:00")
    prev = FileRecord(
        file_id=3,
        source_path=cf.source_path,
        folder_id=1,
        file_name="t.md",
        extension=".md",
        size_bytes=cf.size_bytes,  # サイズ同じ
        modified_at="2026-05-13T00:00:00+00:00",  # mtime 違う
        sha256=hashlib.sha256(b"same-content").hexdigest(),  # 中身同じ
        status="active",
    )
    diff = diff_against_db([cf], [prev])
    assert len(diff.unchanged) == 1
    assert len(diff.modified) == 0


def test_to_change_records_yields_expected(tmp_path: Path) -> None:
    """ScanDiff.to_change_records が 3 種を正しく出すこと。"""
    cf_added = _make_crawled(tmp_path, "a.md", b"A", "2026-05-14T00:00:00+00:00")
    cf_modified = _make_crawled(tmp_path, "m.md", b"M-new", "2026-05-14T00:00:00+00:00")
    prev_modified = FileRecord(
        file_id=10,
        source_path=cf_modified.source_path,
        folder_id=1,
        file_name="m.md",
        extension=".md",
        size_bytes=1,
        modified_at="2026-05-01T00:00:00+00:00",
        sha256=hashlib.sha256(b"old").hexdigest(),
        status="active",
    )
    prev_deleted = FileRecord(
        file_id=11,
        source_path=str(tmp_path / "d.md"),
        folder_id=1,
        file_name="d.md",
        extension=".md",
        size_bytes=1,
        modified_at="2026-05-01T00:00:00+00:00",
        sha256=hashlib.sha256(b"D").hexdigest(),
        status="active",
    )
    diff = diff_against_db([cf_added, cf_modified], [prev_modified, prev_deleted])
    records = diff.to_change_records()
    types = sorted(r.change_type for r in records)
    assert types == ["added", "deleted", "modified"]


@pytest.mark.parametrize("compute_hashes", [True, False])
def test_compute_hashes_flag_controls_sha256(tmp_path: Path, compute_hashes: bool) -> None:
    """compute_hashes=False ではハッシュ計算がスキップされること。"""
    cf = _make_crawled(tmp_path, "h.md", b"H", "2026-05-14T00:00:00+00:00")
    diff = diff_against_db([cf], [], compute_hashes=compute_hashes)
    assert len(diff.added) == 1
    if compute_hashes:
        assert diff.added[0].new_sha256 == hashlib.sha256(b"H").hexdigest()
    else:
        assert diff.added[0].new_sha256 is None
