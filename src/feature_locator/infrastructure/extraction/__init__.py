"""機能抽出 + ファイル分類の具象実装 (T09 Phase 3)。

提供クラス:
- ``KeywordFeatureExtractor``: 接尾辞辞書ベースの機能名抽出。
- ``RuleBasedClassifier``: フォルダパターン → 命名パターン → 拡張子の 5 カテゴリ分類。

両者とも ``config/dict/general.yaml`` を起点に動作し、業務固有層
(``state/dict/business.dpapi``) は本 Phase では未対応 (T15 / T16 で拡張)。
"""

from feature_locator.infrastructure.extraction.keyword_extractor import (
    KeywordFeatureExtractor,
)
from feature_locator.infrastructure.extraction.rule_classifier import (
    RuleBasedClassifier,
)

__all__ = ["KeywordFeatureExtractor", "RuleBasedClassifier"]
