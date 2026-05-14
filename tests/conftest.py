"""ルート共通 fixtures プレースホルダ。

具体的な fixture 実装は各テストカテゴリ (unit/integration/e2e/spikes) 配下に置く。
ここではマーカー登録・共通 path 解決のみ。
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def project_root() -> Path:
    """プロジェクトルートディレクトリ。"""
    return Path(__file__).parent.parent


@pytest.fixture(scope="session")
def fixtures_dir(project_root: Path) -> Path:
    """tests/fixtures/ ディレクトリ。"""
    return project_root / "tests" / "fixtures"


@pytest.fixture(scope="session")
def doc_dir(project_root: Path) -> Path:
    """設計ドキュメント (doc/output/) のディレクトリ。"""
    return project_root / "doc" / "output"
