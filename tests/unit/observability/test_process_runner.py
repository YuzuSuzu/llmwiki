"""process_runner.py テスト (T24-BF / TR-INC-20)。

検証ポイント:
1. 正常終了 (returncode=0) では incident emit されない
2. Windows クラッシュコード (0xC0000005 等) で PROCESS_CRASH emit
3. POSIX signal (-11 SIGSEGV 等) で PROCESS_CRASH emit
4. TimeoutExpired で TIMEOUT signature emit + raise
5. 通常の non-zero exit (1, 2) は emit しない (呼出側判断)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from feature_locator.observability.process_runner import (
    _WINDOWS_CRASH_CODES,
    _classify_returncode,
    run_with_crash_detection,
)


def _read_incidents(log_path: Path) -> list[dict]:
    if not log_path.exists():
        return []
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.fixture
def incident_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """テスト用に INCIDENT_LOG_PATH を一時 path に向ける。"""
    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"
    monkeypatch.setenv("INCIDENT_LOG_PATH", str(log_path))
    # シングルトンキャッシュをリセット
    import feature_locator.observability.incident_logger as il
    il._default_logger = None
    return log_path


# ============================================================
# _classify_returncode
# ============================================================


def test_classify_returncode_normal_exit() -> None:
    """正常終了 (0) は crash 扱いしない。"""
    is_crash, sig = _classify_returncode(0)
    assert is_crash is False
    assert sig is None


def test_classify_returncode_normal_non_zero() -> None:
    """通常の非ゼロ (1, 2) は crash 扱いしない。"""
    for rc in [1, 2, 127]:
        is_crash, sig = _classify_returncode(rc)
        assert is_crash is False, f"returncode={rc} は crash ではないはず"


def test_classify_returncode_windows_access_violation() -> None:
    """0xC0000005 (ACCESS_VIOLATION) は crash 扱い。"""
    is_crash, sig = _classify_returncode(0xC0000005)
    assert is_crash is True
    assert sig == "ACCESS_VIOLATION"


def test_classify_returncode_windows_stack_overflow() -> None:
    """0xC00000FD (STACK_OVERFLOW) も crash 扱い。"""
    is_crash, sig = _classify_returncode(0xC00000FD)
    assert is_crash is True
    assert sig == "STACK_OVERFLOW"


def test_classify_returncode_posix_sigsegv() -> None:
    """POSIX SIGSEGV (-11) は crash 扱い。"""
    is_crash, sig = _classify_returncode(-11)
    assert is_crash is True
    assert sig == "SIGSEGV"


def test_classify_returncode_signed_unsigned_handled() -> None:
    """Windows のクラッシュコードが Python 上 signed int で来ても判定する。"""
    # 0xC0000005 を Python signed int として渡す (実際は subprocess は unsigned で返す)
    signed = -1073741819  # = 0xC0000005 as signed 32bit
    is_crash, sig = _classify_returncode(signed)
    # & 0xFFFFFFFF で unsigned 化されるので判定可
    assert is_crash is True
    assert sig == "ACCESS_VIOLATION"


# ============================================================
# run_with_crash_detection
# ============================================================


def test_normal_exit_no_incident(incident_log: Path) -> None:
    """exit 0 で incident は emit されない。"""
    result = run_with_crash_detection(
        [sys.executable, "-c", "print('ok')"],
        source="test.normal",
        timeout=10,
    )
    assert result.returncode == 0
    assert _read_incidents(incident_log) == []


def test_normal_non_zero_no_incident(incident_log: Path) -> None:
    """exit 1 (通常のエラー) でも incident emit しない (呼出側判断)。"""
    result = run_with_crash_detection(
        [sys.executable, "-c", "import sys; sys.exit(2)"],
        source="test.non_zero",
        timeout=10,
    )
    assert result.returncode == 2
    assert _read_incidents(incident_log) == []


def test_timeout_emits_incident_and_raises(incident_log: Path) -> None:
    """TimeoutExpired で PROCESS_CRASH (TIMEOUT) emit + raise。"""
    with pytest.raises(subprocess.TimeoutExpired):
        run_with_crash_detection(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            source="test.timeout",
            timeout=1,
        )
    records = _read_incidents(incident_log)
    assert len(records) == 1
    assert records[0]["category"] == "process_crash"
    assert records[0]["severity"] == "critical"
    assert records[0]["detail"]["signature"] == "TIMEOUT"


def test_oserror_emits_incident_and_raises(incident_log: Path) -> None:
    """実行ファイル不在 (FileNotFoundError) で PROCESS_CRASH emit + raise。"""
    with pytest.raises(OSError):
        run_with_crash_detection(
            ["this_executable_does_not_exist_xyz_12345"],
            source="test.os_error",
            timeout=5,
        )
    records = _read_incidents(incident_log)
    assert len(records) == 1
    assert records[0]["category"] == "process_crash"
    assert records[0]["detail"]["signature"] == "OS_ERROR"


def test_check_true_raises_called_process_error(incident_log: Path) -> None:
    """check=True かつ non-zero exit で CalledProcessError raise。"""
    with pytest.raises(subprocess.CalledProcessError):
        run_with_crash_detection(
            [sys.executable, "-c", "import sys; sys.exit(3)"],
            source="test.check",
            timeout=10,
            check=True,
        )
    # 通常の non-zero は incident emit しない
    assert _read_incidents(incident_log) == []


def test_crash_signatures_are_complete() -> None:
    """主要 Windows クラッシュコードがマップされている。"""
    expected = [0xC0000005, 0xC00000FD, 0xC0000094, 0xC0000409]
    for code in expected:
        assert code in _WINDOWS_CRASH_CODES
