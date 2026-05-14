"""FileClassifier Port (T09 Phase 3)。

ファイルパス + 本文抜粋から 5 カテゴリ
(``requirements`` / ``design`` / ``implementation`` / ``test`` / ``other``)
への分類を行う抽象境界。

``infrastructure.extraction`` 配下に具象 (ルールベース / AI) を配置し、
``application`` 層は本 Port 経由でのみ呼び出す。

参照:
- 01_requirements.md v1.0 FR-32 / NFR-Q-09 (F1 >= 0.7)
- 02_functional_design.md v0.4 §4.3
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from feature_locator.domain.models.feature import ClassificationResult


@runtime_checkable
class FileClassifier(Protocol):
    """ファイル単位の 5 カテゴリ分類器。

    実装はフォルダパターン → 命名パターン → 拡張子の順に評価する。
    本文抜粋は強い手がかりがないかぎり使わない (rule classifier の MVP)。
    """

    def classify(
        self,
        file_path: Path,
        body_excerpt: str | None = None,
    ) -> ClassificationResult:
        """ファイルを 5 カテゴリのいずれかに分類する。

        Args:
            file_path: 絶対パス。``file_path.suffix`` で拡張子判定。
            body_excerpt: 本文の先頭 N 文字 (任意、ルール classifier では未使用)。

        Returns:
            ``ClassificationResult``。``archived`` は old_archive_keywords ヒット。

        Raises:
            ValueError: 不正な path (空 path) のみ。
        """
        ...
