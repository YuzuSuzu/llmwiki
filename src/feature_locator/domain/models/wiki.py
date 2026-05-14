"""Wiki Renderer ドメインモデル (T11 Phase 5)。

凍結 dataclass + Enum のみ。状態遷移 (atomic swap / 永続化) は
``application.wiki_service`` + ``infrastructure.wiki`` 経由で行う。

出典:
- doc/output/01_requirements.md v1.0 FR-07
  (``wiki/features/`` / ``wiki/folders/`` / ``wiki/indexes/`` Markdown 生成)
- doc/output/02_functional_design.md v0.4 §5.1 図中
  ``atomic_write (wiki/.tmp/*.md → os.replace)`` (NFR-S-09 配信制限)
- doc/output/08_feature_extraction_example.md v0.2 (機能ページ / フォルダページ
  / 索引ページのデータ構造)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class WikiRenderTarget(StrEnum):
    """Wiki 生成対象種別 (FR-07)。

    ``WikiPageRenderer.render_index`` の引数として使う。
    """

    FEATURE = "feature"
    FOLDER = "folder"
    INDEX_FEATURE_TO_FOLDER = "index_feature_to_folder"
    INDEX_SIMILAR = "index_similar"
    LOG = "log"


@dataclass(frozen=True)
class WikiPage:
    """生成された 1 ページ分の Wiki Markdown。

    Attributes:
        path: 出力先絶対パス (``state/wiki/features/<name>.md`` 等)。
        content: Markdown 本文 (UTF-8 文字列)。
        front_matter: YAML front matter 用メタデータ
            (run_id / generated_at / feature_id 等)。
    """

    path: Path
    content: str
    front_matter: dict[str, object] = field(default_factory=dict)


@dataclass
class WikiRenderReport:
    """``WikiService.run_once`` の集計レポート。

    Attributes:
        run_id: 実行 ID (``wiki-<uuid12>``)。
        wiki_dir: 出力ルート (絶対パス文字列)。
        features_rendered: 機能ページの永続化件数。
        folders_rendered: フォルダページの永続化件数。
        indexes_rendered: 索引ページの永続化件数 (feature_to_folder /
            similar / projects などの集計、log を含む)。
        errors: 部分失敗の集約 (NFR-R-01)。
            ``{"target": "feature", "id": "...", "error": "..."}``。
    """

    run_id: str
    wiki_dir: str = ""
    features_rendered: int = 0
    folders_rendered: int = 0
    indexes_rendered: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        """人間向けサマリ文字列。"""
        return (
            f"WikiRenderReport(run_id={self.run_id} "
            f"features={self.features_rendered} folders={self.folders_rendered} "
            f"indexes={self.indexes_rendered} errors={len(self.errors)})"
        )


__all__ = [
    "WikiPage",
    "WikiRenderReport",
    "WikiRenderTarget",
]
