"""構造化ログ (JSON) と機密値マスキングのセットアップ (T16 Phase 9c)。

要件:

- 出力は JSON 構造化ログ (CLAUDE.md / architecture rules 準拠)
- ``NFR-S-14`` に従い、ログ書込時に機密値 (絶対パス / 機能名 / ファイル名) を
  マスキングする ``MaskingFilter`` を全 handler に attach する
- ``logs/feature_locator.log`` に ``TimedRotatingFileHandler`` で日次ローテーション
- ``LOG_RETENTION_DAYS`` (env 優先、既定 3) で古いログ自動削除
- ``audit`` logger は ``get_audit_logger()`` で取得 (T16 audit 側で利用)
- Windows のジョブ環境 (Service / Scheduled Task) でも安全に動くこと

参照:
- doc/output/01_requirements.md v1.0 NFR-S-14 (ログマスキング)
- doc/output/15_code_quality_review.md Critical-1
- doc/output/16_t08_quality_review.md (T08 マスキング未実装の補足)
- claude/rules/logging.md
"""

from __future__ import annotations

import hashlib
import json
import logging
import logging.handlers
import os
import re
from pathlib import Path
from typing import Any

#: ``LOG_RETENTION_DAYS`` の既定値 (claude/rules/logging.md)。
DEFAULT_LOG_RETENTION_DAYS: int = 3

#: 環境変数優先 (``logging.md`` 規約)。
LOG_RETENTION_DAYS: int = int(
    os.getenv("LOG_RETENTION_DAYS", str(DEFAULT_LOG_RETENTION_DAYS))
)

#: hash truncation 長 (sha256[:8])、ログ可読性と曖昧化のバランス。
_HASH_PREFIX_LEN: int = 8

#: マスキング対象の ``extra`` キー。NFR-S-14 / NFR-S-20 関連。
#:
#: R2-M-5 で SID / セッション / 認証系を追加。``auth_middleware`` などが
#: ``extra={"session_id": ...}`` で書き出す経路を捕捉する。
_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        # T16 Phase 9c (NFR-S-14 / NFR-S-20)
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
        # R2-M-5 追加 (セッション / アイデンティティ)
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
    }
)

#: 絶対パス検出 regex。Windows ドライブ / UNC 双方を対象。
_ABS_PATH_PATTERN: re.Pattern[str] = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"']*)|(?:\\\\[^\s\"']+)"
)

#: Windows SID 検出 regex (R2-M-5)。
#:
#: 形式: ``S-1-5-21-<domain>-<rid>`` 等。``S-1-<authority>-...`` で
#: 最低 4 セグメント (false positive 抑制) を要求する。
_SID_PATTERN: re.Pattern[str] = re.compile(
    r"S-1-\d+(?:-\d+){3,}"
)

#: メールアドレス検出 regex (R2-M-5)。RFC 5322 を簡略化。
_EMAIL_PATTERN: re.Pattern[str] = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
)

#: JWT / Bearer トークン風文字列 (R2-M-5)。
#:
#: ``base64url`` charset 40 文字以上の連続を hash 置換する。
#: false positive 抑制のため、前後の境界に word 境界を要求する。
_JWT_TOKEN_PATTERN: re.Pattern[str] = re.compile(
    r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])"
)

#: 機能名らしき部分文字列 (NFR-S-20)。トークン末尾の代表サフィックス。
_FEATURE_SUFFIXES: tuple[str, ...] = (
    "機能",
    "画面",
    "API",
    "処理",
    "要件",
    "バッチ",
    "帳票",
)

#: 機能名検出 regex。空白以外の文字列がサフィックスで終わるトークン。
_FEATURE_NAME_PATTERN: re.Pattern[str] = re.compile(
    r"[^\s,\"';:]+(?:" + "|".join(re.escape(s) for s in _FEATURE_SUFFIXES) + r")"
)

#: audit logger 名 (hash chain writer に転送する単一ロガー)。
_AUDIT_LOGGER_NAME: str = "feature_locator.audit"


def _hash_value(value: str) -> str:
    """文字列を ``sha256[:8]`` で hash 化する (マスキング表現)。"""
    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()
    return f"<hash:{digest[:_HASH_PREFIX_LEN]}>"


def _mask_path_in_message(message: str) -> str:
    """message 中の絶対パス / 機能名 / SID / email / トークンを hash 置換する。

    R2-M-5 で SID / email / JWT 風トークンを追加。order は false positive
    を抑制するため「具体的 → 汎用」の順:

        1. 絶対パス (Windows ドライブ / UNC)
        2. 機能名 (日本語 + サフィックス)
        3. Windows SID (``S-1-...`` 最低 4 セグメント)
        4. email (``user@domain.tld``)
        5. JWT 風長トークン (40 文字以上、word 境界)
    """
    if not message:
        return message
    masked = _ABS_PATH_PATTERN.sub(lambda m: _hash_value(m.group(0)), message)
    masked = _FEATURE_NAME_PATTERN.sub(lambda m: _hash_value(m.group(0)), masked)
    masked = _SID_PATTERN.sub(lambda m: _hash_value(m.group(0)), masked)
    masked = _EMAIL_PATTERN.sub(lambda m: _hash_value(m.group(0)), masked)
    masked = _JWT_TOKEN_PATTERN.sub(lambda m: _hash_value(m.group(0)), masked)
    return masked


def _mask_extra_value(value: Any) -> Any:  # noqa: ANN401
    """``extra`` の値 1 つを hash 化する。型は str を優先、それ以外は str() 化。"""
    if value is None:
        return None
    if isinstance(value, str):
        return _hash_value(value)
    if isinstance(value, Path):
        return _hash_value(str(value))
    if isinstance(value, (list, tuple)):
        return [_hash_value(str(v)) for v in value]
    return _hash_value(str(value))


