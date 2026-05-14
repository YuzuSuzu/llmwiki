"""Burkhard-Keller tree による編集距離検索 (T10 Phase 4)。

参照:
- doc/output/02_functional_design.md v0.4 §4.2 (編集距離 bk-tree)
- doc/output/01_requirements.md v1.0 FR-06 / FR-27 / NFR-P-04

設計方針:
- ノードあたり子は ``dict[int, _Node]`` (距離 → 子ノード) で持つ。
- ``build`` で過去のツリーを破棄し再構築する (O(N log N) 想定)。
- ``query`` は深さ優先で「target との距離 d を計測し、
  |d - max_distance| 〜 d + max_distance の子のみ降下する」古典実装。
- 距離関数は純 Python の Levenshtein (O(len(a)*len(b)))、PoC では
  N <= 10_000 程度を想定。10k 超のときは Rapidfuzz への置換を検討
  (本ファイルは外部依存ゼロを優先する)。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

logger = logging.getLogger(__name__)

#: ``query`` で距離同点ソートに使う tie-break 順位 (アイテム昇順を担保)。
_TIE_BREAK_BY_ITEM: Final[bool] = True


def _levenshtein(a: str, b: str) -> int:
    """純 Python Levenshtein 距離 (Unicode コードポイント単位)。

    小サイズ前提のため最適化は最小限。``len(a) == 0`` または
    ``len(b) == 0`` の場合に長い方を返す早期 return を持つ。

    Args:
        a: 比較対象 1。
        b: 比較対象 2。

    Returns:
        編集距離 (>= 0)。
    """
    if a == b:
        return 0
    la = len(a)
    lb = len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la

    # 2 行 DP (メモリ O(min(la, lb)))
    if la < lb:
        a, b = b, a
        la, lb = lb, la
    prev = list(range(lb + 1))
    cur = [0] * (lb + 1)
    for i in range(1, la + 1):
        cur[0] = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            cur[j] = min(
                prev[j] + 1,        # 削除
                cur[j - 1] + 1,     # 挿入
                prev[j - 1] + cost, # 置換
            )
        prev, cur = cur, prev
    return prev[lb]


@dataclass
class _Node:
    """BK-tree の 1 ノード。"""

    value: str
    children: dict[int, _Node] = field(default_factory=dict)


class BkTreeIndex:
    """Burkhard-Keller tree 実装 (``EditDistanceIndex`` Protocol)。

    使い方::

        idx = BkTreeIndex()
        idx.build(["設計書_v1", "設計書_v2", "設計書_最新"])
        idx.query("設計書_v3", max_distance=2)
        # -> [("設計書_v1", 1), ("設計書_v2", 1)]
    """

    def __init__(self) -> None:
        """初期化 (空ツリー)。"""
        self._root: _Node | None = None
        self._size: int = 0

    @property
    def size(self) -> int:
        """登録済アイテム数 (重複も 1 カウント)。"""
        return self._size

    def build(self, items: Iterable[str]) -> None:
        """``items`` でツリーを再構築する。

        Args:
            items: 登録対象。空文字列はスキップ、重複はそのまま許容。
        """
        self._root = None
        self._size = 0
        for raw in items:
            if not raw:
                continue
            self._insert(raw)
        logger.debug(
            "bk_tree built",
            extra={"size": self._size},
        )

    def _insert(self, value: str) -> None:
        """1 件をツリーに挿入する (private)。"""
        if self._root is None:
            self._root = _Node(value=value)
            self._size = 1
            return
        node = self._root
        while True:
            d = _levenshtein(value, node.value)
            if d == 0:
                # 完全重複は登録しないが size はカウントする
                self._size += 1
                return
            child = node.children.get(d)
            if child is None:
                node.children[d] = _Node(value=value)
                self._size += 1
                return
            node = child

    def query(self, target: str, max_distance: int) -> list[tuple[str, int]]:
        """``target`` から ``max_distance`` 以内のアイテムを返す。

        Args:
            target: 検索クエリ。空文字列なら空リスト。
            max_distance: 0 以上の整数。負値は 0 に丸める。

        Returns:
            ``(item, distance)`` の列。距離昇順、距離同点はアイテム昇順。
        """
        if not target or self._root is None:
            return []
        threshold = max(0, int(max_distance))
        results: list[tuple[str, int]] = []
        stack: list[_Node] = [self._root]
        while stack:
            node = stack.pop()
            d = _levenshtein(target, node.value)
            if d <= threshold:
                results.append((node.value, d))
            lo = d - threshold
            hi = d + threshold
            for k, child in node.children.items():
                if lo <= k <= hi:
                    stack.append(child)
        if _TIE_BREAK_BY_ITEM:
            results.sort(key=lambda t: (t[1], t[0]))
        else:
            results.sort(key=lambda t: t[1])
        return results


__all__ = ["BkTreeIndex"]
