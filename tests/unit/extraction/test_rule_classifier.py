"""RuleBasedClassifier の unit tests (T09 Phase 3 / FR-32)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.domain.models.feature import FileCategory
from feature_locator.infrastructure.extraction.rule_classifier import (
    RuleBasedClassifier,
)


@pytest.fixture(scope="module")
def classifier(project_root: Path) -> RuleBasedClassifier:
    """汎用辞書を読んだ ``RuleBasedClassifier``。"""
    return RuleBasedClassifier.from_dict_path(
        project_root / "config" / "dict" / "general.yaml"
    )


def test_folder_pattern_requirements(classifier: RuleBasedClassifier) -> None:
    """フォルダパターン: docs/requirements/ → REQUIREMENTS。"""
    p = Path("C:/work/proj/docs/requirements/spec.md")
    result = classifier.classify(p)
    assert result.category == FileCategory.REQUIREMENTS
    assert result.archived is False


def test_folder_pattern_design(classifier: RuleBasedClassifier) -> None:
    """フォルダパターン: docs/design/ → DESIGN。"""
    p = Path("C:/work/proj/docs/design/api_spec.md")
    result = classifier.classify(p)
    assert result.category == FileCategory.DESIGN


def test_name_pattern_design(classifier: RuleBasedClassifier) -> None:
    """命名パターン: '_設計' → DESIGN。"""
    p = Path("C:/work/proj/notes/order_設計.md")
    result = classifier.classify(p)
    assert result.category == FileCategory.DESIGN


def test_extension_implementation(classifier: RuleBasedClassifier) -> None:
    """拡張子: .py → IMPLEMENTATION。"""
    p = Path("C:/work/proj/random/util.py")
    result = classifier.classify(p)
    assert result.category == FileCategory.IMPLEMENTATION


def test_no_match_returns_other(classifier: RuleBasedClassifier) -> None:
    """フォルダ・命名・拡張子いずれもマッチしない → OTHER。"""
    p = Path("C:/work/proj/random/memo.md")
    result = classifier.classify(p)
    assert result.category == FileCategory.OTHER


def test_archived_keyword_old(classifier: RuleBasedClassifier) -> None:
    """フォルダパスに 'old' 含む → archived=True。"""
    p = Path("C:/work/proj/old_docs/spec.md")
    result = classifier.classify(p)
    assert result.archived is True


def test_archived_keyword_archive(classifier: RuleBasedClassifier) -> None:
    """フォルダパスに 'archive' 含む → archived=True。"""
    p = Path("C:/work/proj/archive/2020/notes.md")
    result = classifier.classify(p)
    assert result.archived is True


def test_test_pattern_priority(classifier: RuleBasedClassifier) -> None:
    """tests/ 配下の .py は IMPLEMENTATION ではなく TEST にする (優先順位)。"""
    p = Path("C:/work/proj/tests/unit/test_foo.py")
    result = classifier.classify(p)
    assert result.category == FileCategory.TEST


def test_name_pattern_test_underscore(classifier: RuleBasedClassifier) -> None:
    """命名パターン: 'test_foo.py' → TEST。"""
    p = Path("C:/work/proj/somewhere/test_foo.py")
    result = classifier.classify(p)
    assert result.category == FileCategory.TEST


def test_empty_path_raises(classifier: RuleBasedClassifier) -> None:
    """空 Path → ValueError。"""
    with pytest.raises(ValueError, match="file_path"):
        classifier.classify(Path(""))


def test_classifier_version(classifier: RuleBasedClassifier) -> None:
    """classifier_version が返る。"""
    p = Path("C:/work/proj/docs/design/spec.md")
    result = classifier.classify(p)
    assert result.classifier_version == 1


def test_no_archived_for_normal_path(classifier: RuleBasedClassifier) -> None:
    """通常パスでは archived=False。"""
    p = Path("C:/work/proj/docs/requirements/spec.md")
    result = classifier.classify(p)
    assert result.archived is False
