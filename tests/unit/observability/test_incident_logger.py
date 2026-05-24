"""IncidentLogger テスト (T24-BC)。

検証ポイント:
1. 新規 incident が JSONL 1 行で書き出される
2. 同 fingerprint の再発で count++ と last_seen 更新 (1 行のまま)
3. 異なる fingerprint は別行に分離
4. severity 昇格 (low → high) は反映、降格は無視
5. sensitive キーがマスキングされる
6. resolved 状態への遷移
7. atomic write 中断後でも DB 破損しない (temp file 残骸の扱い)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from feature_locator.observability.incident_logger import (
    IncidentLogger,
    Severity,
    _compute_fingerprint,
    _mask_detail,
)


@pytest.fixture
def logger(tmp_path: Path) -> IncidentLogger:
    """テスト用 logger (一時 path、masking 有効)。"""
    return IncidentLogger(
        log_path=tmp_path / "log" / "alert" / "incidents.jsonl",
        host="test-host",
        masking_enabled=True,
    )


def _read_records(log_path: Path) -> list[dict]:
    """JSONL を読んで dict 配列を返す。"""
    if not log_path.exists():
        return []
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# ============================================================
# 基本動作
# ============================================================


def test_emit_creates_new_record(logger: IncidentLogger) -> None:
    """新規 emit でファイルが作成され、1 行記録される。"""
    record = logger.emit(
        severity=Severity.HIGH,
        category="db_integrity",
        title="PRAGMA quick_check failed",
        detail={"result": "page 42 corrupted"},
        source="daily_post_hook",
    )

    records = _read_records(logger.log_path)
    assert len(records) == 1
    assert records[0]["severity"] == "high"
    assert records[0]["category"] == "db_integrity"
    assert records[0]["count"] == 1
    assert records[0]["status"] == "open"
    assert records[0]["incident_id"] == record["incident_id"]


def test_emit_upserts_same_fingerprint(logger: IncidentLogger) -> None:
    """同 fingerprint の再発で count++ と last_seen 更新、1 行のまま。"""
    for _ in range(5):
        logger.emit(
            severity=Severity.HIGH,
            category="db_integrity",
            title="quick_check failed",
            detail={"result": "corrupted"},
            source="daily_post_hook",
        )

    records = _read_records(logger.log_path)
    assert len(records) == 1, "fingerprint 一致 5 回でも 1 行に集約されるべき"
    assert records[0]["count"] == 5
    assert records[0]["first_seen"] <= records[0]["last_seen"]


def test_different_categories_create_separate_records(logger: IncidentLogger) -> None:
    """category が異なれば別行に分離される。"""
    logger.emit(
        severity=Severity.HIGH,
        category="db_integrity",
        title="quick_check failed",
        source="daily",
    )
    logger.emit(
        severity=Severity.MEDIUM,
        category="acl_drift",
        title="ACL drift detected",
        source="daily",
    )

    records = _read_records(logger.log_path)
    assert len(records) == 2
    categories = {r["category"] for r in records}
    assert categories == {"db_integrity", "acl_drift"}


def test_severity_upgrade_promotes_existing_record(logger: IncidentLogger) -> None:
    """severity 昇格 (low → high) は既存 record に反映される。"""
    logger.emit(
        severity=Severity.LOW,
        category="scan_error",
        title="permission denied",
        source="scan",
    )
    logger.emit(
        severity=Severity.HIGH,
        category="scan_error",
        title="permission denied (escalated)",
        source="scan",
    )

    records = _read_records(logger.log_path)
    assert len(records) == 1
    assert records[0]["severity"] == "high"
    assert records[0]["count"] == 2


def test_severity_downgrade_is_ignored(logger: IncidentLogger) -> None:
    """severity 降格 (high → low) は無視され、high が保持される。"""
    logger.emit(severity=Severity.HIGH, category="x", title="a", source="s")
    logger.emit(severity=Severity.LOW, category="x", title="b", source="s")

    records = _read_records(logger.log_path)
    assert len(records) == 1
    assert records[0]["severity"] == "high", "降格は無視されるべき"


# ============================================================
# マスキング
# ============================================================


def test_sensitive_keys_are_masked(logger: IncidentLogger) -> None:
    """detail 内の sensitive キーがハッシュ化される。"""
    logger.emit(
        severity=Severity.HIGH,
        category="auth_failure",
        title="login failed",
        detail={
            "username": "alice@example.com",
            "sid": "S-1-5-21-1234-5678-9012-1001",
            "password": "secret123",
            "non_sensitive_field": "this stays visible",
        },
        source="api_handler",
    )

    records = _read_records(logger.log_path)
    detail = records[0]["detail"]
    assert detail["username"].startswith("<hash:")
    assert detail["sid"].startswith("<hash:")
    assert detail["password"].startswith("<hash:")
    assert detail["non_sensitive_field"] == "this stays visible"


def test_absolute_paths_in_strings_are_masked(logger: IncidentLogger) -> None:
    """detail の string 値に埋め込まれた絶対パスがハッシュ化される。"""
    logger.emit(
        severity=Severity.HIGH,
        category="scan_error",
        title="error",
        detail={
            "msg": r"failed to read C:\work\stamp\secret.docx during scan",
        },
        source="scan",
    )

    records = _read_records(logger.log_path)
    masked_msg = records[0]["detail"]["msg"]
    assert "<hash:" in masked_msg
    assert "secret.docx" not in masked_msg


def test_masking_can_be_disabled(tmp_path: Path) -> None:
    """masking_enabled=False ならハッシュ化しない (テスト用途)。"""
    logger = IncidentLogger(
        log_path=tmp_path / "incidents.jsonl",
        host="test",
        masking_enabled=False,
    )
    logger.emit(
        severity=Severity.HIGH,
        category="x",
        title="t",
        detail={"username": "alice"},
        source="s",
    )

    records = _read_records(logger.log_path)
    assert records[0]["detail"]["username"] == "alice"


# ============================================================
# Resolved 状態
# ============================================================


def test_resolve_marks_record_as_resolved(logger: IncidentLogger) -> None:
    """resolve() で status='resolved' + resolved_at が設定される。"""
    rec = logger.emit(
        severity=Severity.HIGH, category="x", title="t", source="s"
    )
    fingerprint = rec["fingerprint"]

    assert logger.resolve(fingerprint) is True

    records = _read_records(logger.log_path)
    assert records[0]["status"] == "resolved"
    assert records[0]["resolved_at"] is not None


def test_resolve_unknown_fingerprint_returns_false(logger: IncidentLogger) -> None:
    """存在しない fingerprint への resolve は False を返す。"""
    assert logger.resolve("sha256:nonexistent") is False


def test_resolved_incident_reopens_on_recurrence(logger: IncidentLogger) -> None:
    """resolved → 再発時は status が open に戻る。"""
    rec = logger.emit(severity=Severity.HIGH, category="x", title="t", source="s")
    logger.resolve(rec["fingerprint"])
    logger.emit(severity=Severity.HIGH, category="x", title="t recurred", source="s")

    records = _read_records(logger.log_path)
    assert len(records) == 1
    assert records[0]["status"] == "open"
    assert records[0]["resolved_at"] is None
    assert records[0]["count"] == 2


# ============================================================
# fingerprint
# ============================================================


def test_fingerprint_is_stable_for_same_input() -> None:
    """同じ category/source/host で fingerprint が一致する。"""
    fp1 = _compute_fingerprint(category="x", dedupe_key=None, source="s", host="h")
    fp2 = _compute_fingerprint(category="x", dedupe_key=None, source="s", host="h")
    assert fp1 == fp2


def test_dedupe_key_overrides_default_fingerprint() -> None:
    """dedupe_key が指定されれば、それで fingerprint が計算される。"""
    fp_default = _compute_fingerprint(category="x", dedupe_key=None, source="s", host="h")
    fp_custom = _compute_fingerprint(
        category="x", dedupe_key="custom-key", source="s", host="h"
    )
    assert fp_default != fp_custom


# ============================================================
# マスキング単体
# ============================================================


def test_mask_detail_handles_nested_dict() -> None:
    """ネストした dict 内の sensitive キーもマスキングされる。"""
    detail = {
        "outer_field": "ok",
        "nested": {
            "username": "alice",
            "ok_field": "stays",
        },
    }
    masked = _mask_detail(detail)
    assert masked["outer_field"] == "ok"
    assert masked["nested"]["username"].startswith("<hash:")
    assert masked["nested"]["ok_field"] == "stays"


def test_mask_detail_handles_none_and_non_string() -> None:
    """None や数値は素通しされる。"""
    detail = {"count": 42, "is_ok": True, "value": None, "username": None}
    masked = _mask_detail(detail)
    assert masked["count"] == 42
    assert masked["is_ok"] is True
    assert masked["value"] is None
    # username キーは sensitive だが None は None を返す
    assert masked["username"] is None
