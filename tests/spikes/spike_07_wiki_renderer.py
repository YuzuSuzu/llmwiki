"""Spike 07: Wiki Renderer 全件再生成所要時間。

目的: 機能 1,000 件 + フォルダ 100 件 の全件再生成が 1 分以内かの根拠検証
合格基準:
  - 1,000 機能で ≤ 60 秒
  - atomic swap (tmp → rename) で half-rendered = 0
Plan B: 増分更新 (features.updated_at ベース) の前倒し
"""

from __future__ import annotations

import pytest


@pytest.mark.spike
@pytest.mark.slow
def test_wiki_full_regeneration(benchmark, tmp_path):
    """機能 1,000 件のフル再生成。"""
    def task():
        # TODO(spike): 実機で
        # - DB に 1,000 機能 + 関連メタを seed
        # - wiki.feature_page.render_all() を起動
        # - 完了時間 + 半生成ファイル検出を計測
        raise NotImplementedError("実機 spike で実装")

    result = benchmark(task)
    assert result.stats.stats.mean < 60.0


@pytest.mark.spike
def test_atomic_swap_no_partial_reads(tmp_path):
    """生成中の読み取りで半生成ファイルが返らないこと。"""
    # TODO(spike): tmp ファイル → rename の atomic 性を並行リーダで検証
    raise NotImplementedError("実機 spike で実装")
