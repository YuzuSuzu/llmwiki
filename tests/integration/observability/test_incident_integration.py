"""Incident logger integration テスト (T24-BF / TR-INC-15)。

ユニットテストでは検証しにくい以下の 3 シナリオを subprocess / multiprocessing /
ファイル破損操作で検証する。重いので ``@pytest.mark.slow`` で除外可能。

1. **Concurrent emit (multiprocessing × 4)**: クロスプロセス filelock が
   lost update を防ぐことを実際に複数 Python プロセスで検証
2. **Large scale (1,000 件)**: chain 再計算の I/O 性能と verify_chain 通過
3. **Broken file recovery**: 不正 JSON 行 + 末尾 truncate からの load 復旧
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = pytest.mark.slow


def _emit_via_subprocess(
    log_path: Path, *, count: int, category: str, tag: str
) -> subprocess.CompletedProcess:
    """別 Python プロセスから emit を実行する (cross-process 検証用)。"""
    code = f"""
import os
os.environ["INCIDENT_LOG_PATH"] = r"{log_path}"
from feature_locator.observability import emit_incident, Severity, Category
for i in range({count}):
    emit_incident(
        severity=Severity.MEDIUM,
        category=Category.{category},
        title="from {tag}",
        detail={{"i": i, "tag": "{tag}"}},
        source="integration_test",
        dedupe_key="{tag}",
    )
"""
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )


def _read_records(log_path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# ============================================================
# 1. Concurrent emit (cross-process via subprocess)
# ============================================================


def test_concurrent_emit_via_subprocess(tmp_path: Path) -> None:
    """4 プロセス × 各 25 件 emit、最終 count=100 (同 fingerprint なので 1 行集約)。

    filelock が機能していなければ lost update で count < 100 になる。
    """
    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # 4 プロセスを並列起動 (Popen → wait)
    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                f"""
import os
os.environ["INCIDENT_LOG_PATH"] = r"{log_path}"
from feature_locator.observability import emit_incident, Severity, Category
for i in range(25):
    emit_incident(
        severity=Severity.MEDIUM,
        category=Category.TEST,
        title="concurrent",
        source="integration_test",
        dedupe_key="concurrent_subprocess",
    )
""",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for _ in range(4)
    ]

    # 全プロセス完了待ち
    for p in processes:
        try:
            p.wait(timeout=180)
        except subprocess.TimeoutExpired:
            p.kill()
            raise

    # 全 100 回 emit が 1 行に集約され count=100 になるか
    records = _read_records(log_path)
    assert len(records) == 1, (
        f"並列 4 プロセス × 25 件で 1 行に集約されるべき (実際: {len(records)} 行)"
    )
    assert records[0]["count"] == 100, (
        f"lost update なし、count=100 期待 (実際: {records[0]['count']})"
    )


# ============================================================
# 2. Large scale (1,000 件、全件異なる fingerprint)
# ============================================================


def test_large_scale_1000_distinct_incidents(tmp_path: Path) -> None:
    """1,000 件の異なる fingerprint を emit、verify_chain で全件整合確認。

    O(N) per emit (全件 Read-Modify-Write + rechain) なので時間がかかる。
    Round 1 Could C1 (TR-INC-14) で SQLite 層化が提案された境界の検証。
    """
    log_path = tmp_path / "incidents.jsonl"

    code = f"""
import os
os.environ["INCIDENT_LOG_PATH"] = r"{log_path}"
from feature_locator.observability import emit_incident, Severity, Category
for i in range(1000):
    emit_incident(
        severity=Severity.LOW,
        category=Category.TEST,
        title=f"large scale #{{i}}",
        dedupe_key=f"large_scale_{{i}}",
        source="integration_test",
    )
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )

    records = _read_records(log_path)
    assert len(records) == 1000

    # 全件 verify_chain で chain 整合確認
    verify_code = f"""
from pathlib import Path
from feature_locator.observability import verify_chain
import json
r = verify_chain(Path(r"{log_path}"))
print(json.dumps(r))
"""
    verify_result = subprocess.run(
        [sys.executable, "-c", verify_code],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    verify_dict = json.loads(verify_result.stdout.strip())
    assert verify_dict["ok"] is True
    assert verify_dict["checked"] == 1000


# ============================================================
# 3. Broken file recovery
# ============================================================


def test_recovery_from_malformed_lines(tmp_path: Path) -> None:
    """不正 JSON 行 + 末尾 truncate でも残りの正常行は load + emit 継続できる。"""
    log_path = tmp_path / "incidents.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # 故意に破損したファイルを準備
    log_path.write_text(
        '{"incident_id":"A","status":"open","fingerprint":"a","count":1,'
        '"category":"test","severity":"low","prev_hash":"GENESIS",'
        '"record_hash":"sha256:tampered","title":"normal","first_seen":"2026-01-01T00:00:00+09:00",'
        '"last_seen":"2026-01-01T00:00:00+09:00","source":"x","host":"h","detail":{},'
        '"dedupe_key":"a","resolved_at":null,"runbook":null,"schema_version":"1.0"}\n'
        'COMPLETELY_INVALID_JSON_GARBAGE\n'
        '{"incident_id":"B","status":"open","fingerprint":"b","count":1,'
        '"category":"test","severity":"low","prev_hash":"GENESIS",'
        '"record_hash":"sha256:tampered","title":"normal2","first_seen":"2026-01-01T00:00:00+09:00",'
        '"last_seen":"2026-01-01T00:00:00+09:00","source":"x","host":"h","detail":{},'
        '"dedupe_key":"b","resolved_at":null,"runbook":null,"schema_version":"1.0"}\n'
        '{"incident_id":"C","status":"open","trunca',  # 末尾切れ
        encoding="utf-8",
    )

    # 新規 emit を実行 → 不正行 + 切れ行はスキップされ、A/B + 新規行が残る
    code = f"""
import os
os.environ["INCIDENT_LOG_PATH"] = r"{log_path}"
from feature_locator.observability import emit_incident, Severity, Category
emit_incident(
    severity=Severity.MEDIUM,
    category=Category.TEST,
    title="recovery test",
    dedupe_key="recovery_c",
    source="integration_test",
)
"""
    subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True,
        timeout=60, check=True,
    )

    records = _read_records(log_path)
    # 元の A, B + 新規 1 件 = 計 3 件 (不正行と末尾切れはスキップ)
    fingerprints = {r["fingerprint"] for r in records}
    assert "a" in fingerprints
    assert "b" in fingerprints
    assert len(records) == 3
    # 新規行は rechain により正しい hash を持つ
    new_rec = next(r for r in records if r["fingerprint"] not in {"a", "b"})
    assert new_rec["title"] == "recovery test"
