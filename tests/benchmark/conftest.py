"""benchmark 配下共通 fixture (T21 Phase 9、Round 1 DR 修正版)。

セッションスコープで大規模 corpus を 1 回だけ構築する。
``FL_LOAD_PROFILE`` 環境変数で light / medium / heavy を切替。

Round 1 DR 修正:
    - M-1: gold-set の ``expected_alias_hits`` を ``feature_aliases`` に seed
      投入し、alias_recall 計測が alias テーブル経由で機能するようにする。
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from tests.benchmark.helpers import (
    BuiltCorpus,
    LoadProfile,
    build_corpus,
    get_active_profile,
)

logger = logging.getLogger(__name__)


def _load_goldset_seed(
    project_root: Path,
) -> tuple[list[str], dict[str, list[str]]]:
    """gold-set から (canonical 機能名列, canonical → alias 列マップ) を取り出す。"""
    seed_names: list[str] = []
    alias_map: dict[str, list[str]] = {}
    try:
        import yaml

        goldset_path = project_root / "tests/fixtures/classifier_goldset.yaml"
        if not goldset_path.exists():
            return seed_names, alias_map
        data = yaml.safe_load(goldset_path.read_text(encoding="utf-8"))
        for q in data.get("queries", []):
            features = q.get("expected_features", []) or []
            aliases = q.get("expected_alias_hits", []) or []
            if not features:
                continue
            canonical = str(features[0])
            for fname in features:
                fname_s = str(fname)
                if fname_s and fname_s not in seed_names:
                    seed_names.append(fname_s)
            for a in aliases:
                alias_map.setdefault(canonical, [])
                if a and a not in alias_map[canonical]:
                    alias_map[canonical].append(str(a))
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("goldset seed load failed: %s", exc)
    return seed_names, alias_map


@pytest.fixture(scope="session")
def benchmark_profile() -> LoadProfile:
    """有効プロファイルをセッション内で固定する。"""
    return get_active_profile()


@pytest.fixture(scope="session")
def benchmark_corpus(
    tmp_path_factory: pytest.TempPathFactory,
    project_root: Path,
    benchmark_profile: LoadProfile,
) -> BuiltCorpus:
    """大規模 fixture を session で 1 回作る。"""
    seed_names, alias_map = _load_goldset_seed(project_root)
    base = tmp_path_factory.mktemp("benchmark_db")
    db_path = base / "bench_index.db"
    return build_corpus(
        db_path,
        project_root=project_root,
        profile=benchmark_profile,
        feature_name_seed=seed_names,
        alias_map=alias_map,
    )
