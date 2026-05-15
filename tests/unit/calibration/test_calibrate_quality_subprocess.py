"""calibrate_quality.py を tests/ 不在環境で起動できることを検証する (Round 2 C-1)。

DR Round 2 C-1: 本番環境で ``scripts/calibrate_quality.py`` を実行した際に
``tests/`` ディレクトリが存在しなくても動作することを確認する。
``tests.benchmark.metrics`` への参照が src/feature_locator 経由に逆転している
ことを subprocess + 一時ディレクトリで verify する。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.slow
def test_calibrate_quality_runs_without_tests_dir(tmp_path: Path) -> None:
    """tests/ を含まない最小コピーで calibrate_quality.py を起動できる。"""
    # 1) 最小コピー: scripts + src + tests/fixtures + pyproject + requirements
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    for sub in ("scripts", "src"):
        shutil.copytree(_REPO_ROOT / sub, sandbox / sub)
    # gold-set YAML のみ取り込む (tests/ 配下のため明示コピー)
    fixtures_dst = sandbox / "fixtures"
    fixtures_dst.mkdir()
    shutil.copy(
        _REPO_ROOT / "tests/fixtures/classifier_goldset.yaml",
        fixtures_dst / "classifier_goldset.yaml",
    )

    # 2) サンドボックス側に tests/ ディレクトリが無いことを確認 (本テストの前提)
    assert not (sandbox / "tests").exists(), (
        "sandbox should not contain tests/; Round 2 C-1 の前提が崩れている"
    )

    # 3) 起動
    env = {
        "PYTHONPATH": str(sandbox / "src"),
        "FL_AZURE_OPENAI_API_KEY": "dummy",  # 念のため (本コマンドは不要)
        "PATH": _safe_path_env(),
        "FL_BENCHMARK_DIR": str(sandbox / "_bench_out"),
    }
    cmd = [
        sys.executable,
        str(sandbox / "scripts/calibrate_quality.py"),
        "--goldset",
        str(fixtures_dst / "classifier_goldset.yaml"),
        "--profile",
        "light",
        "--dry-run",
    ]
    result = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(sandbox),
    )

    # exit 0/1 (strict なし、calibration 失敗してもよい) なら OK。
    # 重要なのは "ModuleNotFoundError: No module named 'tests'" が出ないこと。
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    assert "ModuleNotFoundError" not in combined, combined
    assert "No module named 'tests'" not in combined, combined
    # 想定外の SystemError / 構造エラーも検出
    assert result.returncode in (0, 1), (
        f"unexpected exit code={result.returncode}\nSTDOUT:{result.stdout}\n"
        f"STDERR:{result.stderr}"
    )


def _safe_path_env() -> str:
    """Windows でも必要最小限の PATH を返す (env={} で実行すると Python が動かないため)。"""
    import os

    return os.environ.get("PATH", "")
