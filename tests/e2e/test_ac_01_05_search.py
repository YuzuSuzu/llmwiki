"""AC-01〜AC-05 検索系 E2E テスト (T18 Phase 9)。

対応 AC:
    - AC-01 全文検索 (FR-08、機能名 + 本文)
    - AC-02 スニペット (NFR-S-20 機能名マスクは正常応答内では機能名露出可、
      ただし不可視 SID 視点で機密機能名が露出しないことは AC-17 で別途検査)
    - AC-03 ファセット (現状 PoC では空配列を返す仕様、契約のみ検査)
    - AC-04 並び順 (relevance 既定: score 降順)
    - AC-05a 検索結果 ACL フィルタ (visible_file_ids のみ)

出典:
    - doc/output/01_requirements.md v1.0 §5 FR-08, §10 受入条件
    - src/feature_locator/api/handlers/search.py
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.e2e.conftest import (
    PASSWORD_PLAIN,
    SID_GENERAL,
    E2EContext,
    seed_feature_with_acl,
    seed_users,
)

pytestmark = pytest.mark.e2e


def _login_as(client: TestClient, username: str) -> None:
    """テスト用 helper。"""
    r = client.post(
        "/login",
        data={
            "username": username,
            "password": PASSWORD_PLAIN,
            "totp_code": "",
            "next": "/search",
        },
    )
    assert r.status_code == 302, r.text


def test_ac_01_full_text_search_returns_results(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-01: 認証 + 機能名検索で 200 + ヒット 1 件以上。"""
    seed_users(e2e_context)
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=11,
        canonical_name="顧客管理",
        file_id=11,
        file_path="/tmp/e2e/customer_mgmt.md",
        visible_sid=SID_GENERAL,
    )
    e2e_context.container.acl_services.l1.invalidate_all()
    _login_as(e2e_client, "general")
    resp = e2e_client.get("/search-feature?query=顧客管理")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_estimated"] >= 1
    assert any(h["canonical_name"] == "顧客管理" for h in body["hits"])


def test_ac_02_search_response_contains_snippet_field(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-02: SearchHit は ``snippet`` プロパティ契約を満たす (None でも OK)。"""
    seed_users(e2e_context)
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=21,
        canonical_name="在庫管理",
        file_id=21,
        file_path="/tmp/e2e/inventory.md",
        visible_sid=SID_GENERAL,
    )
    e2e_context.container.acl_services.l1.invalidate_all()
    _login_as(e2e_client, "general")
    resp = e2e_client.get("/search-feature?query=在庫管理")
    assert resp.status_code == 200
    body = resp.json()
    for hit in body["hits"]:
        # snippet キーが必ず存在する (None 許容)
        assert "snippet" in hit
        # score は float
        assert isinstance(hit["score"], int | float)


def test_ac_03_facets_field_is_present(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-03: response に facets キーが存在 (PoC では空配列、契約のみ検証)。"""
    seed_users(e2e_context)
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=31,
        canonical_name="売上管理",
        file_id=31,
        file_path="/tmp/e2e/sales.md",
        visible_sid=SID_GENERAL,
    )
    e2e_context.container.acl_services.l1.invalidate_all()
    _login_as(e2e_client, "general")
    resp = e2e_client.get("/search-feature?query=売上管理")
    assert resp.status_code == 200
    body = resp.json()
    assert "facets" in body
    assert isinstance(body["facets"], list)


def test_ac_04_search_order_is_score_descending(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-04: 検索結果は score 降順 (relevance 既定)。"""
    seed_users(e2e_context)
    # 2 件以上 seed
    for idx, name in enumerate(("購買管理", "購買発注処理"), start=1):
        seed_feature_with_acl(
            e2e_context.db_path,
            feature_id=40 + idx,
            canonical_name=name,
            file_id=40 + idx,
            file_path=f"/tmp/e2e/po_{idx}.md",
            visible_sid=SID_GENERAL,
        )
    e2e_context.container.acl_services.l1.invalidate_all()
    _login_as(e2e_client, "general")
    resp = e2e_client.get("/search-feature?query=購買")
    assert resp.status_code == 200
    body = resp.json()
    hits = body["hits"]
    if len(hits) >= 2:
        scores = [h["score"] for h in hits]
        assert scores == sorted(scores, reverse=True)


def test_ac_05a_search_filters_to_visible_file_ids(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-05a: restricted ユーザが見えない機能は検索結果に現れない。

    Setup:
        - feature(50, "機密プロジェクトA") → file(50) → ACL: SID_GENERAL のみ
        - restricted ユーザでログイン → 検索結果ゼロ件
    """
    seed_users(e2e_context)
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=50,
        canonical_name="機密プロジェクトα",
        file_id=50,
        file_path="/tmp/e2e/secret.md",
        visible_sid=SID_GENERAL,
    )
    e2e_context.container.acl_services.l1.invalidate_all()
    _login_as(e2e_client, "restricted")
    resp = e2e_client.get("/search-feature?query=機密プロジェクト")
    assert resp.status_code == 200
    body = resp.json()
    # restricted は visible_sid=SID_GENERAL を持たないため、件数 0 が期待値
    assert body["total_estimated"] == 0
    assert body["hits"] == []
    # 機能名「機密プロジェクト」が response 全体に露出しない (NFR-S-17)
    raw = resp.text
    assert "機密プロジェクト" not in raw

    # 一方 general ユーザでは見える (sanity)
    e2e_client.get("/logout")  # cookie 上書きされるので明示
    _login_as(e2e_client, "general")
    resp2 = e2e_client.get("/search-feature?query=機密プロジェクト")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["total_estimated"] >= 1


def test_ac_anonymous_search_returns_401(e2e_client: TestClient) -> None:
    """AC-14 補強: 匿名アクセスは /search-feature で 401。"""
    resp = e2e_client.get("/search-feature?query=anything")
    assert resp.status_code == 401
