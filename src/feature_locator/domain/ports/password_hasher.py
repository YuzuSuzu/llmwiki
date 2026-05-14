"""PasswordHasher Port (T07 Phase 9a)。

domain 層から具象 (Argon2、bcrypt、PBKDF2 等) を分離するための抽象境界。
本番では infrastructure 層が Argon2 実装を提供する想定だが、
T07 では PoC 簡潔性のため domain.services 内に同梱して提供する
(import-linter 上は domain → infrastructure 禁止のため違反しない)。

参照: doc/output/04_architecture.md v0.4 §5.1 AuthN ミドルウェア
"""

from __future__ import annotations

from typing import Protocol


class PasswordHasher(Protocol):
    """パスワードハッシュ Port。

    実装は Argon2id を推奨 (NFR-S-18)。
    """

    def hash(self, password: str) -> str:
        """平文パスワードからハッシュ文字列を生成する。

        Args:
            password: 平文パスワード (UTF-8)。

        Returns:
            ``$argon2id$...`` 形式の hash 文字列。
        """
        ...

    def verify(self, password: str, hash_value: str) -> bool:
        """ハッシュと平文パスワードを照合する。

        Args:
            password: 平文パスワード。
            hash_value: ``hash()`` で生成済の hash 文字列。

        Returns:
            一致したら ``True``、不一致は ``False``。

        Notes:
            不正な hash 文字列も例外を出さず ``False`` を返す
            (列挙攻撃対策のためタイミングを定数化)。
        """
        ...

    def needs_rehash(self, hash_value: str) -> bool:
        """パラメータが古く再計算が必要かを返す。

        Args:
            hash_value: 既存 hash。

        Returns:
            パラメータが現在の方針と異なる (要再 hash) なら ``True``。
        """
        ...
