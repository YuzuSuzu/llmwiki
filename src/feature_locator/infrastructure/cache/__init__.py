"""3 層 ACL キャッシュ (T15 Phase 9b、ADR-005)。

レイヤ:
    - L1: ``L1BitmapCache`` (プロセス内、pyroaring BitMap、TTL 5 分)
    - L2: ``L2AclCache`` (SQLite ``acl_cache``、TTL 15 分)
    - L3: NTFS pull verify (非同期、``AclInvalidationQueue`` 経由)

統合: ``AclCacheOrchestrator`` (Fail Closed NFR-S-12)
"""

from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
    AclCacheOrchestrator,
    AclResolutionError,
)
from feature_locator.infrastructure.cache.l1_bitmap_cache import L1BitmapCache
from feature_locator.infrastructure.cache.l2_acl_cache import L2AclCache

__all__ = [
    "AclCacheOrchestrator",
    "AclResolutionError",
    "L1BitmapCache",
    "L2AclCache",
]
