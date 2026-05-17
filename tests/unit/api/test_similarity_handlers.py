"""類似機能 / 影響範囲 handler の unit tests (T24-K)。

このファイルは ``T24-H 総点検 P1 #3`` の race condition fix のための回帰
テストを担保する。

検証ポイント:
    1. ``/impact-analysis`` ハンドラが ``impact_service._acl`` を mutate
       しない (singleton mutation 禁止)
    2. ``AppContainer._build_container`` で DI 済みの ``AclQueryService``
       がそのまま使われる (handler 経由で差し替わらない)
    3. 並列 (asyncio.gather) で 5 リクエスト同時 invoke しても
       ``impact_service._acl`` が race condition で書き換わらない
       (NFR-S-10 fail-closed 維持)
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from feature_locator.api.deps import AppContainer
from feature_locator.db.connection import create_app_engine


class _RecordingAclQueryService:
    """`AclQueryService` 互換 fake (テスト専用)。

    ``get_visible_file_ids`` 呼出のたびに ``sid`` を ``calls`` に記録する。
    handler が ``impact_service._acl`` を別オブジェクトに差し替えてしまうと
    ここに記録が残らない (=> 検出できる)。
    """

    def __init__(self, visible_file_ids: set[int]) -> None:
        self._visible = set(visible_file_ids)
        self.calls: list[str] = []

    async def get_visible_file_ids(self, sid: str) -> set[int]:
        # 軽い await 点を入れて並行性を再現
        await asyncio.sleep(0)
        self.calls.append(sid)
        return set(self._visible)


@pytest.fixture
def seeded_impact_db(api_db: Path) -> dict[str, int]:
    """impact-analysis 用の最小 features / files / mentions を seed する。

    feature 200 (canonical_name='決済機能') を 2 ファイル (file_id 100/101)
    で言及させ、両方を可視化対象とする。
    """
    engine = create_app_engine(str(api_db))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO folders (folder_id, folder_path, label) "
                "VALUES (10, '/tmp/impact', 'impact-root')"
            )
        )
        for fid in (100, 101):
            conn.execute(
                text(
                    "INSERT INTO files (file_id, folder_id, source_path, file_name, "
                    "extension, size_bytes, modified_at, sha256, status, "
                    "conversion_status, classifier_category) "
                    f"VALUES ({fid}, 10, '/tmp/impact/f{fid}.md', 'f{fid}.md', "
                    f"'.md', 100, '2026-01-01T00:00:00', 'h{fid}', 'active', "
                    "'success', 'requirements')"
                )
            )
        conn.execute(
            text(
                "INSERT INTO features (feature_id, canonical_name) "
                "VALUES (200, '決済機能')"
            )
        )
        for mid, fid in ((30, 100), (31, 101)):
            conn.execute(
                text(
                    "INSERT INTO feature_mentions (mention_id, feature_id, file_id, "
                    f"alias, folder_path) VALUES ({mid}, 200, {fid}, '決済機能', "
                    "'/tmp/impact')"
                )
            )
    return {"feature_id": 200, "f1": 100, "f2": 101}


def _login(
    client: TestClient, container: AppContainer, *, username: str, sid: str
) -> str:
    """ユーザを作って login する (CSRF を返す)。"""
    container.user_admin_service.add_user(
        username, password="StrongPw!23", sid=sid, display_name=username
    )
    resp = client.post(
        "/auth/login", json={"username": username, "password": "StrongPw!23"}
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


@pytest.fixture
def acl_recording_client(
    api_container: AppContainer, seeded_impact_db: dict[str, int]
) -> Iterator[tuple[TestClient, AppContainer, _RecordingAclQueryService]]:
    """``impact_service._acl`` を ``_RecordingAclQueryService`` に置換した client。

    DI 時に置換することで「handler は singleton 内部状態を触らない」
    invariant を回帰テストで保証できるようにする。
    """
    from fastapi.testclient import TestClient

    from feature_locator.api.app import create_app

    seeded = seeded_impact_db
    recorder = _RecordingAclQueryService({seeded["f1"], seeded["f2"]})

    # ここでの ``_acl`` 書換は「DI 段階の override」を模擬したもの。
    # 本番経路では ``api/app.py::_build_container`` が
    # ``impact_service_from_db_path(..., acl_query_service=...)`` の引数
    # 経由で同等の注入を行う。
    # 一方、handler 経路 (``api/handlers/similarity.py``) では絶対に
    # この属性を書き換えてはならない (T24-K race fix)。本テストは
    # その invariant を回帰検証する。
    api_container.impact_service._acl = recorder

    app = create_app(container=api_container)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0
    with TestClient(app) as client:
        yield client, api_container, recorder


def test_impact_analysis_does_not_mutate_acl(
    acl_recording_client: tuple[
        TestClient, AppContainer, _RecordingAclQueryService
    ],
    seeded_impact_db: dict[str, int],
) -> None:
    """handler が ``impact_service._acl`` を書き換えないことを保証する。

    Regression for T24-H P1 #3 / T24-K:
        以前は ``similarity.py:95`` で ``impact_service._acl =
        acl_services.query_service`` と書いており、並列リクエスト間で
        singleton mutation race が起きていた。本テストは「DI 後に handler
        を呼んでも acl オブジェクトが入れ替わらない」ことを検証する。
    """
    client, container, recorder = acl_recording_client
    sid = "S-1-5-21-FAKE-IMPACT"
    _login(client, container, username="impact_user", sid=sid)

    resp = client.get(
        "/impact-analysis", params={"feature_id": seeded_impact_db["feature_id"]}
    )
    assert resp.status_code == 200, resp.text

    # 1. acl オブジェクトが handler によって差し替えられていないこと
    assert container.impact_service._acl is recorder
    # 2. 我々の recorder が確かに呼ばれたこと (= DI が機能している)
    assert recorder.calls == [sid]
    # 3. ACL filter が effective (acl_filtered=True)
    assert resp.json()["acl_filtered"] is True


def test_impact_analysis_concurrent_requests_no_race(
    acl_recording_client: tuple[
        TestClient, AppContainer, _RecordingAclQueryService
    ],
    seeded_impact_db: dict[str, int],
) -> None:
    """並列リクエストで ``impact_service._acl`` が race condition を起こさない。

    asyncio.gather で 5 リクエストを同時投入し、すべて 200 を返し、かつ
    ``_acl`` が初期 DI 値 (``recorder``) のまま (= mutation なし) を確認する。

    本テストが失敗する場合:
        - handler が再び ``_acl = ...`` を書いている
        - DI 順序が間違って ``acl_query_service`` が ``None`` のまま
          ``analyze`` に渡されている (NFR-S-10 fail-open リスク)
    """
    client, container, recorder = acl_recording_client
    # 5 つの異なる SID で login → 5 セッションを生成
    sessions: list[tuple[TestClient, str]] = []
    for idx in range(5):
        sid = f"S-1-5-21-CONCURRENT-{idx:02d}"
        sub_client = TestClient(client.app)
        _login(sub_client, container, username=f"u{idx}", sid=sid)
        sessions.append((sub_client, sid))

    async def _call(sub_client: TestClient, sid: str) -> tuple[int, str]:
        # FastAPI TestClient は同期だが、asyncio.to_thread で並行化する
        resp = await asyncio.to_thread(
            sub_client.get,
            "/impact-analysis",
            params={"feature_id": seeded_impact_db["feature_id"]},
        )
        return resp.status_code, sid

    async def _runner() -> list[tuple[int, str]]:
        return await asyncio.gather(*(_call(c, s) for c, s in sessions))

    results = asyncio.run(_runner())

    # 全リクエスト 200
    for status, sid in results:
        assert status == 200, f"sid={sid} failed: status={status}"

    # mutation していない
    assert container.impact_service._acl is recorder

    # すべての SID が ACL 解決を経由している (順序は保証しない)
    called = set(recorder.calls)
    expected = {sid for _, sid in sessions}
    assert called == expected, f"missing SIDs: {expected - called}"
