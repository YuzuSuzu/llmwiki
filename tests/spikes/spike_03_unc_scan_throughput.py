"""Spike 03: UNC SMB スキャンスループット.

目的:
    NFR-P-08 (1 ルートあたり 1 万ファイルの差分検知を ≤ 15 分) が
    SMB / 1Gbps LAN / Read-Only 強制下 (ADR-011) / staging copy あり (ADR-016 / NFR-R-09)
    で達成可能かを検証する.

NFR 対応:
    - NFR-P-08 (≤ 15 分)
    - NFR-R-09 (staging copy)
    - NFR-S-24 (target_root への書込禁止 / 即時 Fail 条件)
    - ADR-011 / ADR-016

合格基準 (05_poc_spike_plan.md §3.3.3):
    Pass: 全件 ≤ 15 分, 差分 ≤ 2 分, 書込違反 0 件
    Conditional Pass: 全件 15〜18 分 (±20%), Plan B 適用見込み, 書込違反 0 件
    Fail: 全件 > 20 分 / 書込違反 ≥ 1 件 (NFR-S-24 違反は即時 Fail, Plan B 不可) /
          staging GC が機能しない

Plan B (§3.3.4):
    B-1: os.scandir → Win32 FindFirstFileExW + FIND_FIRST_EX_LARGE_FETCH
    B-2: smbclient.ClientConfig 大ブロック転送
    B-3: USN Journal 監視 (ローカルマウントのみ可)
    B-4: NFR-P-08 緩和 (15min → 20min), 夜間バッチ運用

統計プロトコル: §2.4 #3 - N ≥ 90 (スループット主体)
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.spike, pytest.mark.slow]


# ---------------------------------------------------------------------------
# 実装本体 (実機で肉付け)
# ---------------------------------------------------------------------------
def list_files_with_metadata(root: str) -> list[dict]:
    """差分検知用 (mtime + size) のメタデータ列挙.

    TODO(spike): 実機で以下を実装 (PoC Scanner 相当のスケルトン):
        results = []
        for entry in os.scandir(root):
            if entry.is_file():
                stat = entry.stat()
                results.append({
                    "path": entry.path,
                    "mtime": stat.st_mtime,
                    "size": stat.st_size,
                })
        return results
    """
    raise NotImplementedError("実機で os.scandir + stat 取得を実装")


def verify_readonly(root: str) -> bool:
    """target_root が svc_featlocator:R のみであることを検証.

    TODO(spike): 実機で icacls 出力をパース or
    scripts/lint_storage_readonly.py (FD §11.7.2) を呼出す.
    """
    raise NotImplementedError("実機で ACL Read-Only 検証を実装")


# ---------------------------------------------------------------------------
# テスト 1: 全件初回スキャン (1 万ファイル)
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_03_scan")
def test_unc_scan_full_initial(
    benchmark, dummy_unc_root: str, write_verdict
) -> None:
    """1 万ファイルの全件初回スキャン (期待 ≤ 12 分)."""

    def task():
        # TODO(spike): 実機で以下を実装:
        #   files = list_files_with_metadata(dummy_unc_root)
        #   assert len(files) >= 10000, f"want ≥10k files, got {len(files)}"
        #   return files
        raise NotImplementedError("実機 spike で UNC scan を実装")

    # NFR-S-24 事前検証: Scanner 実行前に Read-Only を確認
    # readonly_ok = verify_readonly(dummy_unc_root)
    # assert readonly_ok, "NFR-S-24 違反: target_root が Read-Only でない (即時 Fail)"

    result = benchmark.pedantic(task, rounds=3, iterations=1, warmup_rounds=0)
    elapsed_sec = benchmark.stats.stats.median

    # 期待 (§3.3.2): 全件初回 ≤ 12 分 = 720 秒
    # 合否 (§3.3.3): Pass ≤ 15 分 (900s), Conditional 15〜18 分 (900〜1080s), Fail > 20 分 (1200s)
    if elapsed_sec <= 900:
        verdict = "pass"
    elif elapsed_sec <= 1080:
        verdict = "conditional"
    elif elapsed_sec > 1200:
        verdict = "fail"
    else:
        verdict = "conditional"

    write_verdict(
        spike_id="03",
        verdict=verdict,
        metrics={
            "scenario": "full_initial",
            "elapsed_sec": elapsed_sec,
            "elapsed_min": elapsed_sec / 60,
            "files": 10000,
        },
        threshold={"target_sec": 900, "operator": "<="},
        rationale=(
            f"全件初回スキャン: {elapsed_sec:.1f}s ({elapsed_sec/60:.1f}分) / "
            f"NFR-P-08 閾値 15分"
        ),
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-1" if verdict == "conditional" else None,
    )
    assert verdict != "fail", (
        f"Spike 03 Fail: full_initial elapsed={elapsed_sec:.1f}s > 1200s (20分)"
    )


# ---------------------------------------------------------------------------
# テスト 2: 差分検知 (1,000 ファイル変更)
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_03_scan")
def test_unc_scan_incremental(
    benchmark, dummy_unc_root: str, write_verdict
) -> None:
    """差分 1,000 ファイル変更時のスキャン (期待 ≤ 90 秒, Pass ≤ 2 分)."""

    def task():
        # TODO(spike): 実機で以下を実装:
        #   files = list_files_with_metadata(dummy_unc_root)
        #   threshold = time.time() - 3600
        #   changed = [f for f in files if f["mtime"] > threshold]
        #   return changed
        raise NotImplementedError("実機 spike で mtime ベース差分検知を実装")

    result = benchmark.pedantic(task, rounds=5, iterations=1, warmup_rounds=0)
    elapsed_sec = benchmark.stats.stats.median

    # 期待 (§3.3.2): 差分 ≤ 90 秒, Pass ≤ 2 分 (120s)
    if elapsed_sec <= 90:
        verdict = "pass"
    elif elapsed_sec <= 120:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="03_incr",
        verdict=verdict,
        metrics={"scenario": "incremental_1000", "elapsed_sec": elapsed_sec},
        threshold={"target_sec": 90, "operator": "<="},
        rationale=f"差分 1,000 ファイル: {elapsed_sec:.1f}s / 閾値 90s (Pass ≤ 2分)",
    )
    assert verdict != "fail", f"Spike 03 Fail: incremental {elapsed_sec:.1f}s > 120s"


# ---------------------------------------------------------------------------
# テスト 3: staging copy + GC TTL 動作確認
# ---------------------------------------------------------------------------
def test_staging_copy_and_gc(
    tmp_path: Path, dummy_unc_root: str, write_verdict
) -> None:
    """Office 系ファイルの staging copy ピーク使用量 ≤ 500MB + GC 1h TTL 検証.

    手順 (§3.3.1 step 5-6):
        1. Office 系 50% を state/staging/ に copy → 変換シミュレート (sleep 50ms) → 削除
        2. GC ジョブが mtime 基準で 1 時間超の staging を破棄することを確認
    判定 (§3.3.3):
        - staging copy ピーク ≤ 500 MB → Pass
        - staging GC が機能しない → Fail
    """
    # TODO(spike): 実機で以下を実装:
    #   1. peak_bytes = monitor_staging_size(tmp_path / "staging", duration_sec=60)
    #   2. expired_count = run_gc_job(tmp_path / "staging", ttl_sec=3600)
    #   3. peak_mb ≤ 500 かつ GC が機能していることを検証
    raise NotImplementedError(
        "実機 spike で staging copy + GC 1h TTL の挙動を実装"
    )


# ---------------------------------------------------------------------------
# テスト 4: NFR-S-24 書込違反検出 (即時 Fail 条件)
# ---------------------------------------------------------------------------
def test_no_write_violations(dummy_unc_root: str, write_verdict) -> None:
    """Scanner プロセスが target_root へ WriteFile を発行していないことを確認.

    検証手段 (§3.3.3 注記):
        (i) scripts/lint_storage_readonly.py を CI で実行
        (ii) Scanner プロセスを Process Monitor (procmon.exe) で監視し
            WriteFile / SetFileInformation syscall が 0 件であることを実機検証
    NFR-S-24 違反は即時 Fail, Plan B 不可.
    """
    # TODO(spike): 実機で以下を実装:
    #   1. procmon を fileter (Process=python.exe, Path=dummy_unc_root) で起動
    #   2. Scanner を 60 秒実行
    #   3. procmon ログから WriteFile/SetFileInformation 件数を集計
    #   4. 0 件であることをアサート
    raise NotImplementedError(
        "実機 spike で procmon ログ集計 + WriteFile 0 件検証を実装"
    )
