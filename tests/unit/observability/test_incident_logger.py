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
    INCIDENT_SCHEMA_VERSION,
    Category,
    IncidentLogger,
    Severity,
    _compute_fingerprint,
    _mask_detail,
    _sanitize_string_value,
    verify_chain,
)


@pytest.fixture
def logger(tmp_path: Path) -> IncidentLogger:
    """テスト用 logger (一時 path、masking 有効、filelock 無効)。"""
    return IncidentLogger(
        log_path=tmp_path / "log" / "alert" / "incidents.jsonl",
        host="test-host",
        masking_enabled=True,
        use_filelock=False,  # ユニットテストでは filelock を回避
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


def test_emit_includes_schema_version(logger: IncidentLogger) -> None:
    """M2 (DR Round 1): 新規 incident に schema_version フィールドが入る。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.DB_INTEGRITY,
        title="schema version test",
        source="test",
    )
    records = _read_records(logger.log_path)
    assert records[0]["schema_version"] == INCIDENT_SCHEMA_VERSION
    assert records[0]["schema_version"] == "1.0"


def test_category_enum_accepted(logger: IncidentLogger) -> None:
    """TR-INC-4: Category enum を渡すと値が文字列としてシリアライズされる。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.AUTH_LOCKOUT,
        title="enum test",
        source="test",
    )
    records = _read_records(logger.log_path)
    assert records[0]["category"] == "auth_lockout"


def test_str_category_also_accepted_for_backward_compat(logger: IncidentLogger) -> None:
    """後方互換: 文字列も受け付ける。"""
    logger.emit(
        severity=Severity.HIGH,
        category="custom_category_str",  # type: ignore[arg-type]
        title="str test",
        source="test",
    )
    records = _read_records(logger.log_path)
    assert records[0]["category"] == "custom_category_str"


def test_filelock_prevents_concurrent_lost_update(tmp_path: Path) -> None:
    """M1 (DR Round 1): クロスプロセス排他で複数プロセスからの並列 emit が
    lost update を起こさず最終 count が正しい。

    本テストは threading で同プロセス内並列 emit をシミュレートする
    (filelock は同プロセスでも reentrant でない異なるロック取得点で機能する)。
    """
    import threading

    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"
    lg = IncidentLogger(log_path=log_path, host="t", use_filelock=True)

    def emit_once() -> None:
        lg.emit(
            severity=Severity.HIGH,
            category=Category.TEST,
            title="concurrent",
            source="thread",
        )

    threads = [threading.Thread(target=emit_once) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    records = _read_records(log_path)
    # 全 20 回が同一 fingerprint なので 1 行に集約され count=20
    assert len(records) == 1, "並列 emit でも fingerprint 集約は壊れない"
    assert records[0]["count"] == 20, f"lost update なし、count=20 期待 (実際: {records[0]['count']})"


def test_stale_tmp_cleanup_on_init(tmp_path: Path) -> None:
    """S4 (DR Round 1): 初期化時に 60 秒より古い .tmp が削除される。"""
    log_dir = tmp_path / "log" / "alert"
    log_dir.mkdir(parents=True, exist_ok=True)
    stale = log_dir / "incidents.jsonl.tmp"
    stale.write_text("old content")
    # 70 秒前に mtime を設定
    old_time = stale.stat().st_mtime - 70
    import os as _os
    _os.utime(stale, (old_time, old_time))
    assert stale.exists()

    IncidentLogger(log_path=log_dir / "incidents.jsonl", use_filelock=False)
    assert not stale.exists(), "stale な .tmp は __post_init__ で削除されるべき"


def test_value_based_jwt_token_detection(logger: IncidentLogger) -> None:
    """M-Sec-1 (DR Round 2): sensitive キー外の値中の JWT 風トークンが検出される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        detail={
            "raw_message": "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc123def456ghi789jkl",
        },
        source="test",
    )
    records = _read_records(logger.log_path)
    masked_msg = records[0]["detail"]["raw_message"]
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in masked_msg
    assert "<hash:" in masked_msg


def test_value_based_api_key_prefix_detection(logger: IncidentLogger) -> None:
    """M-Sec-1: OpenAI / GitHub の API key 接頭辞付きトークンが検出される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        detail={
            "stderr_tail": "Error: invalid token sk-abcd1234efgh5678ijkl9012mnop3456 returned",
        },
        source="test",
    )
    records = _read_records(logger.log_path)
    out = records[0]["detail"]["stderr_tail"]
    assert "sk-abcd1234efgh5678ijkl9012mnop3456" not in out
    assert "<hash:" in out


