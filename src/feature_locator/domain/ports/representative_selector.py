"""RepresentativeSelector Port (T10 Phase 4)。

``file_groups.representative_file_id`` 選定の抽象境界。具象は
``infrastructure.similarity.naming_score.NamingScorer`` 等で構築する
スコア計算結果を ``application.similarity_service`` が組み合わせる。

参照:
- doc/output/01_requirements.md v1.0 FR-27
- doc/output/08_feature_extraction_example.md v0.2
  (``score = 0.6*recency + 0.4*naming``)
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class RepresentativeSelector(Protocol):
    """1 ファイルに対する代表ファイル候補スコアを算出する。

    実装側で recency / naming の重みを管理しても良いが、本 Port では
    上位サービスがスコア入力 (``naming_score`` / ``recency_score``) を
    既に算出済みの前提で最終合成のみ受け持つ。
    """

    def score(
        self,
        file_record: object,
        *,
        naming_score: float,
        recency_score: float,
    ) -> float:
        """1 ファイルの代表ファイル候補としての総合スコアを返す。

        Args:
            file_record: 評価対象 (Read-Only、型は実装依存)。
            naming_score: 命名規約スコア (0.0〜1.0)。
            recency_score: 最終更新時刻ベースのスコア (0.0〜1.0)。

        Returns:
            代表ファイル度スコア (0.0〜1.0)。
        """
        ...
