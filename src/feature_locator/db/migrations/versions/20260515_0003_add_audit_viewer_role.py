"""users テーブルに ``role`` カラムを追加し、audit_viewer ロールを導入する。

Revision ID: 0003_add_audit_viewer_role
Revises: 0002_audit_action_calibrate_quality
Create Date: 2026-05-15

T22-B (R2-N-3, audit_viewer role) 対応:
    監査担当 (CISO 室メンバ等) が admin 権限なしで audit_log を閲覧できるよう
    ``users.role`` カラムを追加する。設計書 ``doc/output/34_audit_viewer_role_design.md``
    §2.2 に従い、後方互換のため ``is_admin`` カラムは残し ``role`` を併存させる。

実装方針:
    SQLite は CHECK 制約付きで ``ADD COLUMN`` を許容するため、
    ``ALTER TABLE users ADD COLUMN role`` で追加し、その後既存 ``is_admin=1`` 行を
    ``role='admin'`` に一括 UPDATE する。``audit_viewer`` / ``general`` ロールの
    値は CHECK 制約で許容するのみで、本マイグレーションでは個別ユーザを追加しない。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_add_audit_viewer_role"
down_revision: str | None = "0002_audit_action_calibrate_quality"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """``users.role`` カラム + CHECK 制約を追加し、既存 admin を移行する。"""
    # SQLite は ADD COLUMN + CHECK を許容する。
    # general = 一般 (admin でない既存ユーザ)、audit_viewer = 監査閲覧専用。
    op.execute(
        "ALTER TABLE users "
        "ADD COLUMN role TEXT NOT NULL DEFAULT 'general' "
        "CHECK (role IN ('admin', 'audit_viewer', 'general'))"
    )
    # 既存 is_admin=1 を role='admin' に一回限り移行する。
    op.execute("UPDATE users SET role = 'admin' WHERE is_admin = 1")
    op.execute("CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)")


def downgrade() -> None:
    """``users.role`` カラムを削除する (SQLite 3.35+ は DROP COLUMN サポート)。

    Note:
        downgrade は本番運用では使わない (forward-only) 想定。
        SQLite 3.35 未満では失敗するが CI / 本番 (3.42+) では問題ない。
    """
    op.execute("DROP INDEX IF EXISTS idx_users_role")
    op.execute("ALTER TABLE users DROP COLUMN role")
