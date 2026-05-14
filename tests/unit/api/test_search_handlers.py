"""検索 handler (T12 Phase 6) のユニットテスト。

ACL フィルタ確認のため、FakeAclProvider に SID と path を grant してから
ScannerService 相当の DB 挿入を行う。

軽量化のため、SearchService が依存する features テーブルへの直挿入で代替する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from feature_locator.api.deps import AppContainer
from feature_locator.db.connection import create_app_engine


@pytest.fixture
def seeded_features(api_db: Path) -> None:
    """features / files テーブルにテストデータを seed する。"""
    engine = create_app_engine(str(api_db))
    with engine.begin() as conn:
        # folder
        conn.execute(
            text(
                "INSERT INTO folders (folder_id, folder_path, label) "
                "VALUES (1, '/tmp/test', 'test-root')"
            )
        )
        # files
        for fid in (1, 2):
            conn.execute(
                text(
                    "INSERT INTO files (file_id, folder_id, source_path, file_name, "
                    "extension, size_bytes, modified_at, sha256, status, "
                    "conversion_status) "
                    f"VALUES ({fid}, 1, '/tmp/test/f{fid}.md', 'f{fid}.md', "
                    f"'.md', 100, '2026-01-01T00:00:00', 'h{fid}', 'active', 'success')"
                )
            )
        # features
        conn.execute(
            text(
                "INSERT INTO features (feature_id, canonical_name) "
                "VALUES (10, '帳票印刷'), (11, '帳票出力'), (12, '請求書')"
            )
        )
        # mentions
        conn.execute(
            text(
                "INSERT INTO feature_mentions (mention_id, feature_id, file_id, "
                "alias, folder_path) VALUES "
                "(1, 10, 1, '帳票印刷', '/tmp/test'), "
                "(2, 11, 1, '帳票出力', '/tmp/test'), "
                "(3, 12, 2, '請求書', '/tmp/test')"
            )
        )


def _login(client: TestClient, container: AppContainer, *, username: str, sid: str) -> str:
    """ユーザを作って login し、CSRF を返す (Cookie はクライアントに保持される)。"""
    container.user_admin_service.add_user(
        username, password="StrongPw!23", sid=sid, display_name=username
    )
    resp = client.post(
        "/auth/login", json={"username": username, "password": "StrongPw!23"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["csrf_token"]


def test_search_requires_auth(api_client: TestClient) -> None:
    """認証なしは 401。"""
    resp = api_client.get("/search-feature", params={"query": "帳票"})
    assert resp.status_code == 401


def test_search_returns_filtered_hits_when_acl_allows(
    api_client: TestClient, api_container: AppContainer, seeded_features: None
) -> None:
    """SID に file_id を grant して可視化 → 帳票関連 2 件が返る。"""
    sid = "S-1-5-21-FAKE-ALICE"
    _login(api_client, api_container, username="alice", sid=sid)

    # FakeAclProvider に grant + sync は重いので、直接 file_acls に書き込む
    from feature_locator.db.connection import create_app_engine

    engine = create_app_engine(api_container.db_path)
    with engine.begin() as conn:
        for fid in (1, 2):
            conn.execute(
                text(
                    "INSERT INTO file_acls (file_id, sid, perm, source) "
                    f"VALUES ({fid}, '{sid}', 'allow', 'test')"
                )
            )

    # acl cache をクリア (L1/L2 共に初期化)
    api_container.acl_services.l1.invalidate_all()

    resp = api_client.get("/search-feature", params={"query": "帳票"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 帳票印刷 / 帳票出力 が含まれること
    names = {h["canonical_name"] for h in body["hits"]}
    assert "帳票印刷" in names
    assert "帳票出力" in names
    # 請求書 は query 一致しないため含まれない
    assert "請求書" not in names


def test_search_validation_error(
    api_client: TestClient, api_container: AppContainer
) -> None:
    """query 未指定 → 422。"""
    _login(api_client, api_container, username="carol", sid="S-1-5-21-FAKE-CAROL")
    resp = api_client.get("/search-feature")
    assert resp.status_code == 422