def _redact(value: Any) -> str:  # noqa: ANN401
    """マスキング補助関数 (T16 Phase 9c、後方互換のため残置)。"""
    return _hash_value(str(value))


class MaskingFilter(logging.Filter):
    """機密値マスキング用 logging Filter (NFR-S-14 / NFR-S-20)。

    - ``LogRecord.__dict__`` 上の sensitive キーを hash 化する
    - ``LogRecord.msg`` / ``LogRecord.args`` から絶対パス / 機能名を hash 置換する
    - 監査用 logger ``feature_locator.audit`` は **マスキング対象外**
      (hash chain に書く前の生 payload を保持する必要があるため)
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """全レコードを通しつつ、ペイロードをマスキングする。"""
        if record.name == _AUDIT_LOGGER_NAME or record.name.startswith(
            _AUDIT_LOGGER_NAME + "."
        ):
            return True

        # extra フィールドの hash 化 (LogRecord は extra を __dict__ に直接展開する)
        for key in list(record.__dict__.keys()):
            if key in _SENSITIVE_KEYS:
                record.__dict__[key] = _mask_extra_value(record.__dict__[key])

        # message 中の絶対パス / 機能名を hash 置換
        if isinstance(record.msg, str):
            record.msg = _mask_path_in_message(record.msg)
        # args 内の str も対象
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: (_mask_path_in_message(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    _mask_path_in_message(a) if isinstance(a, str) else a
                    for a in record.args
                )
        return True


class _JsonFormatter(logging.Formatter):
    """timestamp / level / logger / message + extra を含む JSON フォーマッタ。"""

    #: ``LogRecord`` 標準属性 (extra と区別するため除外)。
    _STANDARD_ATTRS: frozenset[str] = frozenset(
        {
            "name",
            "msg",
            "args",
            "levelname",
            "levelno",
            "pathname",
            "filename",
            "module",
            "exc_info",
            "exc_text",
            "stack_info",
            "lineno",
            "funcName",
            "created",
            "msecs",
            "relativeCreated",
            "thread",
            "threadName",
            "processName",
            "process",
            "asctime",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        """``LogRecord`` を JSON 1 行に整形する。"""
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            # フォーマット引数不整合は素の msg を採用 (障害時のサイレント化回避)
            message = str(record.msg)

        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }

        # extra フィールド (LogRecord に追加された属性のみ抽出)
        for key, value in record.__dict__.items():
            if key in self._STANDARD_ATTRS or key.startswith("_"):
                continue
            try:
                json.dumps(value, ensure_ascii=False, default=str)
                payload[key] = value
            except (TypeError, ValueError):
                payload[key] = str(value)

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(
    level: str = "INFO",
    *,
    json_output: bool = True,
    log_dir: str | Path = "logs",
    retention_days: int | None = None,
) -> None:
    """ルート logger を JSON 構造化出力 + 日次ローテーションでセットアップする。

    Args:
        level: ログレベル (``DEBUG`` / ``INFO`` / ``WARNING`` / ``ERROR``)。
        json_output: True なら JSON 構造化、False なら人間向けフォーマット。
        log_dir: ファイルログ出力先ディレクトリ。
        retention_days: ローテーション保持日数 (None なら ``LOG_RETENTION_DAYS``)。

    Notes:
        - 既存ハンドラはすべて clear してから設定する (重複出力防止)
        - ``MaskingFilter`` を root + audit logger に attach する
        - ``audit`` logger は伝播せず単独で動作する (hash chain 担保)
    """
    retention = int(retention_days) if retention_days is not None else LOG_RETENTION_DAYS
    if retention <= 0:
        retention = DEFAULT_LOG_RETENTION_DAYS

    log_dir_path = Path(log_dir)
    log_dir_path.mkdir(parents=True, exist_ok=True)

    formatter: logging.Formatter
    if json_output:
        formatter = _JsonFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )

    masking = MaskingFilter()

    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # stdout handler
    import sys

    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    stream.addFilter(masking)
    root.addHandler(stream)

    # rotating file handler (日次ローテーション、保持日数 = retention)
    file_handler = logging.handlers.TimedRotatingFileHandler(
        filename=str(log_dir_path / "feature_locator.log"),
        when="midnight",
        interval=1,
        backupCount=retention,
        encoding="utf-8",
        utc=False,
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(masking)
    root.addHandler(file_handler)

    # audit logger (伝播 OFF、独立 handler、masking なし)
    audit_logger = logging.getLogger(_AUDIT_LOGGER_NAME)
    for h in list(audit_logger.handlers):
        audit_logger.removeHandler(h)
    audit_logger.propagate = False
    audit_logger.setLevel(logging.INFO)
    audit_file = logging.handlers.TimedRotatingFileHandler(
        filename=str(log_dir_path / "audit.log"),
        when="midnight",
        interval=1,
        backupCount=retention,
        encoding="utf-8",
        utc=False,
    )
    audit_file.setFormatter(formatter)
    audit_logger.addHandler(audit_file)


def get_audit_logger() -> logging.Logger:
    """監査ログ専用 logger を返す (hash chain writer / audit_service が利用)。

    Notes:
        ``configure_logging`` 未呼出時でも logger インスタンス自体は返るが、
        handler が空のため何も出力されない。CLI ``main()`` で必ず初期化される。
    """
    return logging.getLogger(_AUDIT_LOGGER_NAME)
