"""BkTreeIndex の unit tests (T10 Phase 4)。"""

from __future__ import annotations

from feature_locator.infrastructure.similarity.bk_tree import (
    BkTreeIndex,
    _levenshtein,
)


class TestLevenshtein:
    """純 Python Levenshtein 距離。"""

    def test_identical(self) -> None:
        """同一文字列 → 0。"""
        assert _levenshtein("abc", "abc") == 0

    def test_empty_left(self) -> None:
        """片側空 → もう片側の長さ。"""
        assert _levenshtein("", "abc") == 3

    def test_empty_right(self) -> None:
        assert _levenshtein("abc", "") == 3

    def test_substitution(self) -> None:
        """1 文字置換 = 1。"""
        assert _levenshtein("kitten", "sitten") == 1

    def test_classic_kitten_sitting(self) -> None:
        """古典例: kitten → sitting (距離 3)。"""
        assert _levenshtein("kitten", "sitting") == 3

    def test_unicode_japanese(self) -> None:
        """日本語 (コードポイント単位) でも動く。"""
        assert _levenshtein("設計書v1", "設計書v2") == 1
        assert _levenshtein("設計書", "詳細設計書") == 2


class TestBkTreeIndex:
    """BK-tree 構築 + lookup。"""

    def test_query_returns_within_distance(self) -> None:
        """編集距離 <= max_distance のみ返る。"""
        idx = BkTreeIndex()
        idx.build(["abc", "abd", "abcd", "xyz"])
        result = idx.query("abc", max_distance=1)
        names = [n for n, _ in result]
        assert "abc" in names
        assert "abd" in names
        assert "abcd" in names
        assert "xyz" not in names

    def test_query_sorted_by_distance_then_name(self) -> None:
        """距離昇順、距離同点ならアイテム昇順。"""
        idx = BkTreeIndex()
        idx.build(["abc", "abd", "abe", "zzz"])
        result = idx.query("abc", max_distance=2)
        # abc (d=0), abd (d=1), abe (d=1), zzz (d=3 → 含まれない)
        assert result[0] == ("abc", 0)
        rest = [n for n, _d in result[1:]]
        # tie-break で abd < abe
        assert rest.index("abd") < rest.index("abe")

    def test_query_empty_target_returns_empty(self) -> None:
        """空文字列クエリは空リスト。"""
        idx = BkTreeIndex()
        idx.build(["abc"])
        assert idx.query("", max_distance=2) == []

    def test_build_skips_empty_items(self) -> None:
        """build に空文字列が混じってもクラッシュしない。"""
        idx = BkTreeIndex()
        idx.build(["", "a", ""])
        assert idx.size == 1

    def test_query_on_empty_tree(self) -> None:
        """未 build なら空リスト。"""
        idx = BkTreeIndex()
        assert idx.query("abc", max_distance=2) == []

    def test_rebuild_clears_state(self) -> None:
        """再 build で前回の登録は消える。"""
        idx = BkTreeIndex()
        idx.build(["aaa", "bbb"])
        idx.build(["xxx"])
        names = [n for n, _ in idx.query("xxx", max_distance=3)]
        assert "xxx" in names
        assert "aaa" not in names

    def test_japanese_filenames(self) -> None:
        """日本語ファイル名で代表ユースケースが通る。"""
        idx = BkTreeIndex()
        idx.build(["設計書_v1.docx", "設計書_v2.docx", "設計書_最新.docx"])
        result = idx.query("設計書_v3.docx", max_distance=3)
        names = [n for n, _ in result]
        assert "設計書_v1.docx" in names
        assert "設計書_v2.docx" in names

    def test_negative_distance_treated_as_zero(self) -> None:
        """負の距離は 0 として扱う (完全一致のみ)。"""
        idx = BkTreeIndex()
        idx.build(["a", "b"])
        result = idx.query("a", max_distance=-1)
        assert result == [("a", 0)]
