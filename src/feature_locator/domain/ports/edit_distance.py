"""EditDistanceIndex Port (T10 Phase 4)。

ファイル名 / 機能名の編集距離検索の抽象境界。具象は
``infrastructure.similarity.bk_tree.BkTreeIndex`` (Burkhard-Keller tree)。

参照:
- doc/output/02_functional_design.md v0.4 §4.2 (bk-tree 編集距離)
- doc/output/01_requirements.md v1.0 FR-06 / FR-27
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable


@runtime_checkable
class EditDistanceIndex(Protocol):
    """編集距離検索のインデックス。

    実装は構築 O(N log N) / lookup O(log N) を狙う (FD §4.2)。
    """

    def build(self, items: Iterable[str]) -> None:
        """``items`` でインデックスを再構築する。

        Args:
            items: 登録対象文字列の反復子 (重複は内部で許容)。
        """
        ...

    def query(self, target: str, max_distance: int) -> list[tuple[str, int]]:
        """``target`` から編集距離 ``max_distance`` 以内のアイテムを返す。

        Args:
            target: 検索文字列。
            max_distance: 許容する最大 Levenshtein 距離 (>=0)。

        Returns:
            ``(item, distance)`` の列 (距離昇順、距離同点ならアイテム昇順)。
        """
        ...
