"""Initial schema: 16 テーブル + FTS5 + トリガ。

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-05-14

出典:
- doc/output/02_functional_design.md v0.3 §3 (16 テーブル)
- doc/output/04_architecture.md v0.3 §10 ERD
- doc/output/01_requirements.md v0.9 NFR-S-23 (DPAPI), FR-15 (NTFS Hybrid 同期)

宣言順 (FD-C1 修正済、依存逆順):
1. folders → files → features → feature_aliases (コア)
2. file_acls / feature_acls / folder_acls / acl_sync_state / acl_cache / acl_invalidation_queue
3. raw_fts (FTS5) + 同期トリガ (FD-C3 修正済)
4. feature_mentions / feature_cooccurrence / file_groups / feature_similarity
5. users / sessions (認証基盤、T07)
6. audit_log / audit_meta_log (hash chain)
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ============================================================
    # 1. コアテーブル: folders → files → features → feature_aliases
    # ============================================================

    op.execute("""
        CREATE TABLE folders (
            folder_id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_path TEXT NOT NULL UNIQUE,
            label TEXT,
            folder_type TEXT,
            summary_short TEXT,
            main_topics TEXT,
            representative_files TEXT,
            is_old_or_archive INTEGER NOT NULL DEFAULT 0,
            last_scanned_at TEXT,
            last_summarized_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("CREATE INDEX idx_folders_label ON folders(label)")
    op.execute("CREATE INDEX idx_folders_archive ON folders(is_old_or_archive)")

    op.execute("""
        CREATE TABLE files (
            file_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL UNIQUE,
            converted_path TEXT,
            folder_id INTEGER NOT NULL,
            file_name TEXT NOT NULL,
            extension TEXT NOT NULL,
            size_bytes INTEGER,
            modified_at TEXT,
            sha256 TEXT,
            body TEXT,  -- FD-M1: raw_fts トリガが参照
            status TEXT NOT NULL DEFAULT 'active',
            conversion_status TEXT NOT NULL DEFAULT 'pending',
            conversion_error TEXT,
            classifier_category TEXT,  -- requirements/design/implementation/test/other
            classifier_version INTEGER NOT NULL DEFAULT 1,
            file_group_id INTEGER,  -- file_groups への外部参照 (NULL 可、FD-C4)
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (folder_id) REFERENCES folders(folder_id)
        )
    """)
    op.execute("CREATE INDEX idx_files_folder ON files(folder_id)")
    op.execute("CREATE INDEX idx_files_sha256 ON files(sha256)")
    op.execute("CREATE INDEX idx_files_modified ON files(modified_at)")
    op.execute("CREATE INDEX idx_files_category ON files(classifier_category)")
    op.execute("CREATE INDEX idx_files_group ON files(file_group_id)")

    op.execute("""
        CREATE TABLE features (
            feature_id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT NOT NULL UNIQUE,
            feature_type TEXT,
            description_short TEXT,
            classifier_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("CREATE INDEX idx_features_type ON features(feature_type)")

    op.execute("""
        CREATE TABLE feature_aliases (
            alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
            feature_id INTEGER NOT NULL,
            alias TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.5,
            source TEXT NOT NULL DEFAULT 'rule',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(feature_id, alias),
            FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_aliases_alias ON feature_aliases(alias)")

    # ============================================================
    # 2. ACL テーブル群 (NFR-S-06, FR-15, NFR-S-22)
    # ============================================================

    op.execute("""
        CREATE TABLE file_acls (
            acl_id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL,
            sid TEXT NOT NULL,
            perm TEXT NOT NULL,  -- 'allow' | 'deny'
            source TEXT NOT NULL DEFAULT 'ntfs',
            synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(file_id, sid, perm),
            FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_file_acls_sid ON file_acls(sid)")
    op.execute("CREATE INDEX idx_file_acls_synced ON file_acls(synced_at)")

    op.execute("""
        CREATE TABLE feature_acls (
            acl_id INTEGER PRIMARY KEY AUTOINCREMENT,
            feature_id INTEGER NOT NULL,
            sid TEXT NOT NULL,
            perm TEXT NOT NULL,
            derived_from TEXT,  -- 派生元の説明 (FR-17 機能 ACL は file ACL の積集合から導出)
            synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(feature_id, sid, perm),
            FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_feature_acls_sid ON feature_acls(sid)")

    op.execute("""
        CREATE TABLE folder_acls (
            acl_id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id INTEGER NOT NULL,
            sid TEXT NOT NULL,
            perm TEXT NOT NULL,
            inherited INTEGER NOT NULL DEFAULT 0,
            synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(folder_id, sid, perm),
            FOREIGN KEY (folder_id) REFERENCES folders(folder_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_folder_acls_sid ON folder_acls(sid)")

    op.execute("""
        CREATE TABLE acl_sync_state (
            path TEXT PRIMARY KEY,
            ntfs_sd_hash TEXT NOT NULL,
            last_synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            drift_detected INTEGER NOT NULL DEFAULT 0
        )
    """)

    op.execute("""
        CREATE TABLE acl_cache (
            cache_id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT NOT NULL,
            file_id INTEGER NOT NULL,
            can_read INTEGER NOT NULL,
            evaluated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(sid, file_id),
            FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_acl_cache_sid ON acl_cache(sid)")
    op.execute("CREATE INDEX idx_acl_cache_evaluated ON acl_cache(evaluated_at)")

    op.execute("""
        CREATE TABLE acl_invalidation_queue (
            queue_id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT,
            file_id INTEGER,
            reason TEXT NOT NULL,
            enqueued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            processed_at TEXT
        )
    """)
    # 部分インデックス (FD-C2): processed_at IS NULL のみ高速参照
    op.execute("""
        CREATE INDEX idx_acl_queue_pending
        ON acl_invalidation_queue(queue_id)
        WHERE processed_at IS NULL
    """)

    # ============================================================
    # 3. FTS5 + 同期トリガ (FD-C3 修正済)
    # ============================================================

    op.execute("""
        CREATE VIRTUAL TABLE raw_fts USING fts5(
            source_path,
            converted_path,
            folder_path,
            file_name,
            content,
            file_id UNINDEXED
        )
    """)

    # FD-C3: files の挿入/削除/更新で raw_fts を同期
    op.execute("""
        CREATE TRIGGER raw_fts_after_insert AFTER INSERT ON files BEGIN
            INSERT INTO raw_fts(rowid, source_path, converted_path, folder_path, file_name, content, file_id)
            VALUES (
                NEW.file_id,
                NEW.source_path,
                COALESCE(NEW.converted_path, ''),
                (SELECT folder_path FROM folders WHERE folder_id = NEW.folder_id),
                NEW.file_name,
                COALESCE(NEW.body, ''),
                NEW.file_id
            );
        END
    """)

    op.execute("""
        CREATE TRIGGER raw_fts_after_delete AFTER DELETE ON files BEGIN
            DELETE FROM raw_fts WHERE rowid = OLD.file_id;
        END
    """)

    op.execute("""
        CREATE TRIGGER raw_fts_after_update_content AFTER UPDATE OF body, converted_path ON files BEGIN
            UPDATE raw_fts
            SET content = COALESCE(NEW.body, ''),
                converted_path = COALESCE(NEW.converted_path, '')
            WHERE rowid = NEW.file_id;
        END
    """)

    # ============================================================
    # 4. 集計・事前計算テーブル (FR-04, FR-06, FR-27, FR-29)
    # ============================================================

    op.execute("""
        CREATE TABLE feature_mentions (
            mention_id INTEGER PRIMARY KEY AUTOINCREMENT,
            feature_id INTEGER,
            alias TEXT NOT NULL,
            file_id INTEGER NOT NULL,
            folder_path TEXT NOT NULL,
            hit_count INTEGER NOT NULL DEFAULT 1,
            confidence REAL NOT NULL DEFAULT 0.5,
            snippet TEXT,  -- 最大 300 文字 (AC-01.4)
            sheet_name TEXT,
            page_number INTEGER,
            classifier_category TEXT,
            classifier_version INTEGER NOT NULL DEFAULT 1,
            detected_by TEXT NOT NULL DEFAULT 'keyword',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE SET NULL,
            FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_mentions_feature ON feature_mentions(feature_id)")
    op.execute("CREATE INDEX idx_mentions_file ON feature_mentions(file_id)")
    op.execute("CREATE INDEX idx_mentions_category ON feature_mentions(classifier_category)")

    op.execute("""
        CREATE TABLE feature_cooccurrence (
            pair_id INTEGER PRIMARY KEY AUTOINCREMENT,
            feature_left INTEGER NOT NULL,
            feature_right INTEGER NOT NULL,
            same_file_count INTEGER NOT NULL DEFAULT 0,
            same_folder_count INTEGER NOT NULL DEFAULT 0,
            score REAL NOT NULL DEFAULT 0.0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(feature_left, feature_right),
            CHECK (feature_left < feature_right),
            FOREIGN KEY (feature_left) REFERENCES features(feature_id) ON DELETE CASCADE,
            FOREIGN KEY (feature_right) REFERENCES features(feature_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_cooc_left ON feature_cooccurrence(feature_left)")
    op.execute("CREATE INDEX idx_cooc_right ON feature_cooccurrence(feature_right)")
    op.execute("CREATE INDEX idx_cooc_score ON feature_cooccurrence(score DESC)")

    op.execute("""
        CREATE TABLE file_groups (
            group_id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_key TEXT NOT NULL UNIQUE,
            representative_file_id INTEGER,  -- FD-C4: NULL 可 (二段 INSERT)
            edit_distance_threshold INTEGER NOT NULL DEFAULT 3,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (representative_file_id) REFERENCES files(file_id) ON DELETE SET NULL
        )
    """)

    op.execute("""
        CREATE TABLE feature_similarity (
            similarity_id INTEGER PRIMARY KEY AUTOINCREMENT,
            feature_id INTEGER NOT NULL,
            similar_feature_id INTEGER NOT NULL,
            score REAL NOT NULL,
            reason TEXT,
            computed_by TEXT NOT NULL DEFAULT 'co_occurrence',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(feature_id, similar_feature_id),
            CHECK (feature_id != similar_feature_id),
            FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE,
            FOREIGN KEY (similar_feature_id) REFERENCES features(feature_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_similarity_feature ON feature_similarity(feature_id, score DESC)")

    # ============================================================
    # 5. 認証 (T07 Phase 9a)
    # ============================================================

    op.execute("""
        CREATE TABLE users (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT,
            sid TEXT UNIQUE,  -- Windows SID、NULL は未マップ (全クエリで 403)
            password_hash TEXT NOT NULL,  -- Argon2id
            totp_secret TEXT,  -- 管理者必須、DPAPI 保護下の暗号化文字列
            is_admin INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',  -- active/disabled
            lockout_until TEXT,  -- ロックアウト解除時刻
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (status IN ('active', 'disabled'))
        )
    """)
    op.execute("CREATE INDEX idx_users_sid ON users(sid)")
    op.execute("CREATE INDEX idx_users_status ON users(status)")

    op.execute("""
        CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY,  -- 暗号学的乱数文字列
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL,
            csrf_token_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_totp_at TEXT,  -- NFR-S-26 step-up MFA grace 検査用
            step_up_verified_at TEXT,
            ip_address TEXT,
            user_agent TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_sessions_user ON sessions(user_id)")
    op.execute("CREATE INDEX idx_sessions_expires ON sessions(expires_at)")

    # ============================================================
    # 6. 監査ログ (NFR-S-13, ADR-013 hash chain)
    # ============================================================

    op.execute("""
        CREATE TABLE audit_log (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT NOT NULL,
            resource_type TEXT,
            resource_id INTEGER,
            allowed INTEGER NOT NULL,  -- 0 = deny, 1 = allow
            query_hash TEXT,  -- クエリ文字列の hash (NFR-S-14 平文保存禁止)
            metadata TEXT,  -- JSON、機密フィールドは ID のみ
            prev_hash TEXT NOT NULL,  -- hash chain
            row_hash TEXT NOT NULL,
            ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (action IN (
                'login', 'logout', 'totp_verified', 'search', 'similar_features',
                'impact_analysis', 'feature_projects', 'folder_profile', 'evidence',
                'ask', 'copy_event', 'admin_user_add', 'admin_user_disable',
                'admin_totp_reset', 'admin_audit_view', 'dict_business_edit',
                'step_up_locked', 'wiki_view'
            )),
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL
        )
    """)
    op.execute("CREATE INDEX idx_audit_user ON audit_log(user_id, ts DESC)")
    op.execute("CREATE INDEX idx_audit_action ON audit_log(action, ts DESC)")
    op.execute("CREATE INDEX idx_audit_ts ON audit_log(ts DESC)")

    op.execute("""
        CREATE TABLE audit_meta_log (
            meta_id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id INTEGER,
            action TEXT NOT NULL,  -- audit_log_view 等
            target_range TEXT,  -- 閲覧範囲
            prev_hash TEXT NOT NULL,
            row_hash TEXT NOT NULL,
            ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (actor_user_id) REFERENCES users(user_id) ON DELETE SET NULL
        )
    """)
    op.execute("CREATE INDEX idx_audit_meta_actor ON audit_meta_log(actor_user_id, ts DESC)")

    # change_log: スキャナのファイル変更履歴 (差分検知用)
    op.execute("""
        CREATE TABLE change_log (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            source_path TEXT NOT NULL,
            change_type TEXT NOT NULL,  -- added/modified/deleted
            old_sha256 TEXT,
            new_sha256 TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (change_type IN ('added', 'modified', 'deleted'))
        )
    """)
    op.execute("CREATE INDEX idx_change_run ON change_log(run_id)")
    op.execute("CREATE INDEX idx_change_source ON change_log(source_path)")


def downgrade() -> None:
    """初期スキーマの全削除 (逆順)。"""
    op.execute("DROP TABLE IF EXISTS change_log")
    op.execute("DROP TABLE IF EXISTS audit_meta_log")
    op.execute("DROP TABLE IF EXISTS audit_log")
    op.execute("DROP TABLE IF EXISTS sessions")
    op.execute("DROP TABLE IF EXISTS users")
    op.execute("DROP TABLE IF EXISTS feature_similarity")
    op.execute("DROP TABLE IF EXISTS file_groups")
    op.execute("DROP TABLE IF EXISTS feature_cooccurrence")
    op.execute("DROP TABLE IF EXISTS feature_mentions")
    op.execute("DROP TRIGGER IF EXISTS raw_fts_after_update_content")
    op.execute("DROP TRIGGER IF EXISTS raw_fts_after_delete")
    op.execute("DROP TRIGGER IF EXISTS raw_fts_after_insert")
    op.execute("DROP TABLE IF EXISTS raw_fts")
    op.execute("DROP TABLE IF EXISTS acl_invalidation_queue")
    op.execute("DROP TABLE IF EXISTS acl_cache")
    op.execute("DROP TABLE IF EXISTS acl_sync_state")
    op.execute("DROP TABLE IF EXISTS folder_acls")
    op.execute("DROP TABLE IF EXISTS feature_acls")
    op.execute("DROP TABLE IF EXISTS file_acls")
    op.execute("DROP TABLE IF EXISTS feature_aliases")
    op.execute("DROP TABLE IF EXISTS features")
    op.execute("DROP TABLE IF EXISTS files")
    op.execute("DROP TABLE IF EXISTS folders")
