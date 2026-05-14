"""Feature ドメインモデル (T09 Phase 3)。

機能抽出 + ファイル分類で扱う凍結 dataclass を集約する。

出典:
- doc/output/01_requirements.md v1.0 FR-04 / FR-32 / FR-33
- doc/output/02_functional_design.md v0.4 §4.3 (分類器) / §4.4 (機能名抽出)
- db/migrations/versions/20260514_0001_initial_schema.py
  (features / feature_aliases / feature_mentions DDL)

凍結 dataclass を使う理由:
    抽出結果は「実行時点のスナップショット」。状態遷移
    (alias 追加 / mention 再分類) は repo + service 経由で行う。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class FileCategory(StrEnum):
    """``files.classifier_category`` の列挙 (FR-32 / 5 カテゴリ)。

    Notes:
        DDL では CHECK 制約は無いが、業務上 5 値に閉じる
        (``requirements`` / ``design`` / ``implementation`` / ``test``
        / ``other``)。
    """

    REQUIREMENTS = "requirements"
    DESIGN = "design"
    IMPLEMENTATION = "implementation"
    TEST = "test"
    OTHER = "other"


@dataclass(frozen=True)
class Feature:
    """``features`` テーブル 1 行のドメインビュー。

    Attributes:
        feature_id: 自動採番 ID。
        canonical_name: 一意の正規名 (UNIQUE 制約)。
        feature_type: 接尾辞 (``機能`` / ``画面`` 等)、未分類時 ``None``。
        description_short: AI 生成済の短文サマリ (T11 で投入)。
        classifier_version: 分類器のバージョン番号 (再分類検知用)。
        created_at: 作成時刻 (ISO8601 文字列)。
    """

    feature_id: int
    canonical_name: str
    feature_type: str | None
    description_short: str | None
    classifier_version: int
    created_at: str


@dataclass(frozen=True)
class FeatureMention:
    """``feature_mentions`` テーブル 1 行のドメインビュー (FR-04)。

    Attributes:
        mention_id: 自動採番 ID。
        feature_id: 紐付く features.feature_id (NULL 可 = 未マップ)。
        alias: 実際にヒットした表記。
        file_id: 出現ファイル。
        folder_path: 集計用に複製した folder_path (parent 不要)。
        hit_count: 同一 (feature, file) 内の出現回数。
        confidence: 抽出信頼度 (rule: 1.0 / ai: 0〜1)。
        snippet: 前後コンテキスト (最大 300 文字、AC-01.4)。
        sheet_name: Excel シート名 (任意)。
        page_number: PDF ページ (任意)。
        classifier_category: file のカテゴリを mention にも複製。
        detected_by: ``keyword`` / ``ai`` / ``manual``。
        created_at: 作成時刻 (ISO8601 文字列)。
    """

    mention_id: int
    feature_id: int | None
    alias: str
    file_id: int
    folder_path: str
    hit_count: int
    confidence: float
    snippet: str | None
    sheet_name: str | None
    page_number: int | None
    classifier_category: str | None
    detected_by: str
    created_at: str


@dataclass(frozen=True)
class FeatureAlias:
    """``feature_aliases`` テーブル 1 行のドメインビュー (NFR-Q-07)。

    Attributes:
        alias_id: 自動採番 ID。
        feature_id: 紐付く features.feature_id。
        alias: 表記揺れ 1 件 (UNIQUE: feature_id + alias)。
        confidence: 信頼度 (rule = 1.0、ai = 0.0〜1.0)。
        source: ``rule`` / ``ai`` / ``manual``。
        created_at: 作成時刻 (ISO8601 文字列)。
    """

    alias_id: int
    feature_id: int
    alias: str
    confidence: float
    source: str
    created_at: str


@dataclass(frozen=True)
class ExtractedFeature:
    """``FeatureExtractor.extract`` の出力 1 件。

    Attributes:
        canonical_name: 正規化済の機能名。
        alias: 実際に本文にヒットした表記 (canonical と異なる場合あり)。
        snippet: 前後コンテキスト (300 文字以内)。
        position: 本文先頭からの 0-origin オフセット。
        source: ``rule`` / ``ai`` / ``manual``。
    """

    canonical_name: str
    alias: str
    snippet: str
    position: int
    source: str = "rule"


@dataclass(frozen=True)
class ClassificationResult:
    """``FileClassifier.classify`` の出力。

    Attributes:
        category: 5 カテゴリのいずれか。
        archived: ``old_archive_keywords`` がフォルダパスにヒットしていれば True。
        classifier_version: 分類器のバージョン番号 (features と整合)。
        evaluated_at: 評価時刻 (任意、テストでは未使用)。
    """

    category: FileCategory
    archived: bool
    classifier_version: int = 1
    evaluated_at: datetime | None = None
