"""認証ドメインモデル (T07 Phase 9a)。

``User`` / ``Session`` / ``UserStatus`` の凍結 dataclass を定義する。

出典:
- doc/output/01_requirements.md v1.0 FR-14 / FR-16 / FR-18 / FR-23
- doc/output/02_functional_design.md v0.4 §2 (AuthN ミドルウェア)
- ``db/migrations/versions/20260514_0001_initial_schema.py`` users/sessions DDL

凍結 dataclass を使う理由:
    認証セッションは「発行時点のスナップショット」を表す不変オブジェクト
    として扱うのが安全。状態遷移 (lockout 等) は repo 経由で行う。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class UserStatus(StrEnum):
    """``users.status`` の列挙 (DDL CHECK 制約と一致)。"""

    ACTIVE = "active"
    DISABLED = "disabled"


class UserRole(StrEnum):
    """``users.role`` の列挙 (migration 0003 CHECK 制約と一致)。

    T22-B (R2-N-3) で追加。``is_admin`` boolean との対応:
        - ``ADMIN``: 既存 ``is_admin=1``。全機能利用可。
        - ``AUDIT_VIEWER``: 監査ログ閲覧 + ユーザ一覧 read-only。書込操作は不可。
        - ``GENERAL``: 既存 ``is_admin=0``。一般利用 (search/ask 等)。
    """

    ADMIN = "admin"
    AUDIT_VIEWER = "audit_viewer"
    GENERAL = "general"


@dataclass(frozen=True)
class User:
    """``users`` テーブル 1 行のドメインビュー。

    Attributes:
        user_id: 自動採番 ID。
        username: 一意のログイン名。
        display_name: 表示名 (任意)。
        sid: Windows SID。``None`` は未マップ (全クエリで 403)。
        is_admin: ``True`` で管理者 (TOTP MFA 必須)。
        role: ``UserRole`` (admin / audit_viewer / general)。
        status: ``UserStatus`` (active / disabled)。
        failed_attempts: 連続失敗回数。
        lockout_until: ロック解除予定時刻 (``None`` は未ロック)。
        created_at: 作成時刻 (ISO8601 文字列)。
        updated_at: 更新時刻 (ISO8601 文字列)。
    """

    user_id: int
    username: str
    display_name: str | None
    sid: str | None
    is_admin: bool
    status: UserStatus
    failed_attempts: int
    lockout_until: datetime | None
    created_at: str
    updated_at: str
    role: UserRole = UserRole.GENERAL

    @property
    def is_active(self) -> bool:
        """``status == active`` かを返す。"""
        return self.status == UserStatus.ACTIVE

    @property
    def can_view_audit(self) -> bool:
        """audit_log 閲覧権限 (admin OR audit_viewer)。

        T22-B (R2-N-3): admin から audit_log 閲覧権限を切り出し、
        audit_viewer ロールにも許可する。書込系 (purge / user-add 等) は
        引き続き ``is_admin`` で判定すること。
        """
        return self.is_admin or self.role == UserRole.AUDIT_VIEWER


@dataclass(frozen=True)
class Session:
    """``sessions`` テーブル 1 行のドメインビュー。

    Attributes:
        session_id: 暗号学的乱数文字列 (PRIMARY KEY)。
        user_id: ``users.user_id`` 外部キー。
        token_hash: bearer token の sha256。
        csrf_token_hash: CSRF token の sha256。
        expires_at: 失効時刻。
        last_totp_at: 最終 TOTP 検証時刻 (step-up MFA grace 用)。
        step_up_verified_at: step-up MFA 完了時刻 (T16 で利用)。
        ip_address: 発行元 IP (監査用、None 可)。
        user_agent: 発行元 UA (監査用、None 可)。
        created_at: セッション作成時刻 (ISO8601)。
    """

    session_id: str
    user_id: int
    token_hash: str
    csrf_token_hash: str
    expires_at: datetime
    last_totp_at: datetime | None
    step_up_verified_at: datetime | None
    ip_address: str | None
    user_agent: str | None
    created_at: str
