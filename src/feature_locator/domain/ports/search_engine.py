"""SearchEngine Port (ADR-014、ACL 注入点付き)。

PoC 実装: Fts5LexicalEngine
将来: VectorSemanticEngine (ANN + Bitmap ハイブリッドで NFR-S-10 を維持)
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class SearchHit(Protocol):
    """検索ヒット 1 件。"""

    file_id: int
    feature_id: int | None
    score: float
    snippet: str


class SearchEngine(Protocol):
    """全文検索エンジン抽象。

    ACL 注入点: pre_filter で可視 ID 集合を渡し、計算 / 集約 / スコアリングの前に適用 (NFR-S-10)。
    """

    def search(
        self,
        query: str,
        *,
        pre_filter: Sequence[int],
        limit: int = 20,
    ) -> Sequence[SearchHit]:
        """検索を実行。

        Args:
            query: クエリ文字列。
            pre_filter: 可視 file_id 集合 (NFR-S-10 のため計算前 ACL フィルタ)。
            limit: 上位 N 件 (NFR-Q-01)。
        """
        ...
