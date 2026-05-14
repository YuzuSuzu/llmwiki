"""SessionTokenGenerator Port (T07 Phase 9a)。

セッション token / CSRF token の発行抽象。
テスト時は ``FakeSessionTokenGenerator`` で決定論的に差し替える。

参照: doc/output/02_functional_design.md v0.4 §2 (AuthN ミドルウェア)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class GeneratedSessionToken:
    """``SessionTokenGenerator.generate()`` の戻り値。

    Attributes:
        session_id: セッション一意 ID (URL-safe)。
        token: クライアントに返す bearer token (平文、Set-Cookie 用)。
        token_hash: DB に保存する token の sha256 hex。
        csrf_token: クライアントに返す CSRF token (平文)。
        csrf_token_hash: DB に保存する CSRF token の sha256 hex。
    """

    session_id: str
    token: str
    token_hash: str
    csrf_token: str
    csrf_token_hash: str


class SessionTokenGenerator(Protocol):
    """セッション token 発行 Port。"""

    def generate(self) -> GeneratedSessionToken:
        """新しいセッション token 一式を生成する。"""
        ...

    def hash_token(self, token: str) -> str:
        """提示された token を DB 保存用 hash に変換する (検証用)。

        Args:
            token: クライアントから受領した平文 token。

        Returns:
            sha256 hex (lowercase)。
        """
        ...
