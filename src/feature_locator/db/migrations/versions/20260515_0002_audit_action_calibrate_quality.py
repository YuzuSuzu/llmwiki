"""audit_log CHECK 制約に ``calibrate_quality`` を追加。

Revision ID: 0002_audit_action_calibrate_quality
Revises: 0001_initial_schema
Create Date: 2026-05-15

Round 2 DR M-6 対応:
    ``scripts/calibrate_quality.py`` (および ``feature_locator.cli calibrate-quality``)
    の実行を audit_log に記録するため、CHECK 制約に ``calibrate_quality`` 値を追加する。

実装方針:
    SQLite は CHECK 制約のオンライン ALTER をサポートしないため、
    ``audit_log`` を re-create する手順 (`ALTER TABLE ... RENAME` →
    `CREATE TABLE` → `INSERT INTO ... SELECT`) で適用する。
    hash chain (prev_hash / row_hash) は本マイグレーションでは触れず、
    既存行をそのまま移送する。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_audit_action_calibrate_quality"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_NEW_CHECK_ACTIONS = (
    "'login', 'logout', 'totp_verified', 'search', 'similar_features', "
    "'impact_analysis', 'feature_projects', 'folder_profile', 'evidence', "
    "'ask', 'copy_event', 'admin_user_add', 'admin_user_disable', "
    "'admin_totp_reset', 'admin_audit_view', 'dict_business_edit', "
    "'step_up_locked', 'wiki_view', 'calibrate_quality'"
)

_OLD_CHECK_ACTIONS = (
    "'login', 'logout', 'totp_verified', 'search', 'similar_features', "
    "'impact_analysis', 'feature_projects', 'folder_profile', 'evidence', "
    "'ask', 'copy_event', 'admin_user_add', 'admin_user_disable', "
    "'admin_totp_reset', 'admin_audit_view', 'dict_business_edit', "
    "'step_up_locked', 'wiki_view'"
)


def _recreate_audit_log(allowed_actions: str) -> None:
    """audit_log を新しい CHECK 制約で再生成する (SQLite 互換)。"""
    op.execute("PRAGMA foreign_keys=OFF")
    op.execute("DROP INDEX IF EXISTS idx_audit_user")
    op.execute("DROP INDEX IF EXISTS idx_audit_action")
    op.execute("DROP INDEX IF EXISTS idx_audit_ts")
    op.execute("ALTER TABLE audit_log RENAME TO _audit_log_old")
    op.execute(f"""
        CREATE TABLE audit_log (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT NOT NULL,
            resource_type TEXT,
            resource_id INTEGER,
            allowed INTEGER NOT NULL,
            query_hash TEXT,
            metadata TEXT,
            prev_hash TEXT NOT NULL,
            row_hash TEXT NOT NULL,
            ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (action IN ({allowed_actions})),
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL
        )
    """)
    op.execute("""
        INSERT INTO audit_log (
            audit_id, user_id, action, resource_type, resource_id,
            allowed, query_hash, metadata, prev_hash, row_hash, ts
        )
        SELECT audit_id, user_id, action, resource_type, resource_id,
               allowed, query_hash, metadata, prev_hash, row_hash, ts
        FROM _audit_log_old
    """)
    op.execute("DROP TABLE _audit_log_old")
    op.execute("CREATE INDEX idx_audit_user ON audit_log(user_id, ts DESC)")
    op.execute("CREATE INDEX idx_audit_action ON audit_log(action, ts DESC)")
    op.execute("CREATE INDEX idx_audit_ts ON audit_log(ts DESC)")
    op.execute("PRAGMA foreign_keys=ON")


def upgrade() -> None:
    """新 CHECK 制約 (``calibrate_quality`` 含) で再生成する。"""
    _recreate_audit_log(_NEW_CHECK_ACTIONS)


def downgrade() -> None:
    """``calibrate_quality`` を含まない旧 CHECK 制約に戻す。

    Note:
        downgrade 時に audit_log 内に ``calibrate_quality`` 行が残っていると
        CHECK 違反となるが、本テーブルの hash chain 整合性維持のため
        既存行の削除は行わない。本マイグレーションの downgrade は
        本番運用では使わない (forward-only) 想定。
    """
    _recreate_audit_log(_OLD_CHECK_ACTIONS)
