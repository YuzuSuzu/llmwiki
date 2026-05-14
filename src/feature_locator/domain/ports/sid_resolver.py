"""SidResolver Port (T07 Phase 9a)。

ログイン名 → Windows SID 変換の抽象境界。
具象は ``infrastructure.credential.sid_resolver.LookupAccountSidResolver``
(pywin32 経由)、テストでは ``FakeSidResolver`` を注入する。

参照: doc/output/01_requirements.md v1.0 FR-16 (SID マッピング)
"""

from __future__ import annotations

from typing import Protocol


class SidResolver(Protocol):
    """username → SID 解決 Port。"""

    def resolve_username_to_sid(self, username: str) -> str | None:
        """ローカル / AD のログイン名から SID 文字列を取得する。

        Args:
            username: ``DOMAIN\\user`` / ``user`` / ``user@example.com`` 等。

        Returns:
            ``S-1-5-21-...`` 形式の SID 文字列。
            解決不能なら ``None`` (404 相当、404 と 401 は区別する)。
        """
        ...
