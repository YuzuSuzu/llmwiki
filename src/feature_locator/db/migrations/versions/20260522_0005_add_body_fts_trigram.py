"""本文 FTS5 検索用 ``body_fts`` (trigram tokenizer) 追加 (T24-AQ)。

Revision ID: 0005_add_body_fts_trigram
Revises: 0004_search_indexes
Create Date: 2026-05-22

背景:
    既存 ``raw_fts`` はデフォルト (unicode61) トークナイザを使用しており、
    日本語テキストは単語境界が取れず ``MATCH '賢者'`` 等で 0 件を返す。
    Word/Excel/PowerPoint の本文を根拠とした検索を実現するには、
    日本語に強い 3-gram トークナイザでの全文インデックスが必要。

対応:
    1. SQLite 3.34+ で標準提供される ``trigram`` トークナイザを用いた
       ``body_fts`` 仮想テーブルを追加。
    2. ``files`` テーブルの INSERT / DELETE / UPDATE OF body トリガで
       自動同期する (既存 ``raw_fts_after_*`` と同型)。
    3. 既存 ``files.body`` を ``body_fts`` に一度だけ populate する。

ロールバック:
    forward-only 想定だが、開発環境用に DROP TRIGGER / DROP TABLE を提供する。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_add_body_fts_trigram"
down_revision: str | None = "0004_search_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """``body_fts`` 仮想テーブル + 同期トリガ + 初期 populate。"""
    # 1) body_fts: 本文専用 FTS5 (trigram tokenizer)
    #    file_id は UNINDEXED にして、検索後の JOIN キーとしてだけ保持する。
    op.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS body_fts USING fts5(
            content,
            file_id UNINDEXED,
            tokenize = 'trigram'
        )
        """
    )

    # 2) files への INSERT で body_fts に挿入。
    #    body が NULL の場合は空文字を入れる (検索でヒットしないだけで害なし)。
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS body_fts_after_insert
        AFTER INSERT ON files BEGIN
            INSERT INTO body_fts(rowid, content, file_id)
            VALUES (NEW.file_id, COALESCE(NEW.body, ''), NEW.file_id);
        END
        """
    )

    # 3) files の DELETE で body_fts からも削除する。
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS body_fts_after_delete
        AFTER DELETE ON files BEGIN
            DELETE FROM body_fts WHERE rowid = OLD.file_id;
        END
        """
    )

    # 4) files.body 更新時に body_fts を同期する。
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS body_fts_after_update_body
        AFTER UPDATE OF body ON files BEGIN
            UPDATE body_fts
            SET content = COALESCE(NEW.body, '')
            WHERE rowid = NEW.file_id;
        END
        """
    )

    # 5) 既存 files.body を body_fts に populate する (1 回だけ)。
    #    既に存在する rowid と衝突しないよう INSERT OR IGNORE。
    op.execute(
        """
        INSERT OR IGNORE INTO body_fts(rowid, content, file_id)
        SELECT file_id, COALESCE(body, ''), file_id
          FROM files
         WHERE status = 'active'
        """
    )


def downgrade() -> None:
    """逆順でトリガ → テーブル削除 (forward-only 想定)。"""
    op.execute("DROP TRIGGER IF EXISTS body_fts_after_update_body")
    op.execute("DROP TRIGGER IF EXISTS body_fts_after_delete")
    op.execute("DROP TRIGGER IF EXISTS body_fts_after_insert")
    op.execute("DROP TABLE IF EXISTS body_fts")
