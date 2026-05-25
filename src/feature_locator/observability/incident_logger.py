"""Incident logger (T24-BC)。

異常検知時に ``log/alert/incidents.jsonl`` へ **Upsert 方式** で incident を書き出す。

設計方針 (詳細は ``doc/runbooks/incident_logging.md``):

1. **Upsert + fingerprint 集約**: 同根の繰り返しは ``count`` と ``last_seen`` の更新で
   1 行に収束する。メール通知側 (別アプリ) はファイル更新を検知して前回との
   diff を計算するだけで良い。
2. **Atomic write**: 全件読込 → upsert → temp file 書込 → ``os.replace`` で
   差し替え。クラッシュしても部分書込状態にならない。
3. **スレッドセーフ**: モジュールレベル ``Lock`` で write 全体を直列化。
4. **機密マスキング**: ``detail`` 内の sensitive キー (``logging_setup._SENSITIVE_KEYS``
   と整合) は sha256[:8] にハッシュ化してから書く。
5. **既存 logging との分離**: 本モジュールは ``logging`` モジュールに依存せず、
   独立した sink を持つ。これにより別アプリが ``log/alert/`` 配下のみを
   監視対象にできる (既存 ``logs/feature_locator.log`` を巻き込まない)。

組み込み例::

    from feature_locator.observability import emit_incident, Severity

    emit_incident(
        severity=Severity.HIGH,
        category="db_integrity",
        title="PRAGMA quick_check returned non-ok",
        detail={"pragma_result": result, "db_path": str(db_path)},
        source="daily_post_hook",
        runbook="doc/runbooks/db_operations.md#36-t3-リストア-db-上書き",
    )

参照:
- ``doc/runbooks/incident_logging.md``
- ``src/feature_locator/logging_setup.py`` (機密マスキング規約の元)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

#: 本モジュール用フォールバック logger (sink 自体が壊れた時の最終受け皿)。
#: 既存 ``logs/feature_locator.log`` への構造化 JSON 書込に流れる。
_FALLBACK_LOGGER: logging.Logger = logging.getLogger("feature_locator.observability.incident")

#: schema_version (T24-BD M2 — 別アプリとの前方互換性ネゴシエーション用)。
#: メジャー (1.x) は破壊的変更時のみ increment、マイナーは後方互換変更で increment。
INCIDENT_SCHEMA_VERSION: str = "1.0"

# ============================================================
# Severity enum
# ============================================================


class Severity(str, Enum):
    """incident の重大度。文字列比較できるように ``str`` を継承する。

    使い分けの目安:

    - ``CRITICAL``: サービス停止 / データ損失 / セキュリティ侵害の確証
    - ``HIGH``: SLO 違反相当、人手介入が即時必要
    - ``MEDIUM``: 業務影響あり、当日中に対応
    - ``LOW``: 業務影響軽微、週次レビューで対応可
    - ``INFO``: 通知用 (異常ではないがメール送信対象にしたい)
    """

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class Category(str, Enum):
    """incident のカテゴリ (T24-BD で enum 化、TR-INC-4)。

    分類規約:

    - **DB / Schema**: ``DB_INTEGRITY`` / ``DB_LOCKED`` / ``MIGRATION_FAILED``
    - **ACL**: ``ACL_SYNC_ERROR`` / ``ACL_DRIFT``
    - **Audit**: ``AUDIT_CHAIN_BROKEN``
    - **Scan / Convert / Index**: ``SCAN_ERROR`` / ``CONVERT_ERROR`` / ``INDEX_ERROR``
    - **Auth**: ``AUTH_LOCKOUT`` / ``AUTH_FAILURE_BURST``
    - **LLM**: ``LLM_ERROR`` / ``EXTERNAL_ACCESS_BLOCKED`` / ``EXTERNAL_ACCESS_DETECTED``
    - **System**: ``DISK_LOW`` / ``CONFIG_INVALID`` / ``PROCESS_CRASH``
    - **Test / Misc**: ``TEST`` (テスト用、本番では使わない)

    呼出側は文字列リテラルではなく ``Category.DB_INTEGRITY`` を使うこと
    (typo 防止)。後方互換のため :meth:`IncidentLogger.emit` は str も受け付ける。
    """

    # DB / Schema
    DB_INTEGRITY = "db_integrity"
    DB_LOCKED = "db_locked"
    MIGRATION_FAILED = "migration_failed"
    # ACL
    ACL_SYNC_ERROR = "acl_sync_error"
    ACL_DRIFT = "acl_drift"
    # Audit
    AUDIT_CHAIN_BROKEN = "audit_chain_broken"
    # Scan / Convert / Index
    SCAN_ERROR = "scan_error"
    CONVERT_ERROR = "convert_error"
    INDEX_ERROR = "index_error"
    # Auth
    AUTH_LOCKOUT = "auth_lockout"
    AUTH_FAILURE_BURST = "auth_failure_burst"
    # LLM
    LLM_ERROR = "llm_error"
    EXTERNAL_ACCESS_BLOCKED = "external_access_blocked"
    EXTERNAL_ACCESS_DETECTED = "external_access_detected"
    # System
    DISK_LOW = "disk_low"
    CONFIG_INVALID = "config_invalid"
    PROCESS_CRASH = "process_crash"
    # Security / Self-monitoring
    INCIDENT_TAMPERING_SUSPECT = "incident_tampering_suspect"
    # Misc
    TEST = "test"


# ============================================================
# 定数
# ============================================================

#: 既定の出力ファイルパス (環境変数 ``INCIDENT_LOG_PATH`` で上書き可)。
DEFAULT_LOG_PATH: Path = Path("log") / "alert" / "incidents.jsonl"

#: 機密マスキング対象キー (``logging_setup._SENSITIVE_KEYS`` と整合)。
_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "path",
        "src",
        "dst",
        "root",
        "source_path",
        "folder_path",
        "filename",
        "file_name",
        "feature_name",
        "canonical_name",
        "query",
        "session_id",
        "sid",
        "user_sid",
        "username",
        "user_id",
        "email",
        "csrf_token",
        "bearer_token",
        "token",
        "password",
        "totp_code",
        "totp_secret",
        "db_path",
    }
)

#: hash truncation 長 (``logging_setup._HASH_PREFIX_LEN`` と整合)。
_HASH_PREFIX_LEN: int = 8

#: write 全体を直列化するロック (プロセス内スレッドセーフ確保)。
_WRITE_LOCK: threading.Lock = threading.Lock()

#: クロスプロセス排他用 ``filelock.FileLock`` の取得タイムアウト秒。
#: 5 秒を超えても取れない場合は別プロセスのデッドロックを疑い、フォールバック emit。
_FILE_LOCK_TIMEOUT_SEC: float = 5.0

#: ``.tmp`` 残骸が stale と判定される age (秒)。起動時に削除される。
_STALE_TMP_AGE_SEC: float = 60.0

#: filelock タイムアウト時のメモリ FIFO 退避 (TR-INC-22) の最大保持数。
#: 超過分は古い順に破棄され、``dropped_count`` がフォールバック logger に残る。
_FIFO_MAX_PENDING: int = 100

#: 退避された emit リクエストを保持する FIFO (プロセスローカル)。
#: 次回 emit 成功時にバルク flush される。
_PENDING_FIFO: list[dict[str, Any]] = []
_PENDING_FIFO_LOCK: threading.Lock = threading.Lock()
_PENDING_DROPPED_TOTAL: int = 0

#: 絶対パス検出 regex (``logging_setup._ABS_PATH_PATTERN`` と整合)。
_ABS_PATH_PATTERN: re.Pattern[str] = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"']*)|(?:\\\\[^\s\"']+)"
)

#: 値ベース機密検出 (M-Sec-1)。``logging_setup`` の各 regex と整合。
_SID_PATTERN: re.Pattern[str] = re.compile(r"S-1-\d+(?:-\d+){3,}")
_EMAIL_PATTERN: re.Pattern[str] = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
)
#: JWT / Bearer token / API key 風文字列 (40 文字以上の base64url charset)。
_JWT_TOKEN_PATTERN: re.Pattern[str] = re.compile(
    r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])"
)
#: API key 接頭辞付きトークン (OpenAI / GitHub / Anthropic 等)。
_API_KEY_PREFIX_PATTERN: re.Pattern[str] = re.compile(
    r"(?:sk-|ghp_|gho_|ghs_|pat_|xoxb-|xoxp-)[A-Za-z0-9_\-]{16,}"
)

#: 制御文字 / ANSI escape の除去 (S-Sec-1)。
_CONTROL_CHAR_PATTERN: re.Pattern[str] = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f]"
)
_ANSI_ESCAPE_PATTERN: re.Pattern[str] = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


# ============================================================
# ハッシュ / マスキング
# ============================================================


def _hash_value(value: str) -> str:
    """文字列を ``<hash:xxxxxxxx>`` 形式にハッシュ化する。"""
    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()
    return f"<hash:{digest[:_HASH_PREFIX_LEN]}>"


def _mask_value(value: Any) -> Any:
    """``detail`` の値 1 つをマスキングする (型を保つ)。"""
    if value is None:
        return None
    if isinstance(value, str):
        return _hash_value(value)
    if isinstance(value, Path):
        return _hash_value(str(value))
    if isinstance(value, (list, tuple)):
        return [_hash_value(str(v)) for v in value]
    return _hash_value(str(value))


def _sanitize_string_value(value: str) -> str:
    """string 値 1 つに対するマスキング + サニタイズの統合適用 (M-Sec-1 / S-Sec-1)。

    順序:
    1. ANSI escape 除去 (S-Sec-1、injection 対策)
    2. その他制御文字を ``\\uFFFD`` に置換 (S-Sec-1)
    3. 絶対パス → hash (NFR-S-14)
    4. SID → hash (NFR-S-20)
    5. email → hash
    6. API key 接頭辞 (sk-/ghp_/...) → hash
    7. JWT/Bearer 長トークン → hash
    """
    s = _ANSI_ESCAPE_PATTERN.sub("", value)
    s = _CONTROL_CHAR_PATTERN.sub("�", s)
    s = _ABS_PATH_PATTERN.sub(lambda m: _hash_value(m.group(0)), s)
    s = _SID_PATTERN.sub(lambda m: _hash_value(m.group(0)), s)
    s = _EMAIL_PATTERN.sub(lambda m: _hash_value(m.group(0)), s)
    s = _API_KEY_PREFIX_PATTERN.sub(lambda m: _hash_value(m.group(0)), s)
    s = _JWT_TOKEN_PATTERN.sub(lambda m: _hash_value(m.group(0)), s)
    return s


def _mask_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """``detail`` 全体に対し sensitive キー + 値ベース機密検出を適用する。

    M-Sec-1 (DR Round 2): キー名ベースの ``_SENSITIVE_KEYS`` 判定だけでなく、
    全 string 値に対して ``_sanitize_string_value`` を適用する。これにより
    呼出側が ``detail={"raw_password": "..."}`` のように sensitive キー外で
    機密を渡しても、値中の SID / email / token は検出されハッシュ化される。
    """
    if not isinstance(detail, dict):
        return detail
    masked: dict[str, Any] = {}
    for key, value in detail.items():
        if key in _SENSITIVE_KEYS:
            masked[key] = _mask_value(value)
        elif isinstance(value, dict):
            masked[key] = _mask_detail(value)
        elif isinstance(value, list):
            masked[key] = [
                _sanitize_string_value(v) if isinstance(v, str) else v
                for v in value
            ]
        elif isinstance(value, str):
            masked[key] = _sanitize_string_value(value)
        else:
            masked[key] = value
    return masked


# ============================================================
# fingerprint 計算
# ============================================================


def _compute_fingerprint(
    *, category: str, dedupe_key: str | None, source: str, host: str
) -> str:
    """incident の fingerprint を計算する (同根の繰り返し抑制キー)。

    ``dedupe_key`` が指定された場合はそれを最優先で使い、無ければ
    ``category + source + host`` から導出する。fingerprint が一致する
    レコードは Upsert で ``count`` 更新される。
    """
    key_source = dedupe_key if dedupe_key else f"{category}|{source}|{host}"
    digest = hashlib.sha256(key_source.encode("utf-8")).hexdigest()
    return f"sha256:{digest[:16]}"


# ============================================================
# IncidentLogger
# ============================================================


@dataclass
class IncidentLogger:
    """テスト時に注入可能な incident logger 実装。

    プロセス全体で 1 つあれば十分なので、通常は ``get_default_logger()`` で
    取得したシングルトンを介して :func:`emit_incident` を呼べばよい。
    """

    #: 出力ファイルパス。
    log_path: Path = field(default_factory=lambda: DEFAULT_LOG_PATH)

    #: ホスト名 (構造化フィールド用)。
    host: str = field(default_factory=socket.gethostname)

    #: マスキングを有効化するか (テストでは False にしてもよい)。
    masking_enabled: bool = True

    #: クロスプロセス排他ロックを使うか。テストでは無効化してもよい。
    use_filelock: bool = True

    def __post_init__(self) -> None:
        """初期化時に stale ``.tmp`` を掃除する (M3/S4 対応)。"""
        try:
            self._cleanup_stale_tmp_files()
        except Exception:
            # 掃除失敗で初期化を止めない
            _FALLBACK_LOGGER.exception("incident_logger: stale tmp cleanup failed")

    def _cleanup_stale_tmp_files(self) -> None:
        """log_path 親ディレクトリの古い ``*.tmp`` を削除する。"""
        parent = self.log_path.parent
        if not parent.exists():
            return
        now = time.time()
        for tmp in parent.glob("*.tmp"):
            try:
                age = now - tmp.stat().st_mtime
                if age > _STALE_TMP_AGE_SEC:
                    tmp.unlink(missing_ok=True)
                    _FALLBACK_LOGGER.warning(
                        "incident_logger: removed stale tmp",
                        extra={"tmp": str(tmp), "age_sec": round(age, 1)},
                    )
            except OSError:
                continue

    @property
    def _file_lock_path(self) -> Path:
        """``incidents.jsonl.lock`` のパス。"""
        return self.log_path.with_suffix(self.log_path.suffix + ".lock")

    def emit(
        self,
        *,
        severity: Severity,
        category: Category | str,
        title: str,
        detail: dict[str, Any] | None = None,
        source: str = "unknown",
        dedupe_key: str | None = None,
        runbook: str | None = None,
        status: str = "open",
    ) -> dict[str, Any]:
        """incident を Upsert する。同根なら count++、新規なら append。

        Args:
            severity: 重大度
            category: 分類 (``db_integrity`` / ``acl_drift`` / ``scan_error`` 等)
            title: 短い人間可読の見出し
            detail: 構造化された詳細情報 (sensitive キーは自動マスキング)
            source: 発生源 (``daily_post_hook`` / ``api_handler`` / ``cli`` 等)
            dedupe_key: 同根判定のキー (指定しなければ category + source + host)
            runbook: 対処手順への docs リンク
            status: ``open`` / ``acknowledged`` / ``resolved``

        Returns:
            書き出した incident レコード (dict)
        """
        masked_detail = (
            _mask_detail(detail or {}) if self.masking_enabled else (detail or {})
        )

        # Category enum -> str (TR-INC-4)
        category_str = category.value if isinstance(category, Category) else str(category)

        now_iso = _now_iso()
        fingerprint = _compute_fingerprint(
            category=category_str,
            dedupe_key=dedupe_key,
            source=source,
            host=self.host,
        )

        try:
            # クロスプロセス排他 (M1): 親ディレクトリ作成は filelock 取得前に必要
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

            if self.use_filelock:
                file_lock_ctx = FileLock(
                    str(self._file_lock_path), timeout=_FILE_LOCK_TIMEOUT_SEC
                )
            else:
                file_lock_ctx = _NullContext()

            tampering_threshold_breached = False
            tampering_record_snapshot: dict[str, Any] | None = None
            with _WRITE_LOCK:  # スレッド内排他
                with file_lock_ctx:  # プロセス間排他
                    existing = _load_incidents(self.log_path)
                    updated = _upsert(
                        existing,
                        fingerprint=fingerprint,
                        severity=severity.value,
                        category=category_str,
                        title=title,
                        detail=masked_detail,
                        source=source,
                        host=self.host,
                        runbook=runbook,
                        status=status,
                        now_iso=now_iso,
                        dedupe_key=dedupe_key,
                    )
                    # T24-BG (TR-INC-18): tampering_attempts が閾値超なら別 incident
                    # の emit を後段でスケジュールする (再帰防止のため lock 外で行う)
                    for rec in updated:
                        if rec["fingerprint"] == fingerprint:
                            tampering_attempts = int(rec.get("tampering_attempts", 0))
                            if tampering_attempts >= 3 and not rec.get(
                                "tampering_warned", False
                            ):
                                tampering_threshold_breached = True
                                tampering_record_snapshot = {
                                    "fingerprint": fingerprint,
                                    "tampering_attempts": tampering_attempts,
                                    "current_severity": rec.get("severity"),
                                    "attempted_severity": severity.value,
                                    "current_category": rec.get("category"),
                                }
                                rec["tampering_warned"] = True
                            break
                    # TR-INC-22: 退避された FIFO を bulk flush (lock 内で)
                    self._flush_pending_fifo(updated)
                    _atomic_write(self.log_path, updated)
        except Timeout:
            # T24-BH (TR-INC-22): filelock タイムアウト時は drop せずメモリ FIFO に退避。
            # 次回 emit 成功時にバルク flush されるため、incident の取りこぼしを回避できる。
            # FIFO 満杯時のみ古い順に破棄し、dropped_count をフォールバック logger に残す。
            global _PENDING_DROPPED_TOTAL
            pending_request = {
                "severity": severity.value,
                "category": category_str,
                "title": title,
                "detail": masked_detail,
                "source": source,
                "dedupe_key": dedupe_key,
                "runbook": runbook,
                "status": status,
                "fingerprint": fingerprint,
                "now_iso": now_iso,
            }
            with _PENDING_FIFO_LOCK:
                _PENDING_FIFO.append(pending_request)
                if len(_PENDING_FIFO) > _FIFO_MAX_PENDING:
                    dropped = len(_PENDING_FIFO) - _FIFO_MAX_PENDING
                    del _PENDING_FIFO[:dropped]
                    _PENDING_DROPPED_TOTAL += dropped
                pending_size = len(_PENDING_FIFO)
                dropped_total = _PENDING_DROPPED_TOTAL
            _FALLBACK_LOGGER.warning(
                "incident_logger: filelock timeout, queued to FIFO",
                extra={
                    "event": "incident.filelock_timeout_queued",
                    "category": category_str,
                    "severity": severity.value,
                    "fingerprint": fingerprint,
                    "pending_count": pending_size,
                    "dropped_total": dropped_total,
                    "timeout_sec": _FILE_LOCK_TIMEOUT_SEC,
                },
            )
            # raise しない: 退避できたら呼出側にとっては「成功扱い」(後で flush される)
            return pending_request  # type: ignore[return-value]

        # T24-BG (TR-INC-18): tampering 閾値超のとき別 incident を emit。
        # lock の外で行うことで再帰的 lock 取得を避ける。
        if tampering_threshold_breached and tampering_record_snapshot is not None:
            try:
                # 自己再帰: 同 logger インスタンス経由で別 fingerprint の incident を追加
                self.emit(
                    severity=Severity.HIGH,
                    category=Category.INCIDENT_TAMPERING_SUSPECT,
                    title="incident severity 降格試行を検知 (poisoning 攻撃の疑い)",
                    detail=tampering_record_snapshot,
                    source="observability.incident_logger.poisoning_detector",
                    dedupe_key=f"tampering_suspect|{tampering_record_snapshot['fingerprint']}",
                    runbook="doc/runbooks/incident_logging.md#2.5-改竄検知-hash-chain",
                )
            except Exception:
                _FALLBACK_LOGGER.exception(
                    "tampering_suspect_emit_failed",
                    extra={"event": "incident.tampering_suspect.failed"},
                )

        # 返り値は呼び出し側のテストや audit ログ連携用
        for record in updated:
            if record["fingerprint"] == fingerprint:
                return record
        # 到達不能だが defensive
        raise RuntimeError("upsert failed to insert record")

    def _flush_pending_fifo(self, records: list[dict[str, Any]]) -> None:
        """退避された FIFO を records に bulk merge する (TR-INC-22)。

        本メソッドは write lock 内から呼ばれることを前提とする。
        """
        with _PENDING_FIFO_LOCK:
            if not _PENDING_FIFO:
                return
            drained = list(_PENDING_FIFO)
            _PENDING_FIFO.clear()
        for req in drained:
            _upsert(
                records,
                fingerprint=req["fingerprint"],
                severity=req["severity"],
                category=req["category"],
                title=req["title"],
                detail=req["detail"],
                source=req["source"],
                host=self.host,
                runbook=req["runbook"],
                status=req["status"],
                now_iso=req["now_iso"],
                dedupe_key=req["dedupe_key"],
            )
        _FALLBACK_LOGGER.info(
            "incident_logger: flushed FIFO",
            extra={
                "event": "incident.fifo_flushed",
                "drained_count": len(drained),
            },
        )

    def resolve(self, fingerprint: str) -> bool:
        """既存 incident を ``resolved`` 状態にする (任意操作)。

        Returns:
            True なら該当 incident を更新、False なら fingerprint 未存在
        """
        if self.use_filelock and self.log_path.exists():
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            file_lock_ctx: Any = FileLock(
                str(self._file_lock_path), timeout=_FILE_LOCK_TIMEOUT_SEC
            )
        else:
            file_lock_ctx = _NullContext()

        with _WRITE_LOCK:
            with file_lock_ctx:
                existing = _load_incidents(self.log_path)
                found = False
                now_iso = _now_iso()
                for record in existing:
                    if record["fingerprint"] == fingerprint and record["status"] != "resolved":
                        record["status"] = "resolved"
                        record["resolved_at"] = now_iso
                        record["last_seen"] = now_iso
                        found = True
                if found:
                    _atomic_write(self.log_path, existing)
                return found


class _NullContext:
    """no-op context manager (filelock 無効化用)。"""
    def __enter__(self) -> "_NullContext":
        return self
    def __exit__(self, *args: Any) -> None:
        return None


# ============================================================
# I/O helpers
# ============================================================


def _now_iso() -> str:
    """ISO 8601 形式の現在時刻 (ローカルタイムゾーン)。"""
    return time.strftime("%Y-%m-%dT%H:%M:%S") + _tz_offset()


def _tz_offset() -> str:
    """ローカルタイムゾーンの UTC オフセット (例: ``+09:00``)。"""
    offset_seconds = -time.timezone if time.daylight == 0 else -time.altzone
    sign = "+" if offset_seconds >= 0 else "-"
    abs_seconds = abs(offset_seconds)
    return f"{sign}{abs_seconds // 3600:02d}:{(abs_seconds % 3600) // 60:02d}"


def _load_incidents(log_path: Path) -> list[dict[str, Any]]:
    """既存の ``incidents.jsonl`` を全件読み込む。無ければ空配列。"""
    if not log_path.exists():
        return []
    records: list[dict[str, Any]] = []
    with log_path.open("r", encoding="utf-8") as fp:
        for line_no, line in enumerate(fp, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                # 破損行はスキップ (運用上は手動修復、ここでは握り潰す)
                continue
    return records


def _upsert(
    existing: list[dict[str, Any]],
    *,
    fingerprint: str,
    severity: str,
    category: str,
    title: str,
    detail: dict[str, Any],
    source: str,
    host: str,
    runbook: str | None,
    status: str,
    now_iso: str,
    dedupe_key: str | None,
) -> list[dict[str, Any]]:
    """fingerprint が一致するレコードを更新、無ければ新規追加する。"""
    for record in existing:
        if record.get("fingerprint") == fingerprint:
            # 既存 incident: count++ と last_seen 更新のみ
            record["count"] = int(record.get("count", 1)) + 1
            record["last_seen"] = now_iso
            existing_severity = record.get("severity", "info")
            new_rank = _severity_rank(severity)
            existing_rank = _severity_rank(existing_severity)
            if new_rank > existing_rank:
                # severity 昇格 (low → high) は反映
                record["severity"] = severity
            elif new_rank < existing_rank:
                # T24-BG (TR-INC-18): severity 降格試行は poisoning 攻撃の疑い。
                # 降格は無視 (既存 severity を保持) しつつ tampering_attempts を加算。
                # 3 回以上で別 incident INCIDENT_TAMPERING_SUSPECT を後段で emit する。
                record["tampering_attempts"] = (
                    int(record.get("tampering_attempts", 0)) + 1
                )
            # detail と title は最新を保持 (継続中の最新情報を見たいユースケース)
            record["detail"] = detail
            record["title"] = title
            # 一度 resolved になった incident が再発した場合は open に戻す
            if status == "open" and record.get("status") == "resolved":
                record["status"] = "open"
                record["resolved_at"] = None
            return existing

    # 新規 incident
    new_record: dict[str, Any] = {
        "schema_version": INCIDENT_SCHEMA_VERSION,  # M2: 別アプリとの前方互換性
        "incident_id": _new_incident_id(),
        "ts": now_iso,
        "first_seen": now_iso,
        "last_seen": now_iso,
        "severity": severity,
        "category": category,
        "source": source,
        "host": host,
        "title": title,
        "detail": detail,
        "fingerprint": fingerprint,
        "dedupe_key": dedupe_key or f"{category}|{source}|{host}",
        "count": 1,
        "status": status,
        "resolved_at": None,
        "runbook": runbook,
    }
    existing.append(new_record)
    return existing


def _severity_rank(severity: str) -> int:
    """severity 文字列を数値化 (大きいほど重大)。"""
    return {
        "info": 0,
        "low": 1,
        "medium": 2,
        "high": 3,
        "critical": 4,
    }.get(severity, 0)


def _compute_record_hash(record: dict[str, Any], prev_hash: str) -> str:
    """incident レコード 1 件分の ``record_hash`` を計算する (M-Sec-4 hash chain)。

    canonical JSON (sort_keys=True) + prev_hash を SHA-256 でハッシュ化する。
    ``record_hash`` 自体と ``prev_hash`` 自体は対象外 (循環防止)。

    Args:
        record: incident 1 件分の dict (``record_hash`` 抜きでよい)
        prev_hash: 1 つ前のレコードの ``record_hash`` (先頭は "GENESIS")

    Returns:
        ``sha256:<16hex>`` 形式の文字列。先頭 16hex のみ取る (compact)。
    """
    # record から chain 系フィールドを除いて canonical JSON 化
    canonical = {k: v for k, v in record.items() if k not in {"record_hash", "prev_hash"}}
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str)
    digest_input = f"{prev_hash}|{payload}"
    digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()
    return f"sha256:{digest[:16]}"


def _rechain_all(records: list[dict[str, Any]]) -> None:
    """全レコードに対し chain を再計算する (Upsert で last_seen / count が変わるため)。

    M-Sec-4: 改竄検知の前提として、出力ファイル全体に対して prev_hash → record_hash の
    連鎖が常に整合していることを保証する。Upsert で 1 行更新すると後続行の prev_hash は
    変わらないが、当該行の record_hash は変わるので、その後のレコードを全て chain
    再計算する必要がある (O(N) per write、N=数千なら問題ない)。
    """
    prev = "GENESIS"
    for rec in records:
        rec["prev_hash"] = prev
        # record_hash を抜いた canonical で再計算
        rec.pop("record_hash", None)
        rh = _compute_record_hash(rec, prev)
        rec["record_hash"] = rh
        prev = rh


def verify_chain(log_path: Path) -> dict[str, Any]:
    """``incidents.jsonl`` の hash chain を検証する (M-Sec-4)。

    別アプリ (メール通知) は読取前に本関数で検証することが推奨される。
    検証失敗時は ``feature_locator.log`` に ``incident_chain_violation`` を残し、
    通知から漏れた可能性があることを SOC に伝える。

    Returns:
        ``{"ok": bool, "checked": N, "first_broken_index": int | None, "reason": str | None}``
    """
    if not log_path.exists():
        return {"ok": True, "checked": 0, "first_broken_index": None, "reason": None}

    records = _load_incidents(log_path)
    prev = "GENESIS"
    for idx, rec in enumerate(records):
        rec_prev = rec.get("prev_hash")
        rec_hash = rec.get("record_hash")
        if rec_prev != prev:
            return {
                "ok": False,
                "checked": idx,
                "first_broken_index": idx,
                "reason": f"prev_hash mismatch at index {idx}",
            }
        if rec_hash is None:
            return {
                "ok": False,
                "checked": idx,
                "first_broken_index": idx,
                "reason": f"missing record_hash at index {idx}",
            }
        expected = _compute_record_hash(rec, prev)
        if rec_hash != expected:
            return {
                "ok": False,
                "checked": idx,
                "first_broken_index": idx,
                "reason": f"record_hash tampered at index {idx}",
            }
        prev = rec_hash
    return {"ok": True, "checked": len(records), "first_broken_index": None, "reason": None}


def _new_incident_id() -> str:
    """ULID 風の時系列ソート可能 ID (簡易実装、UUID v4 で代替)。

    厳密な ULID 実装は依存追加を避けるため、``time_ns().to_bytes(6) + uuid4[:10]``
    の hex 表現を使う。これにより辞書順ソートで生成時刻順になる。
    """
    ts_ms = int(time.time() * 1000)
    ts_part = ts_ms.to_bytes(6, "big").hex().upper()
    rand_part = uuid.uuid4().hex[:10].upper()
    return f"{ts_part}{rand_part}"


def _atomic_write(log_path: Path, records: list[dict[str, Any]]) -> None:
    """JSONL を atomic write する (temp file → ``os.replace``)。

    書込前に全件 chain 再計算 (M-Sec-4) を行うため、本関数は **必ず最新の
    hash chain が書き出される** ことを保証する。
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    _rechain_all(records)  # M-Sec-4: 毎回 chain を再計算
    tmp_path = log_path.with_suffix(log_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fp:
        for record in records:
            fp.write(json.dumps(record, ensure_ascii=False, default=str))
            fp.write("\n")
    os.replace(tmp_path, log_path)


# ============================================================
# モジュールレベル API (シングルトン)
# ============================================================

_default_logger: IncidentLogger | None = None
_default_logger_lock: threading.Lock = threading.Lock()


def get_default_logger() -> IncidentLogger:
    """既定の IncidentLogger を返す (シングルトン、環境変数で path を上書き可)。"""
    global _default_logger
    if _default_logger is None:
        with _default_logger_lock:
            if _default_logger is None:
                env_path = os.getenv("INCIDENT_LOG_PATH")
                log_path = Path(env_path) if env_path else DEFAULT_LOG_PATH
                _default_logger = IncidentLogger(log_path=log_path)
    return _default_logger


def emit_incident(
    *,
    severity: Severity,
    category: Category | str,
    title: str,
    detail: dict[str, Any] | None = None,
    source: str = "unknown",
    dedupe_key: str | None = None,
    runbook: str | None = None,
    status: str = "open",
) -> dict[str, Any]:
    """既定 logger 経由で incident を Upsert する (推奨 API)。

    詳細仕様は :meth:`IncidentLogger.emit` 参照。
    """
    return get_default_logger().emit(
        severity=severity,
        category=category,
        title=title,
        detail=detail,
        source=source,
        dedupe_key=dedupe_key,
        runbook=runbook,
        status=status,
    )
