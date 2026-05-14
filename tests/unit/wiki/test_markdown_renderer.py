"""``MarkdownWikiRenderer`` の単体テスト (T11 Phase 5)。

DB Gateway を ``FakeWikiGateway`` (in-memory) に差し替え、Markdown 出力
を直接検証する。これにより SQL 依存なしで純粋な整形ロジックを試す。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from feature_locator.domain.models.wiki import WikiRenderTarget
from feature_locator.infrastructure.wiki.markdown_renderer import (
    MAX_INDEX_SIMILAR_ROWS,
    MAX_REPRESENTATIVE_FILES,
    SNIPPET_PREVIEW_CHARS,
    MarkdownWikiRenderer,
)
from feature_locator.wiki.db_gateways import (
    FeatureSummary,
    FolderSummary,
    MentionWithSnippet,
    WikiFileRow,
)


class FakeWikiGateway:
    """テスト用 in-memory ``SqlAlchemyWikiGateway`` 互換オブジェクト。"""

    def __init__(self) -> None:
        self.features: dict[int, FeatureSummary] = {}
        self.folders: dict[int, FolderSummary] = {}
        self.aliases: dict[int, list[str]] = {}
        self.files_per_feature: dict[int, list[WikiFileRow]] = {}
        self.files_per_folder: dict[int, list[WikiFileRow]] = {}
        self.features_per_folder: dict[int, list[FeatureSummary]] = {}
        self.snippets: dict[int, list[MentionWithSnippet]] = {}
        self.similar: dict[int, list[tuple[int, str, float, str | None]]] = {}
        self.projects: dict[int, list[tuple[str, int, int]]] = {}
        self.all_similar_pairs: list[tuple[int, str, int, str, float, str | None]] = []

    def list_features(self) -> list[FeatureSummary]:
        return sorted(self.features.values(), key=lambda f: f.feature_id)

    def get_feature(self, feature_id: int) -> FeatureSummary | None:
        return self.features.get(int(feature_id))

    def get_aliases(self, feature_id: int) -> list[str]:
        return list(self.aliases.get(int(feature_id), []))

    def list_folders(self) -> list[FolderSummary]:
        return sorted(self.folders.values(), key=lambda f: f.folder_id)

    def get_folder(self, folder_id: int) -> FolderSummary | None:
        return self.folders.get(int(folder_id))

    def fetch_files_for_feature(self, feature_id: int) -> list[WikiFileRow]:
        return list(self.files_per_feature.get(int(feature_id), []))

    def fetch_files_for_folder(self, folder_id: int) -> list[WikiFileRow]:
        return list(self.files_per_folder.get(int(folder_id), []))

    def fetch_features_for_folder(self, folder_id: int) -> list[FeatureSummary]:
        return list(self.features_per_folder.get(int(folder_id), []))

    def fetch_mention_snippets(self, feature_id: int, *, limit: int) -> list[MentionWithSnippet]:
        return list(self.snippets.get(int(feature_id), []))[:limit]

    def fetch_project_labels_for_feature(self, feature_id: int) -> list[tuple[str, int, int]]:
        return list(self.projects.get(int(feature_id), []))

    def fetch_similar_features(
        self, feature_id: int, *, limit: int
    ) -> list[tuple[int, str, float, str | None]]:
        return list(self.similar.get(int(feature_id), []))[:limit]

    def fetch_all_similar_pairs(
        self, *, limit: int
    ) -> list[tuple[int, str, int, str, float, str | None]]:
        return list(self.all_similar_pairs)[:limit]


@pytest.fixture()
def gateway() -> FakeWikiGateway:
    """1 feature + 1 folder + 1 file の最小データを用意。"""
    gw = FakeWikiGateway()
    gw.features[42] = FeatureSummary(
        feature_id=42,
        canonical_name="発注機能",
        feature_type="機能",
        description_short="発注を行う機能",
    )
    gw.folders[7] = FolderSummary(
        folder_id=7,
        folder_path="\\\\srv\\share\\ProjectA\\docs\\design",
        label="team-A",
        folder_type="design",
        summary_short="設計フォルダ",
        main_topics="発注 / 在庫",
        is_old_or_archive=False,
    )
    gw.aliases[42] = ["発注", "注文機能"]
    gw.files_per_feature[42] = [
        WikiFileRow(
            file_id=101,
            source_path="\\\\srv\\share\\ProjectA\\docs\\design\\A_設計.md",
            file_name="A_設計.md",
            folder_id=7,
            folder_path="\\\\srv\\share\\ProjectA\\docs\\design",
            folder_label="team-A",
            classifier_category="design",
            modified_at="2026-04-22 09:00:00",
            file_group_id=1,
            is_representative=True,
        ),
        WikiFileRow(
            file_id=102,
            source_path="\\\\srv\\share\\ProjectA\\docs\\design\\A_設計_old.md",
            file_name="A_設計_old.md",
            folder_id=8,
            folder_path="\\\\srv\\share\\ProjectA\\old",
            folder_label="team-A",
            classifier_category="design",
            modified_at="2025-12-01 09:00:00",
            file_group_id=1,
            is_representative=False,
        ),
    ]
    gw.files_per_folder[7] = list(gw.files_per_feature[42])
    gw.features_per_folder[7] = [gw.features[42]]
    gw.snippets[42] = [
        MentionWithSnippet(
            mention_id=1,
            feature_id=42,
            file_id=101,
            source_path="\\\\srv\\share\\ProjectA\\docs\\design\\A_設計.md",
            snippet="発注機能では利用者が...",
            classifier_category="design",
            detected_by="keyword",
            confidence=1.0,
        ),
    ]
    gw.similar[42] = [(43, "在庫管理", 0.72, "co_occurrence")]
    gw.projects[42] = [("team-A", 1, 2)]
    gw.all_similar_pairs = [(42, "発注機能", 43, "在庫管理", 0.72, "co_occurrence")]
    return gw


@pytest.fixture()
def renderer(tmp_path: Path, gateway: FakeWikiGateway) -> MarkdownWikiRenderer:
    return MarkdownWikiRenderer(
        wiki_dir=tmp_path / "wiki",
        gateway=gateway,  # type: ignore[arg-type]
        run_id="wiki-test123456",
        generated_at=datetime(2026, 5, 14, 0, 0, 0),
    )


def test_render_feature_includes_required_sections(
    renderer: MarkdownWikiRenderer,
) -> None:
    """機能ページに必要な見出し / 表が出る。"""
    page = renderer.render_feature(42)
    assert page.front_matter["feature_id"] == 42
    assert page.path.parts[-2:] == ("features", "000042_発注機能.md")
    md = page.content
    assert md.startswith("---")  # front matter
    assert "# 機能: 発注機能" in md
    assert "- aliases: 発注, 注文機能" in md
    assert "## 代表ファイル" in md
    assert "## 関連フォルダ" in md
    assert "## 類似機能" in md
    assert "## 根拠スニペット" in md
    assert "## プロジェクト一覧" in md
    # representative file が表に出る
    assert "A_設計.md" in md
    # snippet が出る
    assert "発注機能では利用者が..." in md
    # 類似機能の表
    assert "在庫管理" in md
    assert "0.720" in md


def test_render_feature_truncates_long_snippet(
    gateway: FakeWikiGateway, renderer: MarkdownWikiRenderer
) -> None:
    """長いスニペットは ``SNIPPET_PREVIEW_CHARS`` で切り詰める。"""
    long_text = "あ" * (SNIPPET_PREVIEW_CHARS + 50)
    gateway.snippets[42] = [
        MentionWithSnippet(
            mention_id=2,
            feature_id=42,
            file_id=101,
            source_path="x.md",
            snippet=long_text,
            classifier_category="design",
            detected_by="keyword",
            confidence=1.0,
        )
    ]
    page = renderer.render_feature(42)
    # 末尾 ... が付くので長さは preview_chars 以下
    snippet_line = next(line for line in page.content.splitlines() if "あ" in line)
    assert "..." in snippet_line
    assert len(snippet_line.strip("> ")) <= SNIPPET_PREVIEW_CHARS + 5


def test_render_feature_caps_representative_files(
    gateway: FakeWikiGateway, renderer: MarkdownWikiRenderer
) -> None:
    """代表ファイル件数は ``MAX_REPRESENTATIVE_FILES`` 以下。"""
    many = [
        WikiFileRow(
            file_id=200 + i,
            source_path=f"/p/rep_{i}.md",
            file_name=f"rep_{i}.md",
            folder_id=7,
            folder_path="/p",
            folder_label="team-A",
            classifier_category="design",
            modified_at="2026-04-22 09:00:00",
            file_group_id=1,
            is_representative=True,
        )
        for i in range(MAX_REPRESENTATIVE_FILES + 3)
    ]
    gateway.files_per_feature[42] = many
    page = renderer.render_feature(42)
    rep_lines = [ln for ln in page.content.splitlines() if "rep_" in ln]
    assert len(rep_lines) == MAX_REPRESENTATIVE_FILES


def test_render_feature_missing_raises_lookup_error(
    renderer: MarkdownWikiRenderer,
) -> None:
    with pytest.raises(LookupError):
        renderer.render_feature(9999)


def test_render_folder_emits_archived_warning(
    gateway: FakeWikiGateway, renderer: MarkdownWikiRenderer
) -> None:
    """``is_old_or_archive`` が True なら WARNING を出す。"""
    gateway.folders[7] = FolderSummary(
        folder_id=7,
        folder_path="/old/A",
        label="team-A",
        folder_type="design",
        summary_short=None,
        main_topics=None,
        is_old_or_archive=True,
    )
    page = renderer.render_folder(7)
    assert "WARNING" in page.content
    assert "## 含まれる機能" in page.content
    assert "## 代表ファイル" in page.content


def test_render_folder_path_is_safe(renderer: MarkdownWikiRenderer) -> None:
    """folder_path に Windows 禁則文字や UNC があっても安全な path になる。"""
    page = renderer.render_folder(7)
    # path 文字列に禁則文字が混入していない (Windows でも保存できる)
    assert all(c not in str(page.path.name) for c in '\\/:*?"<>|')


def test_render_folder_missing_raises_lookup_error(
    renderer: MarkdownWikiRenderer,
) -> None:
    with pytest.raises(LookupError):
        renderer.render_folder(99)


def test_render_index_feature_to_folder(
    renderer: MarkdownWikiRenderer,
) -> None:
    page = renderer.render_index(WikiRenderTarget.INDEX_FEATURE_TO_FOLDER)
    assert page.path.name == "feature_to_folder.md"
    assert "# 索引: 機能 → フォルダ" in page.content
    assert "発注機能" in page.content
    # folder_path も載る
    assert "ProjectA" in page.content


def test_render_index_similar_includes_all_pairs(
    renderer: MarkdownWikiRenderer,
) -> None:
    page = renderer.render_index(WikiRenderTarget.INDEX_SIMILAR)
    assert page.path.name == "similar.md"
    assert "# 索引: 類似機能ペア" in page.content
    assert "発注機能" in page.content
    assert "在庫管理" in page.content
    assert "0.720" in page.content


def test_render_index_log_header(renderer: MarkdownWikiRenderer) -> None:
    page = renderer.render_index(WikiRenderTarget.LOG)
    assert page.path.name == "log.md"
    assert "# Wiki 生成ログ" in page.content


def test_render_index_rejects_unsupported_target(
    renderer: MarkdownWikiRenderer,
) -> None:
    with pytest.raises(ValueError):
        renderer.render_index(WikiRenderTarget.FEATURE)


def test_render_index_similar_respects_cap(
    gateway: FakeWikiGateway, renderer: MarkdownWikiRenderer
) -> None:
    """``MAX_INDEX_SIMILAR_ROWS`` を超えるペアは切り捨てる。"""
    gateway.all_similar_pairs = [
        (i, f"A{i}", i + 1000, f"B{i}", 0.5, "co_occurrence")
        for i in range(MAX_INDEX_SIMILAR_ROWS + 50)
    ]
    page = renderer.render_index(WikiRenderTarget.INDEX_SIMILAR)
    body_rows = [ln for ln in page.content.splitlines() if ln.startswith("| ") and "0.500" in ln]
    assert len(body_rows) == MAX_INDEX_SIMILAR_ROWS
