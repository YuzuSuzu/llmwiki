"""CLI unit tests 共通 fixtures (T24-B)。

軽量 DB seed (folders / files / features / mentions / users) を提供し、
SearchService / AclQueryService の振る舞いを CLI 経由で検証できるようにする。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text
from sqlalchemy.engine import Engine
from typer.testing import CliRunner

from feature_locator.db.connection import create_app_engine


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic upgrade head を流す。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


def _insert_folder(engine: Engine, *, path: str, label: str | None = None) -> int:
    """folders に 1 行投入し folder_id を返す。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO folders (folder_path, label) VALUES (:p, :l) "
                "RETURNING folder_id"
            ),
            {"p": path, "l": label},
        )
        return int(res.scalar_one())


def _insert_file(
    engine: Engine,
    *,
    source_path: str,
    folder_id: int,
    file_name: str,
    extension: str = ".md",
    modified_at: str = "2026-05-14 10:00:00",
) -> int:
    """files に 1 行投入し file_id を返す。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO files (source_path, folder_id, file_name, "
                "       extension, size_bytes, modified_at, sha256, "
                "       status, conversion_status) "
                "VALUES (:sp, :fid, :fn, :ext, 100, :mod, :sha, "
                "       'active', 'success') RETURNING file_id"
            ),
            {
                "sp": source_path,
                "fid": folder_id,
                "fn": file_name,
                "ext": extension,
                "mod": modified_at,
                "sha": "x" * 64,
            },
        )
        return int(res.scalar_one())


def _insert_feature(engine: Engine, canonical_name: str) -> int:
    """features に 1 行投入し feature_id を返す。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO features (canonical_name) VALUES (:n) "
                "RETURNING feature_id"
            ),
            {"n": canonical_name},
        )
        return int(res.scalar_one())


def _insert_mention(
    engine: Engine,
    *,
    feature_id: int,
    alias: str,
    file_id: int,
    folder_path: str,
) -> int:
    """feature_mentions に 1 行投入し mention_id を返す。"""
    with engine.begin() as conn:
        res = conn.execute(
            text(
                "INSERT INTO feature_mentions ("
                " feature_id, alias, file_id, folder_path, hit_count, "
                " confidence, snippet, detected_by) "
                "VALUES (:fid, :a, :file_id, :fp, 1, 1.0, NULL, 'keyword') "
                "RETURNING mention_id"
            ),
            {
                "fid": feature_id,
                "a": alias,
                "file_id": file_id,
                "fp": folder_path,
            },
        )
        return int(res.scalar_one())


