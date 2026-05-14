"""類似機能 / 影響範囲調査 glue 層 (T10 Phase 4)。

``application.similarity_service`` / ``application.impact_service`` から
``db.raw`` を直接 import せずに済むための薄い委譲層を提供する
(``auth`` / ``acl`` / ``extraction`` と同型)。
"""

from feature_locator.similarity.db_gateways import (
    CooccurrenceUpsert,
    FileForGroup,
    SimilarityUpsert,
    SqlAlchemySimilarityGateway,
)

__all__ = [
    "CooccurrenceUpsert",
    "FileForGroup",
    "SimilarityUpsert",
    "SqlAlchemySimilarityGateway",
]