def test_value_based_email_detection(logger: IncidentLogger) -> None:
    """M-Sec-1: 値中の email がハッシュ化される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        detail={"log_line": "user alice@example.com tried to login"},
        source="test",
    )
    out = _read_records(logger.log_path)[0]["detail"]["log_line"]
    assert "alice@example.com" not in out


def test_ansi_escape_stripped(logger: IncidentLogger) -> None:
    """S-Sec-1: ANSI escape sequences が除去される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        detail={"colored_output": "\x1b[31merror\x1b[0m: bad thing"},
        source="test",
    )
    out = _read_records(logger.log_path)[0]["detail"]["colored_output"]
    assert "\x1b" not in out
    assert "[31m" not in out
    assert "error: bad thing" == out


def test_control_chars_replaced(logger: IncidentLogger) -> None:
    """S-Sec-1: 制御文字 (NUL/BEL/BS) が \\uFFFD に置換される。"""
    raw = "before\x00after\x07bell\x08bs"
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        detail={"raw": raw},
        source="test",
    )
    out = _read_records(logger.log_path)[0]["detail"]["raw"]
    for ctrl in ("\x00", "\x07", "\x08"):
        assert ctrl not in out
    assert "�" in out


def test_hash_chain_is_built_on_emit(logger: IncidentLogger) -> None:
    """M-Sec-4: emit 後に prev_hash と record_hash が付与される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t1",
        source="test",
    )
    logger.emit(
        severity=Severity.HIGH,
        category=Category.AUTH_LOCKOUT,
        title="t2",
        source="test",
    )
    records = _read_records(logger.log_path)
    assert records[0]["prev_hash"] == "GENESIS"
    assert records[0]["record_hash"].startswith("sha256:")
    assert records[1]["prev_hash"] == records[0]["record_hash"]
    assert records[1]["record_hash"].startswith("sha256:")
    assert records[1]["record_hash"] != records[0]["record_hash"]


def test_verify_chain_detects_tampering(logger: IncidentLogger) -> None:
    """M-Sec-4: 攻撃者が detail を書き換えると verify_chain が検知する。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="original",
        detail={"sensitive": "value1"},
        source="test",
    )

    # まず chain が正常であることを確認
    result = verify_chain(logger.log_path)
    assert result["ok"] is True, f"初期 chain は正常: {result}"

    # 直接 JSONL を書き換えて改竄をシミュレート
    raw = logger.log_path.read_text(encoding="utf-8")
    tampered = raw.replace("original", "TAMPERED")
    logger.log_path.write_text(tampered, encoding="utf-8")

    result = verify_chain(logger.log_path)
    assert result["ok"] is False
    assert result["first_broken_index"] == 0
    assert "tampered" in result["reason"].lower()


def test_verify_chain_passes_on_clean_file(logger: IncidentLogger) -> None:
    """M-Sec-4: 改竄なしのファイルは verify_chain が ok を返す。"""
    for i in range(5):
        logger.emit(
            severity=Severity.HIGH,
            category=Category.TEST,
            title=f"t{i}",
            dedupe_key=f"k{i}",
            source="test",
        )
    result = verify_chain(logger.log_path)
    assert result["ok"] is True
    assert result["checked"] == 5


def test_tampering_attempts_counter_increments_on_downgrade(
    logger: IncidentLogger,
) -> None:
    """TR-INC-18: severity 降格試行を tampering_attempts でカウントする。"""
    # 1 回目: HIGH で emit
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        dedupe_key="poisoning_test",
        source="test",
    )
    records = _read_records(logger.log_path)
    assert records[0].get("tampering_attempts", 0) == 0

    # 2 回目: LOW で emit (降格試行) → 無視されつつ tampering_attempts++
    logger.emit(
        severity=Severity.LOW,
        category=Category.TEST,
        title="t",
        dedupe_key="poisoning_test",
        source="test",
    )
    records = _read_records(logger.log_path)
    # 1 件のみ (集約) で severity は high のまま
    high_record = [r for r in records if r["dedupe_key"] == "poisoning_test"][0]
    assert high_record["severity"] == "high", "降格は無視される"
    assert high_record["tampering_attempts"] == 1


