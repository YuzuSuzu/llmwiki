"""SearchService スケーラビリティ用インデックス追加 (T24-L)。

Revision ID: 0004_search_indexes
Revises: 0003_add_audit_viewer_role
Create Date: 2026-05-17

背景:
    ``application.search.search_service.SearchService.search`` は
    features 全件 LIKE スキャン + 機能ごとの mentions/files JOIN を
    Python ループで呼び出すため、features 数 N に対して O(N) クエリと
    なっていた (T24-H P1 #4)。

対応:
    1. ``LOWER(canonical_name)`` の式インデックス。
       完全一致 / 前方一致系クエリで btree が効くようになる。
    2. ``feature_mentions(feature_id, file_id)`` の複合インデックス。
       SearchService が feature_id 群を IN 句で集約 JOIN する際の
       I/O を抑制する (file 件数集計と folder.label 取得の両方を加速)。

ロールバック:
    forward-only 想定だが、開発環境用に DROP INDEX を提供する。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_search_indexes"
down_revision: str | None = "0003_add_audit_viewer_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """検索向け index 2 本を追加する (IF NOT EXISTS で冪等)。"""
    # 1) features.canonical_name の式インデックス (LOWER で正規化)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_features_lower_name "
        "ON features(LOWER(canonical_name))"
    )
    # 2) feature_mentions の (feature_id, file_id) 複合 index
    #    既存の ``idx_mentions_feature`` (feature_id 単体) と併存可、
    #    検索 JOIN は (feature_id, file_id) covering index を優先利用する。
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_mentions_feature_file "
        "ON feature_mentions(feature_id, file_id)"
    )


def downgrade() -> None:
    """index を逆順で削除する (forward-only 想定)。"""
    op.execute("DROP INDEX IF EXISTS idx_mentions_feature_file")
    op.execute("DROP INDEX IF EXISTS idx_features_lower_name")
