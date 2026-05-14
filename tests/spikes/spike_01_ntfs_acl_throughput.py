"""Spike 01: NTFS GetEffectiveRightsFromAcl スループット.

目的:
    `NtfsAclProvider` (NFR-C-08) のコア API `win32security.GetEffectiveRightsFromAcl`
    のスループットが想定並列度 (1/10/50/100) で NFR-P-04/05/11 の予算配分に
    耐えるかを検証する.

NFR 対応:
    - NFR-P-04 (10 万ファイル × 1 ユーザ可視 Bitmap 構築 ≤ 200ms)
    - NFR-P-05 (1,000 ファイル差分 30 秒)
    - NFR-P-11 (ACL 段予算 50ms)
    - NFR-C-08 (`NtfsAclProvider` 具象)

合格基準 (05_poc_spike_plan.md §3.1.3):
    Pass: 全並列度で期待 elapsed 内、100 並列でエラー率 < 0.1%
    Conditional Pass: 100 並列で期待 ±20% (~ 1.0 秒)、エラー率 < 0.5%, GIL 競合説明可能
    Fail: 100 並列で 2.0 秒超 / エラー率 ≥ 1% / RSS が 500MB 超

Plan B (§3.1.4):
    B-1: ProcessPoolExecutor 切替 (GIL 回避)
    B-2: LookupAccountSidW + AuthzAccessCheck 直接呼出
    B-3: NFR-P-05 を 1,000 ファイル 60 秒に緩和
    B-4: all-or-nothing 評価 → サンプリング + 楽観 cache に変更

統計プロトコル: §2.4 #3 - N ≥ 90 (スループット主体、p95 評価ではない)
"""

from __future__ import annotations

import pytest

try:
    import win32security  # type: ignore
    import ntsecuritycon  # type: ignore

    PYWIN32_AVAILABLE = True
except ImportError:
    PYWIN32_AVAILABLE = False

pytestmark = [
    pytest.mark.spike,
    pytest.mark.slow,
    pytest.mark.skipif(not PYWIN32_AVAILABLE, reason="pywin32 必須 (Windows 実機のみ)"),
]


# ---------------------------------------------------------------------------
# 実装本体 (実機で肉付け)
# ---------------------------------------------------------------------------
def get_effective_rights(path: str, sid_str: str) -> int:
    """NTFS Effective Rights を取得し READ_DATA フラグを bit 抽出.

    TODO(spike): 実機 Windows Server 2022 で以下を実装:
        sd = win32security.GetFileSecurity(path, win32security.DACL_SECURITY_INFORMATION)
        dacl = sd.GetSecurityDescriptorDacl()
        sid = win32security.ConvertStringSidToSid(sid_str)
        trustee = {
            "TrusteeForm": win32security.TRUSTEE_IS_SID,
            "TrusteeType": win32security.TRUSTEE_IS_USER,
            "Identifier": sid,
        }
        rights = win32security.GetEffectiveRightsFromAcl(dacl, trustee)
        return rights & ntsecuritycon.FILE_GENERIC_READ
    """
    raise NotImplementedError("実機 spike で pywin32 を用いて実装")


# ---------------------------------------------------------------------------
# テスト 1: 並列度別スループット (§3.1.1 メイン計測)
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_01_throughput")
@pytest.mark.parametrize("parallelism", [1, 10, 50, 100])
def test_ntfs_acl_throughput(
    benchmark,
    parallelism: int,
    dummy_paths_10k: list[str],
    test_sid: str,
    write_verdict,
) -> None:
    """1 万ファイルに対し並列度 P で Effective Rights を取得."""

    def task() -> int:
        # TODO(spike): 実機で以下を実装:
        #   from concurrent.futures import ThreadPoolExecutor
        #   with ThreadPoolExecutor(max_workers=parallelism) as ex:
        #       results = list(ex.map(lambda p: get_effective_rights(p, test_sid),
        #                             dummy_paths_10k))
        #   return len(results)
        raise NotImplementedError("実機 spike で ThreadPoolExecutor 並列化を実装")

    # warmup 3 回 (計測前)
    # for _ in range(3):
    #     task()

    result = benchmark.pedantic(task, rounds=30, iterations=1, warmup_rounds=3)

    # 期待 total elapsed (§3.1.2)
    expected_max_sec = {1: 22.0, 10: 3.0, 50: 1.0, 100: 0.8}[parallelism]
    elapsed_sec = benchmark.stats.stats.median

    # 合否判定 (§3.1.3)
    if parallelism == 100 and elapsed_sec > 2.0:
        verdict = "fail"
    elif elapsed_sec <= expected_max_sec:
        verdict = "pass"
    elif elapsed_sec <= expected_max_sec * 1.2:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="01",
        verdict=verdict,
        metrics={
            "parallelism": parallelism,
            "elapsed_median_sec": elapsed_sec,
            "files": 10000,
        },
        threshold={"target_sec": expected_max_sec, "operator": "<="},
        rationale=(
            f"並列度 {parallelism} で elapsed={elapsed_sec:.2f}s, "
            f"閾値 {expected_max_sec}s (§3.1.2 期待表)"
        ),
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-1" if verdict == "conditional" else None,
    )
    assert verdict != "fail", (
        f"Spike 01 Fail (parallelism={parallelism}): "
        f"{elapsed_sec:.2f}s > {expected_max_sec}s"
    )


# ---------------------------------------------------------------------------
# テスト 2: 可視 Bitmap 構築統合シナリオ (§3.1.6 サブベンチ・v0.2 新規)
# ---------------------------------------------------------------------------
@pytest.mark.benchmark(group="spike_01_bitmap_build")
def test_visible_bitmap_build_l2_hit(
    benchmark,
    dummy_paths_100k: list[str],
    test_sid: str,
    write_verdict,
) -> None:
    """L2 ヒット時の Bitmap 構築 p95 ≤ 50ms (NFR-P-11 ACL 段予算).

    手順 (§3.1.6):
        1. --files 100000 --users 1 --visibility-rate 0.5 投入
        2. acl_cache (L2 SQLite) を事前 populate (L2 ヒット前提)
        3. build_visible_bitmap(sid) を 200 試行で p95 測定
    """

    def task():
        # TODO(spike): 実機で以下を実装:
        #   from pyroaring import BitMap
        #   conn = sqlite3.connect("state/spike_fixtures/acl_cache.db")
        #   rows = conn.execute(
        #       "SELECT file_id FROM acl_cache WHERE sid = ? AND can_read = 1",
        #       (test_sid,),
        #   ).fetchall()
        #   return BitMap(r[0] for r in rows)
        raise NotImplementedError("実機 spike で L2 SQLite SELECT + BitMap 構築を実装")

    result = benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)

    # p95 抽出 (pytest-benchmark の data リストから)
    data = sorted(benchmark.stats.stats.data)
    p95_sec = data[int(len(data) * 0.95)] if data else float("inf")
    p95_ms = p95_sec * 1000

    # 合否判定 (§3.1.6)
    if p95_ms <= 50:
        verdict = "pass"
    elif p95_ms <= 80:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="01_bitmap",
        verdict=verdict,
        metrics={"p95_ms": p95_ms, "n_samples": len(data)},
        threshold={"target_ms": 50, "operator": "<="},
        rationale=f"L2 ヒット時 Bitmap 構築 p95={p95_ms:.1f}ms (閾値 50ms / §3.1.6)",
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-1" if verdict == "conditional" else None,
    )
    assert verdict != "fail", f"Spike 01 Bitmap Fail: p95={p95_ms:.1f}ms > 100ms"
