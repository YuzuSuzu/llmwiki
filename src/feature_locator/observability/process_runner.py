"""PROCESS_CRASH 検知 subprocess wrapper (T24-BF / TR-INC-20)。

子プロセスの異常終了 (Windows 例外 / signal / timeout) を検出し、
:class:`Category.PROCESS_CRASH` の incident を emit する。

検出パターン:

1. **Windows クラッシュコード** (returncode が 0xC0000005 等の NTSTATUS):
   - 0xC0000005 ACCESS_VIOLATION
   - 0xC0000094 INTEGER_DIVIDE_BY_ZERO
   - 0xC00000FD STACK_OVERFLOW
   - 0xC0000374 HEAP_CORRUPTION
   - 0xC0000409 STACK_BUFFER_OVERRUN
   - 0xC000041D FATAL_USER_CALLBACK_EXCEPTION
   - 0xC0000142 DLL_INIT_FAILED
2. **POSIX signal** (returncode が負数 = -SIGNAL):
   - -11 SIGSEGV / -6 SIGABRT / -9 SIGKILL / -15 SIGTERM
3. **TimeoutExpired**: subprocess.run の timeout 超過
4. **OSError**: 実行ファイル不在 / 権限不足

通常の non-zero exit (例: 1) は呼出側のビジネスロジック判断なので、
本 wrapper は **クラッシュ系のみ** を incident 化する。

使い方::

    from feature_locator.observability.process_runner import run_with_crash_detection

    result = run_with_crash_detection(
        ["codex", "exec", ...],
        source="codex_cli_adapter.generate",
        timeout=120,
    )
    # result は subprocess.CompletedProcess。crash 時は incident 自動 emit + raise
"""

from __future__ import annotations

import logging
import subprocess
from typing import Sequence

logger = logging.getLogger(__name__)


#: Windows クラッシュコード (NTSTATUS) → 人間可読名のマップ。
#: 32bit unsigned NTSTATUS と Python の signed int の差は ``& 0xFFFFFFFF`` で吸収。
_WINDOWS_CRASH_CODES: dict[int, str] = {
    0xC0000005: "ACCESS_VIOLATION",
    0xC0000094: "INTEGER_DIVIDE_BY_ZERO",
    0xC00000FD: "STACK_OVERFLOW",
    0xC0000374: "HEAP_CORRUPTION",
    0xC0000409: "STACK_BUFFER_OVERRUN",
    0xC000041D: "FATAL_USER_CALLBACK_EXCEPTION",
    0xC0000142: "DLL_INIT_FAILED",
    0xC000013A: "CONTROL_C_EXIT",
    0xC0000135: "DLL_NOT_FOUND",
    0xC0000139: "ENTRYPOINT_NOT_FOUND",
}


#: POSIX signal (負数 returncode) → 人間可読名。
_POSIX_SIGNAL_NAMES: dict[int, str] = {
    -6: "SIGABRT",
    -8: "SIGFPE",
    -9: "SIGKILL",
    -11: "SIGSEGV",
    -13: "SIGPIPE",
    -14: "SIGALRM",
    -15: "SIGTERM",
}


def _classify_returncode(returncode: int) -> tuple[bool, str | None]:
    """returncode を分類する。

    Returns:
        ``(is_crash, signature_name)``。is_crash=True なら incident 対象。
    """
    # Windows クラッシュコード (returncode は Python 上 signed int で来るが
    # 0xC0000005 等の高位ビット立った値は負数になる場合もある → unsigned 化)
    unsigned = returncode & 0xFFFFFFFF
    if unsigned in _WINDOWS_CRASH_CODES:
        return True, _WINDOWS_CRASH_CODES[unsigned]

    # POSIX signal (負数 returncode = -SIGNAL)
    if returncode < 0 and returncode in _POSIX_SIGNAL_NAMES:
        return True, _POSIX_SIGNAL_NAMES[returncode]

    return False, None


