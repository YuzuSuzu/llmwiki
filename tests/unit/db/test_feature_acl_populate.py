"""``feature_acls`` 派生 populate の単体テスト (BLK-1, FR-17)。

検証内容:
    1. ``populate_feature_acls_from_intersection`` が ``file_acls`` と
       ``feature_mentions`` の積集合から ``feature_acls`` を派生 INSERT する。
    2. ``deny`` 行も独立に派生される。
    3. 同一 (feature_id, sid, perm) は UNIQUE 制約で skip され idempotent。
    4. ``count_feature_acls`` で populate 状況を判定できる。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.db.connection import create_app_engine
from feature_locator.db.raw import acl_repo


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic head 適用。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_minimum_data(db_path: Path) -> None:
    """テスト用の最小データ (folders/files/features/mentions/file_acls) を挿入。"""
    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO folders (folder_path) VALUES ('/tmp/test')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO files (source_path, folder_id, file_name, extension, "
                "size_bytes, modified_at, sha256) "
                "VALUES ('/tmp/test/a.docx', 1, 'a.docx', '.docx', 100, "
                "'2026-01-01T00:00:00', 'h1')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO files (source_path, folder_id, file_name, extension, "
                "size_bytes, modified_at, sha256) "
                "VALUES ('/tmp/test/b.docx', 1, 'b.docx', '.docx', 200, "
                "'2026-01-01T00:00:00', 'h2')"
            )
        )
        conn.execute(
            text("INSERT INTO features (canonical_name) VALUES ('機能A')")
        )
        conn.execute(
            text("INSERT INTO features (canonical_name) VALUES ('機能B')")
        )
        # 機能A → file 1, 2 / 機能B → file 2
        conn.execute(
            text(
                "INSERT INTO feature_mentions "
                "(feature_id, alias, file_id, folder_path) "
                "VALUES (1, '機能A', 1, '/tmp/test')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feature_mentions "
                "(feature_id, alias, file_id, folder_path) "
                "VALUES (1, '機能A', 2, '/tmp/test')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feature_mentions "
                "(feature_id, alias, file_id, folder_path) "
                "VALUES (2, '機能B', 2, '/tmp/test')"
            )
        )
        # file_acls: sid=S-1 allow file 1, sid=S-2 allow file 2, sid=S-3 deny file 1
        conn.execute(
            text(
                "INSERT INTO file_acls (file_id, sid, perm, source) "
                "VALUES (1, 'S-1', 'allow', 'ntfs')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO file_acls (file_id, sid, perm, source) "
                "VALUES (2, 'S-2', 'allow', 'ntfs')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO file_acls (file_id, sid, perm, source) "
                "VALUES (1, 'S-3', 'deny', 'ntfs')"
            )
        )


@pytest.fixture
def populated_db(tmp_path: Path, project_root: Path) -> Path:
    """テスト用 DB に最小データ + ACL シードを投入する。"""
    db_path = tmp_path / "feature_acl.db"
    _apply_migrations(db_path, project_root)
    _insert_minimum_data(db_path)
    return db_path


def test_populate_creates_allow_and_deny_rows(populated_db: Path) -> None:
    """allow / deny ともに派生される。"""
    engine = create_app_engine(str(populated_db))
    inserted = acl_repo.populate_feature_acls_from_intersection(engine)
    # 期待: allow (機能A, S-1) (機能A, S-2) (機能B, S-2) deny (機能A, S-3)
    assert inserted == 4
    assert acl_repo.count_feature_acls(engine) == 4

    allowed_for_s1 = acl_repo.get_feature_acls_for_sid(engine, "S-1")
    assert 1 in allowed_for_s1
    # S-3 は deny のため allow 集合に含まれない
    allowed_for_s3 = acl_repo.get_feature_acls_for_sid(engine, "S-3")
    assert 1 not in allowed_for_s3


def test_populate_is_idempotent(populated_db: Path) -> None:
    """2 回目は UNIQUE で skip され件数増加しない。"""
    engine = create_app_engine(str(populated_db))
    first = acl_repo.populate_feature_acls_from_intersection(engine)
    second = acl_repo.populate_feature_acls_from_intersection(engine)
    assert first > 0
    assert second == 0
    assert acl_repo.count_feature_acls(engine) == first


def test_upsert_feature_acl_single(populated_db: Path) -> None:
    """単発の upsert_feature_acl が成功する。"""
    engine = create_app_engine(str(populated_db))
    new_id = acl_repo.upsert_feature_acl(
        engine,
        feature_id=1,
        sid="S-99",
        perm="allow",
        derived_from="manual_override",
    )
    assert new_id > 0
    again = acl_repo.upsert_feature_acl(
        engine, feature_id=1, sid="S-99", perm="allow"
    )
    assert again == 0  # UNIQUE で skip


def test_upsert_feature_acl_rejects_bad_perm(populated_db: Path) -> None:
    """perm 不正で ValueError。"""
    engine = create_app_engine(str(populated_db))
    with pytest.raises(ValueError):
        acl_repo.upsert_feature_acl(
            engine, feature_id=1, sid="S-X", perm="bogus"
        )
