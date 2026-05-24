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

#: 絶対パス検出 regex (``logging_setup._ABS_PATH_PATTERN`` と整合)。
_ABS_PATH_PATTERN: re.Pattern[str] = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"']*)|(?:\\\\[^\s\"']+)"
)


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


def _mask_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """``detail`` 全体に対し sensitive キーをマスキングする。

    再帰的に dict を辿り、キー名が ``_SENSITIVE_KEYS`` に含まれる場合のみ
    値をハッシュ化する。string 値の中に絶対パスが埋め込まれている場合も
    ``_ABS_PATH_PATTERN`` で置換する。
    """
    if not isinstance(detail, dict):
        return detail
    masked: dict[str, Any] = {}
    for key, value in detail.items():
        if key in _SENSITIVE_KEYS:
            masked[key] = _mask_value(value)
        elif isinstance(value, dict):
            masked[key] = _mask_detail(value)
        elif isinstance(value, str):
            masked[key] = _ABS_PATH_PATTERN.sub(
                lambda m: _hash_value(m.group(0)), value
            )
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

    def emit(
        self,
        *,
        severity: Severity,
        category: str,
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

        now_iso = _now_iso()
        fingerprint = _compute_fingerprint(
            category=category,
            dedupe_key=dedupe_key,
            source=source,
            host=self.host,
        )

        with _WRITE_LOCK:
            existing = _load_incidents(self.log_path)
            updated = _upsert(
                existing,
                fingerprint=fingerprint,
                severity=severity.value,
                category=category,
                title=title,
                detail=masked_detail,
                source=source,
                host=self.host,
                runbook=runbook,
                status=status,
                now_iso=now_iso,
                dedupe_key=dedupe_key,
            )
            _atomic_write(self.log_path, updated)

        # 返り値は呼び出し側のテストや audit ログ連携用
        for record in updated:
            if record["fingerprint"] == fingerprint:
                return record
        # 到達不能だが defensive
        raise RuntimeError("upsert failed to insert record")

    def resolve(self, fingerprint: str) -> bool:
        """既存 incident を ``resolved`` 状態にする (任意操作)。

        Returns:
            True なら該当 incident を更新、False なら fingerprint 未存在
        """
        with _WRITE_LOCK:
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
            # severity が悪化した場合のみ上書き (low → high の昇格を許す)
            if _severity_rank(severity) > _severity_rank(record.get("severity", "info")):
                record["severity"] = severity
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
    """JSONL を atomic write する (temp file → ``os.replace``)。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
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
    category: str,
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
