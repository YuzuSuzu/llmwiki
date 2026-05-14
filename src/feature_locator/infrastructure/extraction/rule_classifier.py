"""ルールベースのファイル分類器 (T09 Phase 3 / FR-32)。

判定優先順位:
1. ``folder_patterns`` (config/dict/general.yaml の各カテゴリ): フォルダ
   パスの正規化文字列に "/<pattern>" がヒットすれば確定。
2. ``name_patterns``: ファイル名 (拡張子を除く) の suffix / 中央一致。
3. ``extensions``: 拡張子マッチ (例 ``.py`` → implementation)。
4. 何もマッチしなければ ``OTHER``。

``old_archive_keywords`` がフォルダパスに含まれていれば ``archived=True``
を立てる (NFR-S-12)。カテゴリ判定とは独立。

参照:
- doc/output/01_requirements.md v1.0 FR-32 / NFR-Q-09
- doc/output/02_functional_design.md v0.4 §4.3
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Final

import yaml

from feature_locator.domain.models.feature import (
    ClassificationResult,
    FileCategory,
)

logger = logging.getLogger(__name__)

#: 分類器バージョン (再分類判定 / classifier_version 列に書き込む値)。
CLASSIFIER_VERSION: Final[int] = 1


#: 優先順位を守るため、カテゴリ評価順を固定する。
_CATEGORY_ORDER: Final[tuple[FileCategory, ...]] = (
    FileCategory.TEST,  # test は implementation より優先 (テストファイルが実装扱いになるのを防ぐ)
    FileCategory.REQUIREMENTS,
    FileCategory.DESIGN,
    FileCategory.IMPLEMENTATION,
)


def _normalize_path(p: Path) -> str:
    """OS 依存セパレータを ``/`` に統一する。"""
    return str(p).replace("\\", "/")


def _load_yaml(path: Path) -> dict:
    """``general.yaml`` を読み込む。"""
    if not path.is_file():
        raise FileNotFoundError(f"dictionary file not found: {path}")
    with path.open("r", encoding="utf-8") as fp:
        raw = yaml.safe_load(fp)
    if not isinstance(raw, dict):
        raise ValueError(f"dictionary YAML root must be a mapping: {path}")
    return raw


class RuleBasedClassifier:
    """``general.yaml`` を起点にしたルールベース分類器。"""

    def __init__(
        self,
        *,
        category_rules: dict[FileCategory, dict[str, tuple[str, ...]]],
        archive_keywords: tuple[str, ...],
        version: int = CLASSIFIER_VERSION,
    ) -> None:
        """Args:
            category_rules: ``{FileCategory: {"folder_patterns":..., "name_patterns":..., ...}}``。
            archive_keywords: フォルダパスに含まれていれば archived 扱い。
            version: ``files.classifier_version`` に書き込む値。
        """
        self._rules = category_rules
        self._archive_keywords = tuple(k.lower() for k in archive_keywords)
        self._version = int(version)

    @classmethod
    def from_dict_path(cls, dict_path: Path) -> RuleBasedClassifier:
        """``general.yaml`` から生成する。"""
        raw = _load_yaml(dict_path)
        rules: dict[FileCategory, dict[str, tuple[str, ...]]] = {}
        for cat in _CATEGORY_ORDER:
            section = raw.get(cat.value) or {}
            if not isinstance(section, dict):
                logger.warning(
                    "classifier rule section invalid; skipping",
                    extra={"category": cat.value},
                )
                continue
            rules[cat] = {
                "folder_patterns": tuple(section.get("folder_patterns") or ()),
                "name_patterns": tuple(section.get("name_patterns") or ()),
                "extensions": tuple(section.get("extensions") or ()),
            }
        archive = tuple(raw.get("old_archive_keywords") or ())
        return cls(category_rules=rules, archive_keywords=archive)

    def classify(
        self,
        file_path: Path,
        body_excerpt: str | None = None,
    ) -> ClassificationResult:
        """5 カテゴリのいずれかに分類する。"""
        # Path("") は Path(".") に解釈されるため、空文字も明示弾く。
        if file_path is None or str(file_path) in ("", ".", "PosixPath('')"):
            raise ValueError("file_path must not be empty")
        if not file_path.name:
            raise ValueError("file_path must not be empty")

        norm_full = _normalize_path(file_path).lower()
        parent_norm = _normalize_path(file_path.parent).lower() + "/"
        stem_lower = file_path.stem.lower()
        ext_lower = file_path.suffix.lower()

        archived = self._is_archived(parent_norm)

        # 1. フォルダパターン優先
        cat = self._match_folder(parent_norm)
        if cat is not None:
            return self._result(cat, archived)

        # 2. 命名パターン
        cat = self._match_name(stem_lower)
        if cat is not None:
            return self._result(cat, archived)

        # 3. 拡張子
        cat = self._match_extension(ext_lower)
        if cat is not None:
            return self._result(cat, archived)

        logger.debug(
            "classifier: no match → other",
            extra={"path_key": norm_full, "archived": archived},
        )
        return self._result(FileCategory.OTHER, archived)

    # ------------------------------------------------------------------
    # internal matchers
    # ------------------------------------------------------------------
    def _is_archived(self, parent_norm: str) -> bool:
        """parent path に archive キーワードが含まれていれば True。"""
        for kw in self._archive_keywords:
            if kw and kw in parent_norm:
                return True
        return False

    def _match_folder(self, parent_norm: str) -> FileCategory | None:
        for cat in _CATEGORY_ORDER:
            patterns = self._rules.get(cat, {}).get("folder_patterns", ())
            if self._any_substring(parent_norm, patterns):
                return cat
        return None

    def _match_name(self, stem_lower: str) -> FileCategory | None:
        for cat in _CATEGORY_ORDER:
            patterns = self._rules.get(cat, {}).get("name_patterns", ())
            if self._any_substring(stem_lower, patterns):
                return cat
        return None

    def _match_extension(self, ext_lower: str) -> FileCategory | None:
        for cat in _CATEGORY_ORDER:
            patterns = self._rules.get(cat, {}).get("extensions", ())
            if ext_lower and ext_lower in tuple(p.lower() for p in patterns):
                return cat
        return None

    @staticmethod
    def _any_substring(haystack: str, needles: Iterable[str]) -> bool:
        """``needles`` のいずれかが ``haystack`` に部分一致するか。"""
        for n in needles:
            if not n:
                continue
            if n.lower() in haystack:
                return True
        return False

    def _result(self, category: FileCategory, archived: bool) -> ClassificationResult:
        return ClassificationResult(
            category=category,
            archived=archived,
            classifier_version=self._version,
        )
