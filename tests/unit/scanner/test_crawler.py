"""crawler.crawl_root のユニットテスト (T06 Phase 1)。

ダミーディレクトリ (tmp_path) を生成して walk 結果を検証する。
外部依存なし、30 秒以内に完走。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.scanner.crawler import crawl_root


@pytest.fixture()
def sample_tree(tmp_path: Path) -> Path:
    """テスト用ディレクトリツリーを構築する。

    layout:
        root/
            docs/design/Akari_kinou_sekkei.md
            docs/requirements/Akari_kinou_youken.md
            test/Akari_test.md
            .git/  ... 除外対象
            node_modules/ ... 除外対象
            notes/memo.txt
            ignored.bin   ... include_extensions 外
    """
    root = tmp_path / "tree"
    (root / "docs" / "design").mkdir(parents=True)
    (root / "docs" / "requirements").mkdir(parents=True)
    (root / "test").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "node_modules").mkdir()
    (root / "notes").mkdir()

    (root / "docs" / "design" / "Akari_kinou_sekkei.md").write_text("design", encoding="utf-8")
    (root / "docs" / "requirements" / "Akari_kinou_youken.md").write_text(
        "youken", encoding="utf-8"
    )
    (root / "test" / "Akari_test.md").write_text("test", encoding="utf-8")
    (root / "notes" / "memo.txt").write_text("memo", encoding="utf-8")
    (root / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    (root / "node_modules" / "skip.md").write_text("skip", encoding="utf-8")
    (root / "ignored.bin").write_bytes(b"\x00\x01")
    return root


def test_crawl_includes_only_matching_extensions(sample_tree: Path) -> None:
    """include_extensions に合致するファイルのみ返ること。"""
    out = list(
        crawl_root(
            str(sample_tree),
            "test-root",
            include_extensions=[".md", ".txt"],
            exclude_dirs=[".git", "node_modules"],
        )
    )
    paths = sorted(c.source_path for c in out)
    # 4 ファイル (design / requirements / test / notes/memo.txt) のみ
    assert len(out) == 4, f"expected 4 files, got {len(out)}: {paths}"
    assert all(p.endswith((".md", ".txt")) for p in paths)
    assert not any("ignored.bin" in p for p in paths)


def test_crawl_excludes_dirs(sample_tree: Path) -> None:
    """exclude_dirs 配下は降下しないこと。"""
    out = list(
        crawl_root(
            str(sample_tree),
            "test-root",
            include_extensions=[".md"],
            exclude_dirs=[".git", "node_modules"],
        )
    )
    for cf in out:
        assert ".git" not in cf.folder_path, f".git 配下が含まれている: {cf.source_path}"
        assert "node_modules" not in cf.folder_path, (
            f"node_modules 配下が含まれている: {cf.source_path}"
        )


def test_crawl_returns_metadata_fields(sample_tree: Path) -> None:
    """CrawledFile の各フィールドが妥当に埋まること。"""
    out = list(
        crawl_root(
            str(sample_tree),
            "test-root",
            include_extensions=[".md"],
            exclude_dirs=[".git", "node_modules"],
        )
    )
    assert out
    for cf in out:
        assert cf.source_path.endswith(".md")
        assert cf.root_label == "test-root"
        assert cf.extension == ".md"
        assert cf.size_bytes >= 0
        assert "T" in cf.modified_at  # ISO 8601


def test_crawl_nonexistent_path_returns_empty(tmp_path: Path) -> None:
    """存在しないパスは警告 + 空 iterator を返すこと。"""
    missing = tmp_path / "nope"
    out = list(
        crawl_root(
            str(missing),
            "missing",
            include_extensions=[".md"],
            exclude_dirs=[],
        )
    )
    assert out == []


def test_crawl_normalizes_extensions_case(sample_tree: Path) -> None:
    """拡張子の大文字小文字とドット欠如を吸収すること。"""
    out = list(
        crawl_root(
            str(sample_tree),
            "test-root",
            include_extensions=["MD", "TXT"],  # 大文字 + ドットなし
            exclude_dirs=[".git", "node_modules"],
        )
    )
    assert len(out) == 4
