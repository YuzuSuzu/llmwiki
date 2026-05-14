"""FeatureExtractor Port (T09 Phase 3)。

本文 (Markdown 化済テキスト) から機能名候補を抽出する抽象境界。
``infrastructure.extraction`` 配下に具象 (キーワード辞書ベース / AI) を
配置し、``application`` 層は本 Port 経由でのみ呼び出す
(ADR-014 / NFR-M-10)。

import-linter 整合:
    本ファイルは ``domain.ports`` 配下のため、``infrastructure`` / ``db``
    を直接 import してはならない (domain_purity 契約)。

参照:
- 01_requirements.md v1.0 FR-04 / FR-33 / NFR-Q-07
- 02_functional_design.md v0.4 §4.4
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Protocol, runtime_checkable

from feature_locator.domain.models.feature import ExtractedFeature


@runtime_checkable
class FeatureExtractor(Protocol):
    """本文から機能名を抽出する責務 (FR-04)。

    実装は ``infrastructure.extraction`` 配下に置く。複数実装の dispatch は
    呼出側 (application) の責務とする。
    """

    def extract(
        self,
        text: str,
        *,
        file_path: Path,
        sheet_name: str | None = None,
    ) -> Iterable[ExtractedFeature]:
        """本文から ``ExtractedFeature`` を yield する。

        Args:
            text: Markdown 化済の本文 (UTF-8)。空文字は OK (空 yield)。
            file_path: 抽出元ファイル (snippet 内に出さない、ログ用キー)。
            sheet_name: Excel シート名 (mention に転写するため)。

        Returns:
            ``ExtractedFeature`` の iterable。重複排除は実装側で行う
            (同一 canonical_name + position は 1 件)。

        Raises:
            ValueError: text 等の入力が不正な場合のみ (空文字は許容)。
        """
        ...
