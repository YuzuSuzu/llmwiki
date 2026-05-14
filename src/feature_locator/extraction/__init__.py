"""機能抽出 glue layer (T09 Phase 3)。

``application.extractor_service`` から ``db.raw`` を直接 import すると
``.importlinter`` ``no_raw_db_from_application`` 契約に違反するため、
本パッケージ (auth.db_gateways / acl.db_gateways と同型) で吸収する。
"""

from feature_locator.extraction.db_gateways import (
    SqlAlchemyExtractionGateway,
)

__all__ = ["SqlAlchemyExtractionGateway"]