def _emit_crash_incident(
    *,
    cmd_preview: str,
    source: str,
    signature: str | None,
    returncode: int | None,
    timeout_sec: float | None,
    exc_type: str | None,
    stderr_tail: str | None,
) -> None:
    """PROCESS_CRASH incident を emit する (best-effort)。"""
    try:
        from feature_locator.observability import (
            Category,
            Severity,
            emit_incident,
        )
        emit_incident(
            severity=Severity.CRITICAL,
            category=Category.PROCESS_CRASH,
            title=(
                f"子プロセスがクラッシュ ({signature})"
                if signature
                else "子プロセスが異常終了"
            ),
            detail={
                "cmd_preview": cmd_preview[:300],
                "signature": signature,
                "returncode": returncode,
                "returncode_hex": (
                    f"0x{returncode & 0xFFFFFFFF:08X}"
                    if returncode is not None
                    else None
                ),
                "timeout_sec": timeout_sec,
                "exc_type": exc_type,
                "stderr_tail": (stderr_tail or "")[-500:],
            },
            source=source,
            dedupe_key=f"process_crash|{source}|{signature or 'unknown'}",
            runbook="doc/runbooks/incident_logging.md#9-既知の課題--修正提案",
        )
    except Exception:
        logger.exception(
            "incident_emit_failed",
            extra={"event": "incident.emit_failed", "trigger": "process_runner"},
        )


def run_with_crash_detection(
    cmd: Sequence[str],
    *,
    source: str,
    timeout: float | None = None,
    capture_output: bool = True,
    check: bool = False,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    text: bool = True,
    encoding: str = "utf-8",
) -> subprocess.CompletedProcess[str]:
    """subprocess.run wrapper that emits PROCESS_CRASH incident on abnormal exit.

    Args:
        cmd: 実行コマンド (list/tuple)
        source: incident の source フィールド (例: "codex_cli_adapter.generate")
        timeout: タイムアウト秒
        capture_output: stdout/stderr を CompletedProcess に格納するか
        check: True なら non-zero exit で CalledProcessError raise (Python 標準挙動)
        cwd: 作業ディレクトリ
        env: 環境変数
        text: True なら文字列、False なら bytes
        encoding: text=True の場合のエンコーディング

    Returns:
        ``subprocess.CompletedProcess``。crash 時は **emit 後に元の例外/状態を返却**。

    Raises:
        subprocess.TimeoutExpired: タイムアウト時 (incident emit 後に re-raise)
        OSError: 実行不能時 (同上)
        subprocess.CalledProcessError: check=True かつ non-zero (同上)
    """
    cmd_str = " ".join(cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
    try:
        result = subprocess.run(
            cmd,
            timeout=timeout,
            capture_output=capture_output,
            check=False,  # ここでは raise させずに returncode で分類
            cwd=cwd,
            env=env,
            text=text,
            encoding=encoding if text else None,
        )
    except subprocess.TimeoutExpired as exc:
        _emit_crash_incident(
            cmd_preview=cmd_str,
            source=source,
            signature="TIMEOUT",
            returncode=None,
            timeout_sec=timeout,
            exc_type="TimeoutExpired",
            stderr_tail=str(exc),
        )
        raise
    except OSError as exc:
        _emit_crash_incident(
            cmd_preview=cmd_str,
            source=source,
            signature="OS_ERROR",
            returncode=None,
            timeout_sec=timeout,
            exc_type=type(exc).__name__,
            stderr_tail=str(exc),
        )
        raise

    is_crash, signature = _classify_returncode(result.returncode)
    if is_crash:
        stderr_tail = result.stderr if isinstance(result.stderr, str) else None
        _emit_crash_incident(
            cmd_preview=cmd_str,
            source=source,
            signature=signature,
            returncode=result.returncode,
            timeout_sec=timeout,
            exc_type=None,
            stderr_tail=stderr_tail,
        )

    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, cmd, output=result.stdout, stderr=result.stderr
        )
    return result


__all__ = [
    "run_with_crash_detection",
    "_classify_returncode",  # テスト用
    "_WINDOWS_CRASH_CODES",  # テスト用
]
