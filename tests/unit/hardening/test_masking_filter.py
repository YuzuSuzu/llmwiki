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


class TestMaskingFilterSensitiveKeys:
    """R2-M-5 で追加された sensitive キーが extra で hash 化されること。"""

    @pytest.mark.parametrize(
        "key,value",
        [
            ("session_id", "abc123def456"),
            ("sid", "S-1-5-21-1-2-3-1001"),
            ("user_sid", "S-1-5-21-9-9-9-9999"),
            ("username", "alice@example.com"),
            ("user_id", "1234"),
            ("email", "alice@example.com"),
            ("csrf_token", "csrf-token-value"),
            ("bearer_token", "bearer-xyz"),
            ("token", "token-xyz"),
            ("password", "P@ssw0rd"),
            ("totp_code", "123456"),
            ("totp_secret", "JBSWY3DPEHPK3PXP"),
        ],
    )
    def test_sensitive_extra_keys_are_hashed(
        self,
        masking_filter: MaskingFilter,
        key: str,
        value: str,
    ) -> None:
        """``extra`` に sensitive キーが乗っていれば hash 置換される。"""
        record = _make_record("event", **{key: value})
        masking_filter.filter(record)
        masked = getattr(record, key)
        assert isinstance(masked, str)
        assert masked.startswith("<hash:")
        assert value not in masked


class TestMaskingFilterRegex:
    """R2-M-5 で追加された SID / email / JWT regex の挙動。"""

    def test_sid_in_message_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """Windows SID が message 中で hash 置換される。"""
        record = _make_record("user S-1-5-21-1111-2222-3333-1001 logged in")
        masking_filter.filter(record)
        assert "S-1-5-21-1111-2222-3333-1001" not in record.msg
        assert "<hash:" in record.msg

    def test_short_sid_like_string_is_not_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """セグメント不足の擬似 SID は false positive 回避で素通し。"""
        record = _make_record("token S-1-5 is short")
        masking_filter.filter(record)
        assert "S-1-5" in record.msg

    def test_email_in_message_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """email アドレスが hash 置換される。"""
        record = _make_record("notify alice@example.com about update")
        masking_filter.filter(record)
        assert "alice@example.com" not in record.msg
        assert "<hash:" in record.msg

    def test_jwt_like_token_is_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """40 文字以上の base64url 風文字列が hash 置換される。"""
        token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9-payload-signature"
        record = _make_record(f"Authorization Bearer {token} accepted")
        masking_filter.filter(record)
        assert token not in record.msg
        assert "<hash:" in record.msg

    def test_short_random_string_is_not_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """39 文字以下のランダム文字列は false positive 回避で素通し。"""
        short_id = "abc123def456"  # 12 文字
        record = _make_record(f"trace_id={short_id} processed")
        masking_filter.filter(record)
        assert short_id in record.msg

    def test_normal_words_are_not_hashed(
        self, masking_filter: MaskingFilter
    ) -> None:
        """通常の英単語は hash 置換されない。"""
        record = _make_record("hello world this is a normal log line")
        masking_filter.filter(record)
        assert record.msg == "hello world this is a normal log line"
