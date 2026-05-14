"""類似機能向け infrastructure 実装 (T10 Phase 4)。

具象:
- ``bk_tree.BkTreeIndex``: Burkhard-Keller tree (Levenshtein 距離)。
- ``naming_score.NamingScorer``: ファイル名命名規約スコア (``_最新`` / ``_v3`` ...)。
"""

from feature_locator.infrastructure.similarity.bk_tree import BkTreeIndex
from feature_locator.infrastructure.similarity.naming_score import NamingScorer

__all__ = ["BkTreeIndex", "NamingScorer"]
