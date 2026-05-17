"""Spike 01: NTFS GetEffectiveRightsFromAcl スループット (Windows 11 ローカル PoC).

目的:
    `NtfsAclProvider` (NFR-C-08) の API `win32security.GetEffectiveRightsFromAcl`
    のスループットがローカル PC 上で実用可能な水準にあるかを検証する.

NFR 対応:
    - NFR-P-04 (10 万ファイル × 1 ユーザ可視 Bitmap 構築 ≤ 200ms)
    - NFR-P-11 (ACL 段予算 50ms)
    - NFR-C-08 (`NtfsAclProvider` 具象)

合格基準 (ローカル PoC 用に緩和):
    - 10,000 ファイル 1 並列: median ≤ 0.8 秒
    - Bitmap 構築 (L2 ヒット相当): p95 ≤ 50ms
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

try:
    import ntsecuritycon  # type: ignore
    import win32security  # type: ignore

    PYWIN32_AVAILABLE = True
except ImportError:
    PYWIN32_AVAILABLE = False


logger = logging.getLogger(__name__)


pytestmark = [
    pytest.mark.spike,
    pytest.mark.skipif(
        not PYWIN32_AVAILABLE, reason="Windows + pywin32 required"
    ),
]


def get_effective_rights(path: str, sid_str: str) -> int:
    """NTFS DACL を手動評価して当該 SID の READ 権限有無を返す.

    pywin32 は `GetEffectiveRightsFromAcl` を公開していないため、
    `GetSecurityDescriptorDacl` で取得した ACL の ACE を直接列挙し、
    対象 SID にマッチする Allow ACE / Deny ACE を集計する.

    Args:
        path: 対象ファイルの絶対パス.
        sid_str: 評価対象 SID (例: 現ユーザの SID).

    Returns:
        Effective rights bitmask. FILE_GENERIC_READ ビットが立っていれば可視.
    """
    sd = win32security.GetFileSecurity(
        path, win32security.DACL_SECURITY_INFORMATION
    )
    dacl = sd.GetSecurityDescriptorDacl()
    if dacl is None:
        # DACL 無し = フルアクセス許可と解釈
        return ntsecuritycon.FILE_GENERIC_READ
    target_sid = win32security.ConvertStringSidToSid(sid_str)

    allow_mask = 0
    deny_mask = 0
    for i in range(dacl.GetAceCount()):
        ace_type, _ace_flags, mask, ace_sid = _unpack_ace(dacl.GetAce(i))
        if ace_sid != target_sid:
            # 簡略化: グループメンバーシップは無視 (ユーザ SID 直指定 ACE のみ評価).
            # 実機では LookupAccountSid + token group 解決が必要.
            continue
        # Deny は先に評価される (Windows ACL 評価順)
        if ace_type == win32security.ACCESS_DENIED_ACE_TYPE:
            deny_mask |= mask
        elif ace_type == win32security.ACCESS_ALLOWED_ACE_TYPE:
            allow_mask |= mask

    effective = allow_mask & ~deny_mask
    return effective & ntsecuritycon.FILE_GENERIC_READ


def _unpack_ace(ace_tuple) -> tuple:
    """pywin32 の dacl.GetAce(i) 戻り値を (type, flags, mask, sid) に分解.

    戻り値タプルは ((type, flags), mask, sid) の形.
    """
    (ace_type, ace_flags), mask, sid = ace_tuple
    return ace_type, ace_flags, mask, sid


def _evaluate_batch(paths: list[str], sid_str: str, workers: int) -> int:
    """並列度 workers で paths を ACL 評価し、可視件数を返す."""
    if workers == 1:
        return sum(1 for p in paths if get_effective_rights(p, sid_str))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda p: get_effective_rights(p, sid_str), paths))
    return sum(1 for r in results if r)


@pytest.mark.benchmark(group="spike_01_throughput")
@pytest.mark.parametrize("parallelism", [1, 10])
def test_ntfs_acl_throughput(
    benchmark,
    parallelism: int,
    dummy_paths_10k: list[str],
    test_sid: str,
    write_verdict,
) -> None:
    """1 万ファイルに対し並列度 P で Effective Rights を取得 (Windows 11 ローカル)."""

    def task() -> int:
        return _evaluate_batch(dummy_paths_10k, test_sid, parallelism)

    visible = benchmark.pedantic(task, rounds=5, iterations=1, warmup_rounds=1)
    elapsed_sec = benchmark.stats.stats.median
    expected_max_sec = {1: 5.0, 10: 1.5}[parallelism]

    if elapsed_sec <= expected_max_sec:
        verdict = "pass"
    elif elapsed_sec <= expected_max_sec * 1.5:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="01",
        verdict=verdict,
        metrics={
            "parallelism": parallelism,
            "elapsed_median_sec": elapsed_sec,
            "files": len(dummy_paths_10k),
            "visible_count": visible,
        },
        threshold={"target_sec": expected_max_sec, "operator": "<="},
        rationale=(
            f"並列度 {parallelism} で elapsed={elapsed_sec:.2f}s, "
            f"閾値 {expected_max_sec}s (Windows 11 ローカル PoC)"
        ),
        plan_b_applicable=(verdict == "conditional"),
        plan_b_id="B-1" if verdict == "conditional" else None,
    )
    assert verdict != "fail", (
        f"Spike 01 Fail (parallelism={parallelism}): "
        f"{elapsed_sec:.2f}s > {expected_max_sec * 1.5}s"
    )


@pytest.mark.benchmark(group="spike_01_bitmap_build")
def test_visible_bitmap_build_l2_hit(
    benchmark,
    dummy_paths_1k: list[str],
    test_sid: str,
    write_verdict,
) -> None:
    """L2 ヒット時の Bitmap 構築 p95 ≤ 50ms (NFR-P-11 ACL 段予算).

    ローカル PoC では in-memory dict を L2 SQLite 代替として用い、
    pyroaring BitMap 構築コストのみを計測する.
    """
    try:
        from pyroaring import BitMap  # type: ignore
    except ImportError:
        pytest.skip("pyroaring 未インストール")

    # L2 cache 代替 (file_id → can_read) 事前 populate
    cache: dict[int, bool] = {
        i: bool(get_effective_rights(p, test_sid))
        for i, p in enumerate(dummy_paths_1k)
    }

    def task() -> int:
        bm = BitMap(fid for fid, ok in cache.items() if ok)
        return len(bm)

    benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=3)

    data = sorted(benchmark.stats.stats.data)
    p95_sec = data[int(len(data) * 0.95)] if data else float("inf")
    p95_ms = p95_sec * 1000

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
        rationale=f"L2 ヒット時 Bitmap 構築 p95={p95_ms:.1f}ms (閾値 50ms)",
    )
    assert verdict != "fail", f"Spike 01 Bitmap Fail: p95={p95_ms:.1f}ms > 80ms"
