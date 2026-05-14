"""MaskingFilter のユニットテスト (T16 Phase 9c、NFR-S-14)。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from feature_locator.logging_setup import (
    MaskingFilter,
    _hash_value,
    _mask_path_in_message,
)


@pytest.fixture()
def masking_filter() -> MaskingFilter:
    return MaskingFilter()


def _make_record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="feature_locator.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=None,
        exc_info=None,
    )
    for k, v in extra.items():
        setattr(record, k, v)
    return record


class TestMaskingFilterPath:
    def test_absolute_windows_path_in_message_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        record = _make_record("scanning C:\\Users\\alice\\secret.docx now")
        assert masking_filter.filter(record) is True
        assert "C:\\Users\\alice\\secret.docx" not in record.msg
        assert "<hash:" in record.msg

    def test_unc_path_in_message_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        record = _make_record(
            "fetching \\\\server\\share\\dir\\foo.md", root="\\\\srv\\share"
        )
        assert masking_filter.filter(record) is True
        assert "\\\\server\\share" not in record.msg
        # extra フィールドの root も hash 化
        assert isinstance(record.root, str)
        assert record.root.startswith("<hash:")  # type: ignore[attr-defined]

    def test_extra_path_key_is_hashed(self, masking_filter: MaskingFilter) -> None:
        record = _make_record("done", path="C:/data/secret.csv")
        masking_filter.filter(record)
        assert record.path.startswith("<hash:")  # type: ignore[attr-defined]

    def test_pathlib_path_value_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        record = _make_record("done", source_path=Path("C:/data/x.md"))
        masking_filter.filter(record)
        assert isinstance(record.source_path, str)  # type: ignore[attr-defined]
        assert record.source_path.startswith("<hash:")  # type: ignore[attr-defined]


class TestMaskingFilterFeatureName:
    def test_feature_name_suffix_in_message_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        record = _make_record("processed 顧客管理機能 successfully")
        masking_filter.filter(record)
        assert "顧客管理機能" not in record.msg

    def test_canonical_name_extra_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        record = _make_record("done", canonical_name="売上集計機能")
        masking_filter.filter(record)
        assert record.canonical_name.startswith("<hash:")  # type: ignore[attr-defined]

    def test_api_suffix_is_hashed(self, masking_filter: MaskingFilter) -> None:
        record = _make_record("call to 認証API failed")
        masking_filter.filter(record)
        assert "認証API" not in record.msg


class TestMaskingFilterAuditBypass:
    def test_audit_logger_is_not_masked(self, masking_filter: MaskingFilter) -> None:
        record = logging.LogRecord(
            name="feature_locator.audit",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="raw audit payload C:\\Users\\x.md",
            args=None,
            exc_info=None,
        )
        record.path = "C:\\Users\\x.md"
        masking_filter.filter(record)
        # audit は素通し
        assert "C:\\Users\\x.md" in record.msg
        assert record.path == "C:\\Users\\x.md"


class TestHelpers:
    def test_hash_value_is_deterministic(self) -> None:
        assert _hash_value("abc") == _hash_value("abc")

    def test_mask_path_handles_empty(self) -> None:
        assert _mask_path_in_message("") == ""

    def test_mask_path_handles_no_path(self) -> None:
        assert _mask_path_in_message("hello world") == "hello world"
