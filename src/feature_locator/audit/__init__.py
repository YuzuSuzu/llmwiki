"""監査ログ glue パッケージ (T16 Phase 9c)。

``application.audit_service`` から ``db.raw.audit_repo`` を直接 import
することを避けるための非レイヤ glue。``auth`` / ``acl`` パッケージと
同じ設計 (import-linter ``no_raw_db_from_application`` 契約準拠)。
"""

from __future__ import annotations
