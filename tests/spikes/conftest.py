"""スパイク共通フィクスチャ (Windows 11 ローカル PC 動作版).

参照: doc/output/05_poc_spike_plan.md §2.5 ダミーデータ生成 / 付録 A.1 共通フィクスチャ

本 conftest は `tests/spikes/` 配下のスパイクテストでのみ使用される。
Windows Server 2022 / AD / 物理 UNC サーバが無い前提で、現状の Windows 11 PC
だけで PoC を完走できるよう、ローカルパスベースのダミーデータを生成する。
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from collections.abc import Callable
from pathlib import Path

import pytest

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# セッション固定: 乱数シード (NFR-M-12 整合 / §2.4 #6 再現性)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def fix_seeds() -> None:
    """乱数シード固定. PYTHONHASHSEED は pytest 起動前に設定すること推奨."""
    random.seed(42)
    try:
        import numpy as np  # type: ignore

        np.random.seed(42)
    except ImportError:
        pass
    os.environ.setdefault("PYTHONHASHSEED", "0")


# ---------------------------------------------------------------------------
# 結果出力ディレクトリ (§2.6 結果フォーマット)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def spike_results_dir() -> Path:
    """spike_results/ ディレクトリ. 環境変数 SPIKE_RESULTS_DIR で上書き可."""
    base = Path(os.environ.get("SPIKE_RESULTS_DIR", "spike_results"))
    base.mkdir(parents=True, exist_ok=True)
    return base


# ---------------------------------------------------------------------------
# verdict.json 書き出しヘルパ (§2.6 v0.3 スキーマ)
# ---------------------------------------------------------------------------
@pytest.fixture
def write_verdict(spike_results_dir: Path) -> Callable[..., None]:
    """verdict.json 書き出し (§2.6 v0.3 スキーマ準拠)."""

    def _write(
        spike_id: str,
        verdict: str,
        metrics: dict,
        threshold: dict,
        rationale: str,
        plan_b_applicable: bool = False,
        plan_b_id: str | None = None,
        requires_requirement_change: bool = False,
        requires_arch_change: bool = False,
    ) -> None:
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        out_dir = spike_results_dir / spike_id / timestamp
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "spike_id": spike_id,
            "verdict": verdict,
            "metrics": metrics,
            "threshold": threshold,
            "rationale": rationale,
            "plan_b_applicable": plan_b_applicable,
            "plan_b_id": plan_b_id,
            "requires_requirement_change": requires_requirement_change,
            "requires_arch_change": requires_arch_change,
            "operator": os.environ.get("SPIKE_OPERATOR", "local-poc"),
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "re_execution_count": 0,
            "previous_verdict_id": None,
        }
        (out_dir / "verdict.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        logger.info("verdict written: %s verdict=%s", spike_id, verdict)

    return _write


# ---------------------------------------------------------------------------
# 現ユーザ SID 取得 (Windows 11 ローカル PoC 用)
# ---------------------------------------------------------------------------
@pytest.fixture
def current_user_sid() -> str:
    """現ユーザの SID を取得. Windows + pywin32 必須.

    実機 AD SID 無しでも動かせるよう、ログイン中のローカルアカウント SID を返す.
    """
    try:
        import win32api  # type: ignore
        import win32security  # type: ignore
    except ImportError:
        pytest.skip("pywin32 未インストール (Windows ローカル PC 必須)")

    user_name = win32api.GetUserName()
    sid, _, _ = win32security.LookupAccountName(None, user_name)
    sid_str = win32security.ConvertSidToStringSid(sid)
    return sid_str


@pytest.fixture
def test_sid(current_user_sid: str) -> str:
    """テスト SID. 環境変数 SPIKE_TEST_SID 優先、無ければ現ユーザ SID."""
    sid = os.environ.get("SPIKE_TEST_SID")
    return sid if sid else current_user_sid


# ---------------------------------------------------------------------------
# ローカルダミーファイル生成 (tmp_path ベース)
# ---------------------------------------------------------------------------
def _generate_dummy_files(root: Path, count: int) -> list[str]:
    """tmp_path 配下に count 個の空ファイルを生成し、絶対パス文字列リストを返す.

    フォルダを 1000 ファイルごとに分割しスキャン時の os.scandir を意識した
    現実的な階層構造にする.
    """
    paths: list[str] = []
    for i in range(count):
        subdir = root / f"bucket_{i // 1000:04d}"
        subdir.mkdir(parents=True, exist_ok=True)
        p = subdir / f"file_{i:06d}.txt"
        # 軽量に keep する: 短い token 付き
        p.write_text(f"feature token_{i % 100} sample content", encoding="utf-8")
        paths.append(str(p))
    return paths


@pytest.fixture
def dummy_paths_100(tmp_path: Path) -> list[str]:
    """100 ファイル分のローカルパス."""
    return _generate_dummy_files(tmp_path, 100)


@pytest.fixture
def dummy_paths_1k(tmp_path: Path) -> list[str]:
    """1,000 ファイル分のローカルパス."""
    return _generate_dummy_files(tmp_path, 1000)


@pytest.fixture
def dummy_paths_10k(tmp_path: Path) -> list[str]:
    """10,000 ファイル分のローカルパス (ACL は OS の継承既定値のみ)."""
    return _generate_dummy_files(tmp_path, 10000)


@pytest.fixture
def dummy_paths_100k(tmp_path: Path) -> list[str]:
    """10 万ファイル. Windows 11 PC では生成だけで重いので、
    必要なら SPIKE_LARGE_CORPUS=1 を要求.

    既定では skip し、軽量代替として 10,000 ファイルを返す.
    """
    if os.environ.get("SPIKE_LARGE_CORPUS") != "1":
        pytest.skip(
            "100k ファイル生成は SPIKE_LARGE_CORPUS=1 で明示有効化が必要 "
            "(Windows 11 PC では生成だけで 1-2 分かかる)"
        )
    return _generate_dummy_files(tmp_path, 100_000)


# ---------------------------------------------------------------------------
# ローカル UNC ルート ($C ドライブ admin share)
# ---------------------------------------------------------------------------
@pytest.fixture
def dummy_unc_root(tmp_path: Path) -> str:
    """ローカル PC で動かす UNC ライク ルート.

    優先順位:
        1. 環境変数 SPIKE_UNC_ROOT (実 UNC を指定)
        2. \\\\127.0.0.1\\C$\\<tmp> (admin share, 管理者権限必要)
        3. tmp_path フォールバック (UNC でない通常パス)
    """
    env_root = os.environ.get("SPIKE_UNC_ROOT")
    if env_root:
        return env_root
    return str(tmp_path)


@pytest.fixture
def fake_clock():
    """テスト用 Clock Port (DR2 Critical 3)."""

    class FakeClock:
        def __init__(self, start: float = 0.0) -> None:
            self._now = start

        def now(self) -> float:
            return self._now

        def advance(self, dt: float) -> None:
            self._now += dt

    return FakeClock()