def _insert_user(
    engine: Engine,
    *,
    username: str,
    sid: str | None,
    is_admin: bool = False,
    role: str = "general",
) -> None:
    """users に 1 行投入する (CLI OBO 検証用)。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (sid, username, display_name, is_admin, "
                " status, role, password_hash, created_at, updated_at) "
                "VALUES (:sid, :u, :d, :a, 'active', :r, :ph, "
                " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "sid": sid,
                "u": username,
                "d": username,
                "a": 1 if is_admin else 0,
                "r": role,
                "ph": "argon2id$dummy",
            },
        )


@pytest.fixture(autouse=True)
def _skip_obo_process_sid_check(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """既存 OBO テスト互換のため、デフォルトで process SID 突合を bypass。

    T24-O P2 #2 で ``_verify_caller_process_sid`` が追加された。dev 環境
    (Linux CI / pywin32 不在) では WARN + fallback で従来通り通過するが、
    Windows + pywin32 インストール環境では「自己申告 SID と実 SID 不一致」
    で OBO テストが落ちる。

    本 autouse fixture は ``pywin32_available()`` を ``False`` に固定し、
    dev fallback 経路を強制することで CI / Windows dev 双方で挙動を
    安定させる。process_token 自体を検証したいテストは
    ``noautouse_obo_sid`` マーカで明示的に opt-out する。
    """
    if request.node.get_closest_marker("noautouse_obo_sid") is not None:
        return
    # cli.py 内の ``_verify_caller_process_sid`` は process_token モジュール
    # から動的 import するため、両方の import path に対して patch する。
    from feature_locator.infrastructure.credential import process_token

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)
    monkeypatch.setattr(process_token, "_win32security", None)
    monkeypatch.setattr(process_token, "_win32api", None)


@pytest.fixture()
def runner() -> CliRunner:
    """Typer CliRunner (新しい Click では stderr は自動分離される)。"""
    return CliRunner()


@pytest.fixture()
def search_db(tmp_path: Path, project_root: Path) -> Path:
    """``search-feature`` 用の最小 DB (3 features, 4 files)。

    構成:
        folder /proj/docs (label="ProjectA"):
            - spec_order.md (file_id=1)
            - spec_stock.md (file_id=2)
        folder /proj/src (label="ProjectB"):
            - service.md   (file_id=3)
        folder /proj/secret (label="Secret"):
            - secret.md    (file_id=4) — alice には不可視 (ACL 未付与)
        features:
            - 発注機能 (mentions: f1, f2, f3)
            - 在庫管理機能 (mentions: f1, f3)
            - 機密集計 (mentions: f4 only) — ACL 越しに alice からは消える
    """
    db = tmp_path / "search_cli.db"
    _apply_migrations(db, project_root)
    engine = create_app_engine(str(db))

    folder_docs = _insert_folder(engine, path="/proj/docs", label="ProjectA")
    folder_src = _insert_folder(engine, path="/proj/src", label="ProjectB")
    folder_secret = _insert_folder(engine, path="/proj/secret", label="Secret")

    f1 = _insert_file(
        engine, source_path="/proj/docs/spec_order.md",
        folder_id=folder_docs, file_name="spec_order.md",
    )
    f2 = _insert_file(
        engine, source_path="/proj/docs/spec_stock.md",
        folder_id=folder_docs, file_name="spec_stock.md",
    )
    f3 = _insert_file(
        engine, source_path="/proj/src/service.md",
        folder_id=folder_src, file_name="service.md",
    )
    f4 = _insert_file(
        engine, source_path="/proj/secret/secret.md",
        folder_id=folder_secret, file_name="secret.md",
    )

    feat_order = _insert_feature(engine, "発注機能")
    feat_stock = _insert_feature(engine, "在庫管理機能")
    feat_secret = _insert_feature(engine, "機密集計")

    for fid, fp in [(f1, "/proj/docs"), (f2, "/proj/docs"), (f3, "/proj/src")]:
        _insert_mention(
            engine, feature_id=feat_order, alias="発注機能",
            file_id=fid, folder_path=fp,
        )
    for fid, fp in [(f1, "/proj/docs"), (f3, "/proj/src")]:
        _insert_mention(
            engine, feature_id=feat_stock, alias="在庫管理機能",
            file_id=fid, folder_path=fp,
        )
    _insert_mention(
        engine, feature_id=feat_secret, alias="機密集計",
        file_id=f4, folder_path="/proj/secret",
    )

    # ---- ACL seed: alice には f1/f2/f3 のみ可視。bob は admin で全件。 ----
    alice_sid = "S-1-5-21-1111-2222-3333-1001"
    bob_sid = "S-1-5-21-1111-2222-3333-1002"
    _insert_user(engine, username="alice", sid=alice_sid, is_admin=False)
    _insert_user(engine, username="bob", sid=bob_sid, is_admin=True, role="admin")
    _insert_user(engine, username="carol", sid=None, is_admin=False)  # SID 未マップ

    with engine.begin() as conn:
        for fid in [f1, f2, f3]:
            conn.execute(
                text(
                    "INSERT INTO file_acls (file_id, sid, perm, source) "
                    "VALUES (:fid, :sid, 'allow', 'ntfs')"
                ),
                {"fid": fid, "sid": alice_sid},
            )
        # bob は全件 (f1..f4)
        for fid in [f1, f2, f3, f4]:
            conn.execute(
                text(
                    "INSERT INTO file_acls (file_id, sid, perm, source) "
                    "VALUES (:fid, :sid, 'allow', 'ntfs')"
                ),
                {"fid": fid, "sid": bob_sid},
            )

    return db


@pytest.fixture()
def alice_sid() -> str:
    """search_db で alice に割り当てた SID。"""
    return "S-1-5-21-1111-2222-3333-1001"


@pytest.fixture()
def bob_admin_sid() -> str:
    """search_db で bob (admin) に割り当てた SID。"""
    return "S-1-5-21-1111-2222-3333-1002"
