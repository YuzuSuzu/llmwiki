"""Wiki ページ Renderer Port (T11 Phase 5、FR-07)。

``application.wiki_service`` から ``WikiPageRenderer`` の Protocol を
通じて Markdown 生成具象 (``infrastructure.wiki.markdown_renderer``) を
差し替え可能にする。テストでは Fake / Mock を注入できる。

責務:
    - ``render_feature``: 機能 1 件分の ``WikiPage`` を返す。
    - ``render_folder``: フォルダ 1 件分の ``WikiPage`` を返す。
    - ``render_index``: 索引 (機能 → フォルダ / 類似機能 / log) の
      ``WikiPage`` を返す。

import-linter 整合:
    domain → infrastructure / db を import しない (DIP)。
"""

from __future__ import annotations

from typing import Protocol

from feature_locator.domain.models.wiki import WikiPage, WikiRenderTarget


class WikiPageRenderer(Protocol):
    """Wiki ページ生成 Port。"""

    def render_feature(self, feature_id: int) -> WikiPage:
        """機能 1 件の Markdown ページを生成する。

        Args:
            feature_id: 対象 ``features.feature_id``。

        Returns:
            Markdown 本文 + 出力パスを格納した ``WikiPage``。
        """
        ...

    def render_folder(self, folder_id: int) -> WikiPage:
        """フォルダ 1 件の Markdown ページを生成する。

        Args:
            folder_id: 対象 ``folders.folder_id``。

        Returns:
            ``WikiPage``。
        """
        ...

    def render_index(self, target: WikiRenderTarget) -> WikiPage:
        """索引系ページ (``feature → folder`` / 類似機能 / log) を生成する。

        Args:
            target: 索引種別を表す ``WikiRenderTarget``。

        Returns:
            ``WikiPage``。
        """
        ...


__all__ = ["WikiPageRenderer"]
