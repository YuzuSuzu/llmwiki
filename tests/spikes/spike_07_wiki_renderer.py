"""Spike 07: Wiki Renderer 全件再生成 + atomic swap (ローカル PoC).

目的:
    機能 1,000 件の全件再生成が 1 分以内かの根拠検証.
    tmp ファイル → os.replace の atomic 性を並行リーダで確認し、
    half_rendered (途中状態) が観測されないことを保証する.

合格基準:
    - 1,000 機能 ≤ 60 秒
    - half_rendered = 0 (並行リーダで途中状態を観測しない)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import pytest


logger = logging.getLogger(__name__)


pytestmark = [pytest.mark.spike]


FEATURE_TEMPLATE = """# 機能 {feature_id:04d}

## 概要
これは機能 {feature_id} のサンプル Wiki ページです.

## 詳細
- 所有者: team_{owner:02d}
- カテゴリ: cat_{cat}
- 更新日時: {ts}

## 関連機能
{related}
"""

# 終端マーカ (half-rendered 検出用)
END_MARKER = "<!-- END_OF_PAGE -->\n"


def render_one_feature(out_dir: Path, feature_id: int) -> Path:
    """atomic swap で 1 機能の Markdown を出力.

    手順:
        1. tmp ファイルに本文 + END_MARKER を書込.
        2. os.replace で最終パスへ atomic 移動.
        3. Windows では reader がファイルを開いている瞬間に
           os.replace が PermissionError になり得るため、最大 10 回リトライする.

    Returns:
        最終出力先パス.
    """
    final = out_dir / f"feature_{feature_id:04d}.md"
    tmp = out_dir / f"feature_{feature_id:04d}.md.tmp"
    related = "\n".join(f"- 機能 {(feature_id + i) % 1000:04d}" for i in range(3))
    body = FEATURE_TEMPLATE.format(
        feature_id=feature_id,
        owner=feature_id % 50,
        cat=chr(ord("A") + (feature_id % 5)),
        ts=time.strftime("%Y-%m-%d %H:%M:%S"),
        related=related,
    )
    tmp.write_text(body + END_MARKER, encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(tmp, final)
            return final
        except PermissionError:
            time.sleep(0.001 * (attempt + 1))
    # 最終 fallback: 上書き
    os.replace(tmp, final)
    return final


def render_all(out_dir: Path, n_features: int) -> int:
    """n_features 件の Wiki ページを生成. 戻り値は生成成功件数."""
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for fid in range(n_features):
        render_one_feature(out_dir, fid)
        count += 1
    return count


def test_wiki_full_regeneration_1000(tmp_path: Path, write_verdict) -> None:
    """1,000 件の Wiki ページ全件再生成が 60 秒以内に完走することを検証."""
    out_dir = tmp_path / "wiki"
    start = time.perf_counter()
    n = render_all(out_dir, 1000)
    elapsed = time.perf_counter() - start

    assert n == 1000

    if elapsed <= 60:
        verdict = "pass"
    elif elapsed <= 90:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="07",
        verdict=verdict,
        metrics={"features": n, "elapsed_sec": elapsed},
        threshold={"target_sec": 60, "operator": "<="},
        rationale=f"1,000 機能 再生成 elapsed={elapsed:.2f}s (閾値 60s)",
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="incremental-update" if verdict == "conditional" else None,
    )
    assert verdict != "fail", f"Spike 07 Fail: elapsed={elapsed:.2f}s > 90s"


def test_atomic_swap_no_partial_reads(tmp_path: Path, write_verdict) -> None:
    """並行リーダが半生成ファイルを観測しないことを検証.

    手順:
        - writer スレッド: 同一ファイルを 50 回上書き (atomic swap).
        - reader スレッド: 並行に読取り、END_MARKER 不在なら half_rendered++.
    """
    out_dir = tmp_path / "wiki_concurrent"
    out_dir.mkdir()
    target = out_dir / "feature_0001.md"

    # 初期書込
    render_one_feature(out_dir, 1)

    half_rendered = 0
    read_count = 0
    stop = threading.Event()

    def writer() -> None:
        for _ in range(30):
            render_one_feature(out_dir, 1)
            time.sleep(0.01)
        stop.set()

    def reader() -> None:
        nonlocal half_rendered, read_count
        while not stop.is_set():
            try:
                content = target.read_text(encoding="utf-8")
            except (FileNotFoundError, PermissionError, OSError):
                # atomic swap 中の Windows でのファイル占有 race.
                # 短時間 sleep して retry. os.replace の保証で
                # 完全に書き終わったファイルしか可視にならない.
                time.sleep(0.002)
                continue
            read_count += 1
            if END_MARKER not in content:
                half_rendered += 1
            time.sleep(0.002)

    w = threading.Thread(target=writer)
    readers = [threading.Thread(target=reader) for _ in range(3)]
    w.start()
    for r in readers:
        r.start()
    w.join()
    for r in readers:
        r.join()

    assert read_count > 0, "reader が一度も読めなかった"
    assert half_rendered == 0, (
        f"半生成ファイルを {half_rendered} 回観測 (atomic swap 失敗)"
    )

    write_verdict(
        spike_id="07_atomic",
        verdict="pass",
        metrics={"reads": read_count, "half_rendered": half_rendered},
        threshold={"half_rendered_max": 0, "operator": "=="},
        rationale=(
            f"並行リーダ {read_count} 回読取, 半生成検出 {half_rendered} 件 "
            f"(os.replace で atomic 性確保)"
        ),
    )
