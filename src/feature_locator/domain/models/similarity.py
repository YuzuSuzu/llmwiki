"""類似機能 / 影響範囲調査のドメインモデル (T10 Phase 4)。

凍結 dataclass のみ。状態遷移は ``application.similarity_service`` /
``application.impact_service`` を経由する。

出典:
- doc/output/01_requirements.md v1.0 FR-06 / FR-27 / FR-29 / NFR-S-10 / NFR-P-04
- doc/output/02_functional_design.md v0.4 §4.2 (編集距離 + bk-tree)
- doc/output/08_feature_extraction_example.md v0.2
  (代表ファイル ``0.6*recency + 0.4*naming``、impact-analysis JSON 例)
- db/migrations/versions/20260514_0001_initial_schema.py
  (feature_cooccurrence / file_groups / feature_similarity DDL)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from feature_locator.domain.models.feature import FileCategory

#: ``file_groups.edit_distance_threshold`` 既定 (FD §4.2 編集距離 ≤ 3)。
DEFAULT_EDIT_DISTANCE_THRESHOLD: Final[int] = 3


@dataclass(frozen=True)
class FileGroup:
    """``file_groups`` テーブル 1 行のドメインビュー (FR-27)。

    Attributes:
        group_id: 自動採番 ID (未保存時は ``-1``)。
        group_key: 同一フォルダ + 共通プレフィックス等のキー (UNIQUE)。
        representative_file_id: 代表ファイル ``files.file_id`` (NULL 可)。
        member_file_ids: グループ所属の file_id 列 (永続化先は ``files.file_group_id``)。
        edit_distance_threshold: グループ化に使った編集距離閾値 (既定 3)。
    """

    group_id: int
    group_key: str
    representative_file_id: int | None
    member_file_ids: tuple[int, ...] = field(default_factory=tuple)
    edit_distance_threshold: int = DEFAULT_EDIT_DISTANCE_THRESHOLD


@dataclass(frozen=True)
class CooccurrencePair:
    """``feature_cooccurrence`` テーブル 1 行のドメインビュー (FR-29)。

    Attributes:
        feature_left: 小さい側の ``feature_id`` (CHECK feature_left < feature_right)。
        feature_right: 大きい側の ``feature_id``。
        same_file_count: 同一ファイル内の共起回数。
        same_folder_count: 同一フォルダ内の共起回数。
        score: 正規化済の総合スコア (0.0〜1.0)。
    """

    feature_left: int
    feature_right: int
    same_file_count: int
    same_folder_count: int
    score: float


@dataclass(frozen=True)
class SimilarFeature:
    """``feature_similarity`` テーブル 1 行のドメインビュー (FR-06)。

    Attributes:
        feature_id: 起点 feature_id。
        similar_feature_id: 類似 feature_id (``!= feature_id`` 制約)。
        score: 類似度 (0.0〜1.0)。
        reason: ``co_occurrence`` / ``edit_distance`` / ``hybrid`` 等。
        computed_by: 計算ロジック識別子 (``co_occurrence`` 既定)。
    """

    feature_id: int
    similar_feature_id: int
    score: float
    reason: str | None
    computed_by: str = "co_occurrence"


@dataclass(frozen=True)
class FileRef:
    """impact-analysis 結果の 1 ファイル要素 (FR-29)。

    Attributes:
        file_id: ``files.file_id``。
        path: 表示用パス (``files.source_path``)。
        score: 並び順用スコア (recency / naming など)。
        project_label: ``folders.label`` (プロジェクト名)。
        modified_at: ``files.modified_at`` (ISO8601)。
        archived: ``classifier`` で ``archived=True`` 判定された場合 True。
    """

    file_id: int
    path: str
    score: float
    project_label: str | None
    modified_at: str | None
    archived: bool = False


@dataclass(frozen=True)
class ImpactReport:
    """``ImpactAnalysisService.analyze`` の出力 (FR-29)。

    Attributes:
        feature_id: 起点 feature_id。
        feature_name: 起点 canonical_name (利用者向け表示)。
        co_occurring: 共起 feature の列 (CooccurrencePair)。
        categorized: 5 カテゴリ別の関連ファイル列。
        archived: archived フラグの file 群 (FR-29 で別建て表示)。
        representative_file: ``file_groups`` で代表として選ばれた file の参照。
        meta: 補助情報 (件数, requesting_sid マスク 等)。
    """

    feature_id: int
    feature_name: str
    co_occurring: tuple[CooccurrencePair, ...]
    categorized: dict[FileCategory, tuple[FileRef, ...]]
    archived: tuple[FileRef, ...]
    representative_file: FileRef | None = None
    meta: dict[str, object] = field(default_factory=dict)


__all__ = [
    "DEFAULT_EDIT_DISTANCE_THRESHOLD",
    "CooccurrencePair",
    "FileGroup",
    "FileRef",
    "ImpactReport",
    "SimilarFeature",
]
