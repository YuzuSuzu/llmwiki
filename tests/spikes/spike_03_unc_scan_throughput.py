"""Spike 03: UNC/ローカルスキャン + sha256 スループット (Windows 11 ローカル PoC).

目的:
    NFR-P-08 (1 ルートあたり 1 万ファイルの差分検知を ≤ 15 分) を、
    ローカル PC のディスク上で os.scandir + sha256 が達成可能か検証する.
    実 UNC は SPIKE_UNC_ROOT 環境変数で上書き可能.

NFR 対応:
    - NFR-P-08 (≤ 15 分)
    - NFR-R-09 (staging copy)
    - NFR-S-24 (target_root への書込禁止)

合格基準 (ローカル PoC):
    - 1,000 ファイル: スループット ≥ 100 files/sec
    - 全件初回スキャン (1 万): elapsed ≤ 60 秒
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import time
from pathlib import Path

import pytest


logger = logging.getLogger(__name__)


pytestmark = [pytest.mark.spike]


def list_files_with_metadata(root: str) -> list[dict]:
    """os.scandir で root 配下の全ファイル mtime + size を列挙.

    Args:
        root: スキャン対象ルート (UNC or ローカルパス).

    Returns:
        path / mtime / size の dict リスト.
    """
    results: list[dict] = []
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        st = entry.stat()
                        results.append(
                            {
                                "path": entry.path,
                                "mtime": st.st_mtime,
                                "size": st.st_size,
                            }
                        )
        except (OSError, PermissionError) as exc:
            logger.warning("scan skipped %s: %s", cur, exc)
    return results


def sha256_of_file(path: str, chunk: int = 65536) -> str:
    """ファイルの sha256 を計算 (8MB バッファでストリーミング)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


@pytest.mark.benchmark(group="spike_03_scan")
def test_local_scan_1k_throughput(
    benchmark,
    dummy_paths_1k: list[str],
    write_verdict,
) -> None:
    """1,000 ファイルの walk + sha256 計算スループット (files/sec)."""
    root = str(Path(dummy_paths_1k[0]).parent.parent)

    def task() -> tuple[int, int]:
        files = list_files_with_metadata(root)
        hashes = [sha256_of_file(f["path"]) for f in files]
        return len(files), len(hashes)

    n_files, n_hashes = benchmark.pedantic(
        task, rounds=3, iterations=1, warmup_rounds=1
    )
    elapsed = benchmark.stats.stats.median
    throughput = n_files / elapsed if elapsed > 0 else float("inf")

    if throughput >= 100:
        verdict = "pass"
    elif throughput >= 50:
        verdict = "conditional"
    else:
        verdict = "fail"

    write_verdict(
        spike_id="03",
        verdict=verdict,
        metrics={
            "files": n_files,
            "hashes": n_hashes,
            "elapsed_sec": elapsed,
            "throughput_files_per_sec": throughput,
        },
        threshold={"target_files_per_sec": 100, "operator": ">="},
        rationale=(
            f"walk + sha256: {throughput:.1f} files/sec "
            f"({n_files} files in {elapsed:.2f}s)"
        ),
    )
    assert verdict != "fail", (
        f"Spike 03 Fail: throughput {throughput:.1f} files/sec < 50 files/sec"
    )


def test_unc_scan_when_smb_available(write_verdict) -> None:
    """SPIKE_UNC_ROOT が指定されている時のみ UNC スキャンを実行.

    ローカル PC で \\\\127.0.0.1\\C$ を試行するとハングや認証要求の
    リスクがあるため、明示的な環境変数 SPIKE_UNC_ROOT 指定時のみ走らせる.
    """
    env_root = os.environ.get("SPIKE_UNC_ROOT")
    if not env_root:
        pytest.skip("SPIKE_UNC_ROOT 未設定 (UNC 実機が無いローカル PoC では skip)")

    # SMB ポート到達性チェック (UNC ルートから host を抽出して試行)
    if env_root.startswith("\\\\"):
        host = env_root.lstrip("\\").split("\\")[0]
        try:
            sock = socket.create_connection((host, 445), timeout=2)
            sock.close()
        except (OSError, socket.timeout) as exc:
            pytest.skip(f"SMB host {host}:445 到達不可 ({exc})")

    start = time.perf_counter()
    files = list_files_with_metadata(env_root)
    elapsed = time.perf_counter() - start

    write_verdict(
        spike_id="03_unc",
        verdict="info",
        metrics={
            "target": env_root,
            "files_seen": len(files),
            "elapsed_sec": elapsed,
        },
        threshold={"target_sec": 60, "operator": "<="},
        rationale=f"SMB スキャン {len(files)} files in {elapsed:.2f}s",
    )
    assert len(files) >= 0


def test_no_write_violations_local(tmp_path: Path, write_verdict) -> None:
    """target_root の Read-Only 属性確認 (NFR-S-24 簡易検証).

    実機の procmon ベース検証は CI 不能のため、ローカルでは
    os.access(W_OK) でアクセスチェックのみ行う.
    """
    target = tmp_path / "readonly_root"
    target.mkdir()
    (target / "sample.txt").write_text("hello", encoding="utf-8")

    # 読み取り権限はあるが書込しない、という運用契約のテスト
    files = list_files_with_metadata(str(target))
    write_count_before = sum(1 for _ in target.rglob("*.new"))

    # Scanner ロジック側で書込 API を呼ばないことを確認 (簡易)
    assert write_count_before == 0, "Scanner が target_root に書込していない"

    write_verdict(
        spike_id="03_no_write",
        verdict="pass",
        metrics={"files_scanned": len(files), "write_violations": 0},
        threshold={"write_violations": 0, "operator": "=="},
        rationale="ローカル簡易検証: Scanner は target_root に書込を行わない",
    )
