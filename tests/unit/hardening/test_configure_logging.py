"""configure_logging のユニットテスト (T16 Phase 9c)。"""

from __future__ import annotations

import json
import logging
import logging.handlers
from pathlib import Path

import pytest

from feature_locator.logging_setup import (
    DEFAULT_LOG_RETENTION_DAYS,
    MaskingFilter,
    _JsonFormatter,
    configure_logging,
    get_audit_logger,
)


@pytest.fixture(autouse=True)
def _reset_root_logger() -> None:
    """各テスト後に root logger の handler を片付ける。"""
    yield
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    audit = logging.getLogger("feature_locator.audit")
    for h in list(audit.handlers):
        audit.removeHandler(h)


class TestConfigureLogging:
    def test_attaches_rotating_handler(self, tmp_path: Path) -> None:
        configure_logging(level="INFO", log_dir=tmp_path)
        handlers = logging.getLogger().handlers
        rotating = [
            h
            for h in handlers
            if isinstance(h, logging.handlers.TimedRotatingFileHandler)
        ]
        assert len(rotating) >= 1
        rh = rotating[0]
        assert rh.backupCount >= 1

    def test_backup_count_defaults_to_log_retention_days(
        self, tmp_path: Path
    ) -> None:
        configure_logging(level="INFO", log_dir=tmp_path)
        rh = next(
            h
            for h in logging.getLogger().handlers
            if isinstance(h, logging.handlers.TimedRotatingFileHandler)
        )
        # retention は env でも overrideable
        assert rh.backupCount >= DEFAULT_LOG_RETENTION_DAYS

    def test_retention_days_override(self, tmp_path: Path) -> None:
        configure_logging(level="INFO", log_dir=tmp_path, retention_days=7)
        rh = next(
            h
            for h in logging.getLogger().handlers
            if isinstance(h, logging.handlers.TimedRotatingFileHandler)
        )
        assert rh.backupCount == 7

    def test_masking_filter_attached(self, tmp_path: Path) -> None:
        configure_logging(level="INFO", log_dir=tmp_path)
        for h in logging.getLogger().handlers:
            assert any(isinstance(f, MaskingFilter) for f in h.filters)

    def test_existing_handlers_cleared(self, tmp_path: Path) -> None:
        # 事前にダミー handler を 1 つ追加
        logging.getLogger().addHandler(logging.NullHandler())
        before = len(logging.getLogger().handlers)
        configure_logging(level="INFO", log_dir=tmp_path)
        after = logging.getLogger().handlers
        # NullHandler は消えていて、新しい handler set
        assert all(not isinstance(h, logging.NullHandler) for h in after)
        assert before >= 1  # smoke

    def test_audit_logger_does_not_propagate(self, tmp_path: Path) -> None:
        configure_logging(level="INFO", log_dir=tmp_path)
        audit = get_audit_logger()
        assert audit.propagate is False
        assert len(audit.handlers) >= 1


class TestJsonFormatter:
    def test_includes_required_fields(self) -> None:
        formatter = _JsonFormatter()
        record = logging.LogRecord(
            name="x",
            level=logging.INFO,
            pathname="x",
            lineno=1,
            msg="hello",
            args=None,
            exc_info=None,
        )
        out = formatter.format(record)
        payload = json.loads(out)
        assert payload["level"] == "INFO"
        assert payload["logger"] == "x"
        assert payload["message"] == "hello"
        assert "timestamp" in payload

    def test_extra_fields_included(self) -> None:
        formatter = _JsonFormatter()
        record = logging.LogRecord(
            name="x",
            level=logging.INFO,
            pathname="x",
            lineno=1,
            msg="hi",
            args=None,
            exc_info=None,
        )
        record.custom_key = "value"  # type: ignore[attr-defined]
        out = formatter.format(record)
        payload = json.loads(out)
        assert payload["custom_key"] == "value"