def test_tampering_suspect_incident_emitted_after_3_downgrades(
    logger: IncidentLogger,
) -> None:
    """TR-INC-18: 降格 3 回で別 incident INCIDENT_TAMPERING_SUSPECT が emit される。"""
    logger.emit(
        severity=Severity.HIGH,
        category=Category.TEST,
        title="t",
        dedupe_key="poison_3x",
        source="test",
    )
    # 3 回降格
    for _ in range(3):
        logger.emit(
            severity=Severity.LOW,
            category=Category.TEST,
            title="t",
            dedupe_key="poison_3x",
            source="test",
        )

    records = _read_records(logger.log_path)
    categories = [r["category"] for r in records]
    assert "incident_tampering_suspect" in categories, (
        "3 回以上の降格で tampering_suspect が emit されるべき"
    )

    # tampering 警告レコードに元 fingerprint 等の手がかりが含まれる
    suspect = [r for r in records if r["category"] == "incident_tampering_suspect"][0]
    assert suspect["severity"] == "high"
    assert suspect["detail"]["tampering_attempts"] >= 3


def test_fifo_fallback_on_filelock_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TR-INC-22: filelock timeout 時に FIFO 退避され、次回 emit で bulk flush される。"""
    from feature_locator.observability import incident_logger as il
    # FIFO クリア
    with il._PENDING_FIFO_LOCK:
        il._PENDING_FIFO.clear()
        il._PENDING_DROPPED_TOTAL = 0

    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"

    # filelock timeout を強制発生させる: FileLock のタイムアウトをほぼ 0 に
    monkeypatch.setattr(il, "_FILE_LOCK_TIMEOUT_SEC", 0.01)

    logger_a = il.IncidentLogger(log_path=log_path, host="h", use_filelock=True)

    # 別 lock holder を作って blocking
    from filelock import FileLock as _FL
    blocker = _FL(str(log_path.with_suffix(".jsonl.lock")), timeout=10)
    blocker.acquire()
    try:
        # この emit は timeout 退避される
        result = logger_a.emit(
            severity=Severity.MEDIUM,
            category=Category.TEST,
            title="queued",
            source="test",
            dedupe_key="fifo_test",
        )
        # 退避された場合の戻り値は pending request dict
        assert "fingerprint" in result
    finally:
        blocker.release()

    # FIFO に積まれていることを確認
    with il._PENDING_FIFO_LOCK:
        assert len(il._PENDING_FIFO) == 1

    # 通常 emit で flush される
    monkeypatch.setattr(il, "_FILE_LOCK_TIMEOUT_SEC", 5.0)
    logger_a.emit(
        severity=Severity.LOW,
        category=Category.TEST,
        title="flush trigger",
        source="test",
        dedupe_key="flush_trigger_unique",
    )

    records = _read_records(log_path)
    # 退避された "fifo_test" + flush trigger の 2 行
    fingerprints = {r["dedupe_key"] for r in records}
    assert "fifo_test" in fingerprints, "FIFO 退避された incident が flush 後に存在するべき"

    # FIFO は空に
    with il._PENDING_FIFO_LOCK:
        assert len(il._PENDING_FIFO) == 0


def test_disk_low_category_exists() -> None:
    """T24-BG: DISK_LOW / INCIDENT_TAMPERING_SUSPECT が Category enum に含まれる。"""
    assert Category.DISK_LOW.value == "disk_low"
    assert Category.INCIDENT_TAMPERING_SUSPECT.value == "incident_tampering_suspect"


def test_sanitize_string_handles_combined_threats() -> None:
    """全種類の機密情報が混在した文字列を一度にサニタイズできる。"""
    raw = (
        "User alice@example.com (SID S-1-5-21-1111-2222-3333-1001) "
        "got token sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx "
        "and JWT eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc123def456ghi "
        "path C:\\sensitive\\file.docx \x1b[31mERR\x1b[0m\x00null"
    )
    out = _sanitize_string_value(raw)
    assert "alice@example.com" not in out
    assert "S-1-5-21-1111-2222-3333-1001" not in out
    assert "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" not in out
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc123def456ghi" not in out
    assert "C:\\sensitive\\file.docx" not in out
    assert "\x1b" not in out
    assert "\x00" not in out


def test_mask_detail_handles_none_and_non_string() -> None:
    """None や数値は素通しされる。"""
    detail = {"count": 42, "is_ok": True, "value": None, "username": None}
    masked = _mask_detail(detail)
    assert masked["count"] == 42
    assert masked["is_ok"] is True
    assert masked["value"] is None
    # username キーは sensitive だが None は None を返す
    assert masked["username"] is None
