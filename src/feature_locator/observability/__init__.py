"""Observability 層 (T24-BC)。

異常検知 / incident 記録 / メトリクス export を担当する。

公開 API:
- :func:`emit_incident`: incident を ``log/alert/incidents.jsonl`` に Upsert
- :class:`Severity`: incident の重大度 enum
- :class:`IncidentLogger`: テスト用に注入可能なロガー実装

詳細仕様は ``doc/runbooks/incident_logging.md`` を参照。
"""

from __future__ import annotations

from feature_locator.observability.incident_logger import (
    INCIDENT_SCHEMA_VERSION,
    Category,
    IncidentLogger,
    Severity,
    emit_incident,
    get_default_logger,
    verify_chain,
)
from feature_locator.observability.process_runner import run_with_crash_detection

__all__ = [
    "INCIDENT_SCHEMA_VERSION",
    "Category",
    "IncidentLogger",
    "Severity",
    "emit_incident",
    "get_default_logger",
    "run_with_crash_detection",
    "verify_chain",
]
