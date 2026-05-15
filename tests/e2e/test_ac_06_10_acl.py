"""AC-06〜AC-10 ACL 系 E2E テスト (T18 Phase 9)。

対応 AC:
    - AC-06 NTFS ACL 同期 (FR-05)
    - AC-07 SID マッピング (machine SID + username → user_id)
    - AC-08 アクセス拒否 403 ページ (要件 AC-15 と整合)
    - AC-09 ACL キャッシュ TTL (L1: 300s / L2: 900s)
    - AC-10 グループ展開 (Built-in / Domain groups)
      実 NTFS 操作不可なため契約検証のみ (FakeAclProvider で SID 集合を再現)

出典:
    - doc/output/01_requirements.md v1.0 §5 FR-05/06/07
    - src/feature_locator/application/acl_service.py
    - src/feature_locator/infrastructure/cache/{l1_bitmap_cache,l2_acl_cache}.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from feature_locator.application.acl_service import FileForSync
from feature_locator.infrastructure.cache.l1_bitmap_cache import L1_TTL_SECONDS
from feature_locator.infrastructure.cache.l2_acl_cache import L2_TTL_SECONDS
from tests.e2e.conftest import (
    PASSWORD_PLAIN,
    SID_GENERAL,
    SID_RESTRICTED,
    E2EContext,
    seed_feature_with_acl,
    seed_users,
)

pytestmark = pytest.mark.e2e


def test_ac_06_ntfs_acl_sync_on_scan_updates_file_acls(
    e2e_context: E2EContext, tmp_path: Path
) -> None:
    """AC-06: AclSyncService.sync_on_scan で file_acls が更新される。

    FakeAclProvider に grant した SID 集合がそのまま DB に反映され、
    AclQueryService.get_visible_file_ids が一致集合を返す。
    """
    # ファイル seed (実物 file は不要、FakeAclProvider が SID 集合管理)
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=100,
        canonical_name="顧客管理",
        file_id=100,
        file_path=str(tmp_path / "customer.md"),
        visible_sid="placeholder",  # 後で provider 経由で上書き
    )

    fake_path = tmp_path / "customer.md"
    fake_path.write_text("# customer", encoding="utf-8")
    e2e_context.acl_provider.grant(fake_path, SID_GENERAL)

    targets = [FileForSync(file_id=100, path=fake_path)]
    report = e2e_context.container.acl_services.sync_service.sync_on_scan(
        targets
    )
    assert report.errors == []
    assert report.files_synced == 1

    visible = asyncio.run(
        e2e_context.container.acl_services.query_service.get_visible_file_ids(
            SID_GENERAL
        )
    )
    assert 100 in visible


def test_ac_07_sid_mapping_persisted_on_user_add(
    e2e_context: E2EContext,
) -> None:
    """AC-07: user-add で SID → user_id マッピングが DB に保持される。"""
    sid_to_user = seed_users(e2e_context)
    assert sid_to_user["admin"].startswith("S-1-5-21-")
    # AuthService.lookup_user_by_sid (or 同等) でマッピング解決を確認
    from sqlalchemy import text

    from feature_locator.db.connection import create_app_engine

    engine = create_app_engine(str(e2e_context.db_path))
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT username, sid FROM users WHERE sid IS NOT NULL")
        ).fetchall()
    sid_map = {r[0]: r[1] for r in rows}
    assert sid_map["admin"] == sid_to_user["admin"]
    assert sid_map["general"] == sid_to_user["general"]
    assert sid_map["restricted"] == sid_to_user["restricted"]


def test_ac_08_access_denied_returns_403(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-08: 非 admin が /ui/admin/users にアクセスすると 403 + テンプレート。"""
    seed_users(e2e_context)
    r = e2e_client.post(
        "/login",
        data={
            "username": "general",
            "password": PASSWORD_PLAIN,
            "totp_code": "",
            "next": "/ui/admin/users",
        },
    )
    assert r.status_code == 302
    r2 = e2e_client.get("/ui/admin/users")
    assert r2.status_code == 403
    # AccessDenied テンプレート (HTML or JSON のどちらか)
    assert "403" in r2.text or "管理者" in r2.text or "Forbidden" in r2.text


def test_ac_09_acl_cache_ttls_match_specification() -> None:
    """AC-09: L1/L2 キャッシュの既定 TTL が仕様 (5min / 15min) と一致する。

    Notes:
        実時間経過の挙動は単体テスト (test_l1_bitmap_cache 等) で検証済み。
        E2E ではモジュール公開定数の整合性のみを契約検査する。
    """
    assert L1_TTL_SECONDS == 300, "L1 TTL must be 300s (5min)"
    assert L2_TTL_SECONDS == 900, "L2 TTL must be 900s (15min)"


def test_ac_10_group_membership_grants_via_provider(
    e2e_context: E2EContext, tmp_path: Path
) -> None:
    """AC-10: FakeAclProvider で複数 SID (グループ展開を擬似) を grant し、

    どの SID でも検索可視性が成立することを確認。実 NTFS / AD 操作は
    PoC 範囲外のため Fake で代替する (既知制約)。
    """
    f1 = tmp_path / "report.md"
    f1.write_text("# report", encoding="utf-8")
    seed_feature_with_acl(
        e2e_context.db_path,
        feature_id=200,
        canonical_name="経営レポート",
        file_id=200,
        file_path=str(f1),
        visible_sid="placeholder",
    )

    # 「ユーザ A」「グループ G1」「Built-in Administrators」3 つの SID を grant
    group_sids = [SID_GENERAL, "S-1-5-32-544", "S-1-5-21-9999-G1"]
    for s in group_sids:
        e2e_context.acl_provider.grant(f1, s)

    e2e_context.container.acl_services.sync_service.sync_on_scan(
        [FileForSync(file_id=200, path=f1)]
    )
    for s in group_sids:
        visible = asyncio.run(
            e2e_context.container.acl_services.query_service.get_visible_file_ids(s)
        )
        assert 200 in visible, f"SID {s} should see file_id=200"

    # 非グループの SID では見えない
    visible_outside = asyncio.run(
        e2e_context.container.acl_services.query_service.get_visible_file_ids(
            SID_RESTRICTED
        )
    )
    assert 200 not in visible_outside


@pytest.mark.skip(
    reason="AC-18: 権限剥奪 5 分以内反映 - 実 NTFS 必要、FakeAclProvider + "
    "process_invalidation_queue 単体テスト (test_acl_e2e.py "
    "test_invalidation_queue_drain_cleans_l1) で検証済"
)
def test_ac_18_permission_revocation_within_5_minutes() -> None:
    """AC-18 (要件 §10): NTFS 権限剥奪後 5 分以内に検索結果から消える。

    実 NTFS でしか保証検証できないため E2E は skip。
    既存単体テスト test_acl_e2e.py::test_pull_verify_reflects_ntfs_change
    で FakeAclProvider 経由の同等動作を確認済 (NFR-R-05)。
    """
