"""ACL Provider 具象実装パッケージ (T15 Phase 9b)。

- ``NtfsAclProvider``: Windows + pywin32 を使う具象。
- ``FakeAclProvider``: 単体テスト用の決定論的フェイク。
"""

from feature_locator.infrastructure.acl.fake_acl_provider import (
    FakeAclProvider,
    FakeSidReuseDetector,
)
from feature_locator.infrastructure.acl.ntfs_acl_provider import NtfsAclProvider

__all__ = [
    "FakeAclProvider",
    "FakeSidReuseDetector",
    "NtfsAclProvider",
]
