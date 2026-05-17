"""``feature-locator search-feature`` CLI unit テスト (T24-B)。

検証観点:
    - 正常系: query 単体で全件可視 (sid 無指定) の挙動
    - ページング (--limit / --offset / next_offset)
    - NFR-S-10 visibility filter (--sid 指定で alice の可視範囲のみ)
    - OBO (--user) 認可フロー
        - admin_sid 未指定 → exit 2
        - admin_sid に紐づくユーザが is_admin=False → exit 2
        - target user 未存在 → exit 2
        - target user が SID 未マップ → exit 2
        - 正常 OBO (bob admin → alice として検索) → 0
    - 入力バリデーション (query 空、limit/offset 範囲外、--user/--sid 排他)
    - 出力スキーマの安定性 (機械可読 JSON 1 行)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from feature_locator.cli import (
    _ObOResolution,
    _record_search_audit_event,
    _resolve_obo_requesting_sid,
    _SearchFeatureAuthError,
    _validate_search_args,
    app,
)


def _parse_stdout(result_stdout: str) -> dict:
    """stdout 最終行を JSON として parse する (ログが混ざる場合に備える)。"""
    line = result_stdout.strip().splitlines()[-1]
    return json.loads(line)


# =============================================================================
# 正常系
# =============================================================================


def test_search_returns_hits_without_sid(
    runner: CliRunner, search_db: Path
) -> None:
    """sid 無しなら全 features (発注機能 / 在庫管理機能 / 機密集計) がヒット候補。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["query"] == "機能"
    assert payload["sid_applied"] is False
    assert payload["obo"] is False
    assert payload["count"] >= 2  # 発注機能 / 在庫管理機能 が含まれる
    names = {hit["canonical_name"] for hit in payload["hits"]}
    assert "発注機能" in names
    assert "在庫管理機能" in names
    # latency_ms は int (0 以上)
    assert isinstance(payload["latency_ms"], int)
    assert payload["latency_ms"] >= 0


def test_search_with_sid_filters_invisible_features(
    runner: CliRunner, search_db: Path, alice_sid: str
) -> None:
    """alice の SID 指定で `機密集計` (alice 不可視) が除外される。"""
    result = runner.invoke(
        app,
        ["search-feature", "機", "--sid", alice_sid, "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["sid_applied"] is True
    names = {hit["canonical_name"] for hit in payload["hits"]}
    assert "機密集計" not in names


def test_search_pagination_next_offset(
    runner: CliRunner, search_db: Path
) -> None:
    """limit=1 のとき next_offset が次ページを指す。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--limit", "1", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["count"] == 1
    assert payload["limit"] == 1
    assert payload["offset"] == 0
    # 総件数 >= 2 のはずなので next_offset がある
    assert payload["next_offset"] == 1
    assert payload["total_estimated"] >= 2


def test_search_last_page_has_no_next_offset(
    runner: CliRunner, search_db: Path
) -> None:
    """offset で末尾を超えれば next_offset=None。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--offset", "100", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["count"] == 0
    assert payload["next_offset"] is None


def test_search_unmatched_query_returns_zero(
    runner: CliRunner, search_db: Path
) -> None:
    """マッチ 0 件でも exit code は 0 (検索成功)。"""
    result = runner.invoke(
        app,
        ["search-feature", "no_such_feature_xyz_zz", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["count"] == 0
    assert payload["total_estimated"] == 0
    assert payload["hits"] == []


# =============================================================================
# OBO (--user)
# =============================================================================


def test_obo_without_admin_sid_fails(
    runner: CliRunner, search_db: Path
) -> None:
    """--user 指定で --admin-sid (env も) 無し → exit 2。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--user", "alice", "--db", str(search_db)],
        env={"FL_ADMIN_SID": ""},
    )
    assert result.exit_code == 2
    assert "admin-sid" in result.stderr.lower() or "fl_admin_sid" in result.stderr.lower()


def test_obo_non_admin_caller_fails(
    runner: CliRunner, search_db: Path, alice_sid: str
) -> None:
    """admin_sid が一般ユーザ alice の SID → exit 2。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "alice",
            "--admin-sid", alice_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 2
    assert "obo authorization failed" in result.stderr.lower()


def test_obo_target_user_not_found_fails(
    runner: CliRunner, search_db: Path, bob_admin_sid: str
) -> None:
    """target user が存在しない → exit 2。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "no_such_user",
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 2
    assert "target user not found" in result.stderr.lower()


def test_obo_target_user_unmapped_sid_fails(
    runner: CliRunner, search_db: Path, bob_admin_sid: str
) -> None:
    """target user の SID が NULL → exit 2。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "carol",  # carol は sid=None で seed されている
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 2
    assert "no mapped sid" in result.stderr.lower()


def test_obo_success_admin_to_alice(
    runner: CliRunner, search_db: Path, bob_admin_sid: str
) -> None:
    """admin bob が alice の権限で検索 → 機密集計が除外される。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機",
            "--user", "alice",
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["obo"] is True
    assert payload["sid_applied"] is True
    names = {hit["canonical_name"] for hit in payload["hits"]}
    assert "機密集計" not in names


def test_obo_success_via_env(
    runner: CliRunner, search_db: Path, bob_admin_sid: str
) -> None:
    """admin_sid を FL_ADMIN_SID env で提供しても通る。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機",
            "--user", "alice",
            "--db", str(search_db),
        ],
        env={"FL_ADMIN_SID": bob_admin_sid},
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["obo"] is True


# =============================================================================
# 入力バリデーション
# =============================================================================


def test_empty_query_returns_2(runner: CliRunner, search_db: Path) -> None:
    """query 空文字 → exit 2。"""
    result = runner.invoke(
        app,
        ["search-feature", "   ", "--db", str(search_db)],
    )
    assert result.exit_code == 2
    assert "empty" in result.stderr.lower()


def test_too_long_query_returns_2(runner: CliRunner, search_db: Path) -> None:
    """query 512 文字超 → exit 2。"""
    huge = "a" * 513
    result = runner.invoke(
        app,
        ["search-feature", huge, "--db", str(search_db)],
    )
    assert result.exit_code == 2


def test_invalid_limit_returns_2(runner: CliRunner, search_db: Path) -> None:
    """limit=0 → exit 2、limit=101 → exit 2。"""
    r1 = runner.invoke(
        app,
        ["search-feature", "機能", "--limit", "0", "--db", str(search_db)],
    )
    assert r1.exit_code == 2

    r2 = runner.invoke(
        app,
        ["search-feature", "機能", "--limit", "101", "--db", str(search_db)],
    )
    assert r2.exit_code == 2


def test_invalid_offset_returns_2(runner: CliRunner, search_db: Path) -> None:
    """offset < 0 → exit 2。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--offset", "-1", "--db", str(search_db)],
    )
    assert result.exit_code == 2


def test_user_and_sid_mutually_exclusive(
    runner: CliRunner, search_db: Path, alice_sid: str, bob_admin_sid: str
) -> None:
    """--user と --sid 同時指定 → exit 2。"""
    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "alice",
            "--sid", alice_sid,
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 2
    assert "mutually exclusive" in result.stderr.lower()


# =============================================================================
# 出力スキーマ
# =============================================================================


def test_output_is_single_line_json(
    runner: CliRunner, search_db: Path
) -> None:
    """stdout の最終行が単一 JSON で必須キーを持つ (機械可読性)。"""
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    required_keys = {
        "query", "count", "total_estimated", "limit", "offset",
        "next_offset", "latency_ms", "obo", "sid_applied", "hits",
    }
    assert required_keys.issubset(payload.keys())
    if payload["hits"]:
        hit = payload["hits"][0]
        assert set(hit.keys()) >= {
            "feature_id", "canonical_name", "score",
            "file_count", "project_labels", "snippet",
        }


# =============================================================================
# Round 1 追加: 内部エラー伝搬 / Fail Closed / ヘルパ単体
# =============================================================================


def test_acl_resolution_error_returns_1(
    runner: CliRunner,
    search_db: Path,
    alice_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NFR-S-12 Fail Closed: ACL 解決失敗で exit 1。"""
    from dataclasses import replace as dc_replace

    from feature_locator.application import acl_service
    from feature_locator.infrastructure.cache.acl_cache_orchestrator import (
        AclResolutionError,
    )

    class _BrokenQueryService:
        """``get_visible_file_ids`` で常に Fail Closed する。"""

        async def get_visible_file_ids(self, sid: str) -> set[int]:
            raise AclResolutionError(f"injected failure for sid={sid}")

    real_factory = acl_service.acl_services_from_db_path

    def _fake_factory(db_path: object = None, **kw: object) -> object:
        services = real_factory(db_path, **kw)
        # query_service だけ差し替え (dataclass frozen のため再構築)
        return dc_replace(services, query_service=_BrokenQueryService())

    monkeypatch.setattr(
        acl_service, "acl_services_from_db_path", _fake_factory
    )

    result = runner.invoke(
        app,
        ["search-feature", "機能", "--sid", alice_sid, "--db", str(search_db)],
    )
    assert result.exit_code == 1
    assert "acl resolution failed" in result.stderr.lower()


def test_acl_sqlalchemy_error_returns_1(
    runner: CliRunner,
    search_db: Path,
    alice_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NFR-S-12 Fail Closed: ACL 解決時 SQLAlchemyError も exit 1。"""
    from dataclasses import replace as dc_replace

    from sqlalchemy.exc import OperationalError

    from feature_locator.application import acl_service

    class _SqlFailingQueryService:
        async def get_visible_file_ids(self, sid: str) -> set[int]:
            raise OperationalError("SELECT", {}, Exception("db locked"))

    real_factory = acl_service.acl_services_from_db_path

    def _fake_factory(db_path: object = None, **kw: object) -> object:
        services = real_factory(db_path, **kw)
        return dc_replace(services, query_service=_SqlFailingQueryService())

    monkeypatch.setattr(
        acl_service, "acl_services_from_db_path", _fake_factory
    )

    result = runner.invoke(
        app,
        ["search-feature", "機能", "--sid", alice_sid, "--db", str(search_db)],
    )
    assert result.exit_code == 1
    assert "acl resolution failed" in result.stderr.lower()


def test_search_internal_error_returns_1(
    runner: CliRunner, search_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SearchService 内部例外で exit 1。"""
    from feature_locator.application.search import search_service

    class _BrokenSearchService:
        def search(self, *a: object, **kw: object) -> object:
            raise RuntimeError("injected search failure")

        def total_matching(self, *a: object, **kw: object) -> int:
            return 0

    monkeypatch.setattr(
        search_service,
        "search_service_from_db_path",
        lambda db_path=None: _BrokenSearchService(),
    )

    result = runner.invoke(
        app,
        ["search-feature", "機能", "--db", str(search_db)],
    )
    assert result.exit_code == 1
    assert "search failed" in result.stderr.lower()


# ---- ヘルパ単体テスト (純粋ロジック、CLI runner 不要) ----------------


def test_validate_args_rejects_empty_query() -> None:
    """``_validate_search_args``: 空 query は ``_SearchFeatureAuthError``。"""
    with pytest.raises(_SearchFeatureAuthError, match="empty"):
        _validate_search_args(
            "", limit=20, offset=0, user=None, sid=None
        )
    with pytest.raises(_SearchFeatureAuthError, match="empty"):
        _validate_search_args(
            "   ", limit=20, offset=0, user=None, sid=None
        )


def test_validate_args_rejects_user_and_sid_combination() -> None:
    """``_validate_search_args``: --user と --sid 排他。"""
    with pytest.raises(_SearchFeatureAuthError, match="mutually exclusive"):
        _validate_search_args(
            "q", limit=20, offset=0, user="alice", sid="S-1-5-21"
        )


def test_validate_args_accepts_normal_case() -> None:
    """``_validate_search_args``: 正常系は何も raise しない。"""
    _validate_search_args(
        "valid query", limit=20, offset=0, user=None, sid=None
    )
    _validate_search_args(
        "valid", limit=100, offset=999, user=None, sid="S-1-5-21-x"
    )


def test_resolve_obo_requires_admin_sid(
    search_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_resolve_obo_requesting_sid``: env 未設定で例外。"""
    monkeypatch.delenv("FL_ADMIN_SID", raising=False)
    with pytest.raises(_SearchFeatureAuthError, match="admin-sid"):
        _resolve_obo_requesting_sid(
            target_username="alice", admin_sid=None, db_path=search_db
        )


def test_resolve_obo_returns_resolution(
    search_db: Path, alice_sid: str, bob_admin_sid: str
) -> None:
    """``_resolve_obo_requesting_sid``: 正常 OBO で ``_ObOResolution`` を返す。"""
    resolution = _resolve_obo_requesting_sid(
        target_username="alice",
        admin_sid=bob_admin_sid,
        db_path=search_db,
    )
    assert isinstance(resolution, _ObOResolution)
    assert resolution.target_sid == alice_sid
    assert resolution.admin_user_id > 0
    assert resolution.target_user_id > 0
    assert resolution.admin_user_id != resolution.target_user_id


# =============================================================================
# Round 2 追加: OBO audit_log 記録 (NFR-S-13)
# =============================================================================


def _count_audit_actions(db_path: Path, action: str) -> int:
    """audit_log から指定 action の件数を返す。"""
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action = ?",
                (action,),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _last_audit_metadata(db_path: Path, action: str) -> dict:
    """audit_log の最新 action 行の metadata (JSON) を返す。"""
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT metadata FROM audit_log WHERE action = ? "
            "ORDER BY audit_id DESC LIMIT 1",
            (action,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None, "no audit_log row for action"
    return json.loads(row[0])


def test_obo_call_records_audit_log(
    runner: CliRunner, search_db: Path, bob_admin_sid: str
) -> None:
    """OBO 経路で audit_log (action='search') に metadata.obo=True を記録する。"""
    before = _count_audit_actions(search_db, "search")
    result = runner.invoke(
        app,
        [
            "search-feature", "機",
            "--user", "alice",
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 0, result.stderr

    after = _count_audit_actions(search_db, "search")
    assert after == before + 1, "audit_log should gain exactly 1 row"

    metadata = _last_audit_metadata(search_db, "search")
    assert metadata["obo"] is True
    assert metadata["target_user"] == "alice"
    assert metadata["source"] == "cli.search-feature"
    # target_sid_mask は末尾 RID がマスク済 (***)
    assert "***" in metadata["target_sid_mask"]
    # hit_count は int >= 0
    assert isinstance(metadata["hit_count"], int)
    assert metadata["hit_count"] >= 0


def test_non_obo_search_does_not_record_audit(
    runner: CliRunner, search_db: Path
) -> None:
    """非 OBO 経路では audit_log を肥大化させない (Web API も path 単位で sampling)。"""
    before = _count_audit_actions(search_db, "search")
    result = runner.invoke(
        app,
        ["search-feature", "機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    after = _count_audit_actions(search_db, "search")
    assert after == before, "non-OBO CLI search must NOT write audit_log"


def test_record_search_audit_event_swallows_db_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``_record_search_audit_event``: 不正な DB パスでも例外伝搬しない (best-effort)。"""
    import logging

    nonexistent_db = tmp_path / "no_such_dir" / "missing.db"
    with caplog.at_level(logging.WARNING, logger="feature_locator.cli"):
        # 例外を握り潰すこと
        _record_search_audit_event(
            db_path=nonexistent_db,
            actor_user_id=1,
            query="test",
            target_user="alice",
            target_sid="S-1-5-21-x",
            allowed=True,
            hit_count=0,
        )
    # warning ログが出ていること
    messages = [r.getMessage() for r in caplog.records]
    assert any("audit recording skipped" in m for m in messages)


def test_obo_search_failure_records_denied_audit(
    runner: CliRunner,
    search_db: Path,
    bob_admin_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OBO 経路で検索内部エラーでも allowed=False で audit に残す。"""
    from feature_locator.application.search import search_service

    class _BrokenSearchService:
        def search(self, *a: object, **kw: object) -> object:
            raise RuntimeError("injected failure")

        def total_matching(self, *a: object, **kw: object) -> int:
            return 0

    monkeypatch.setattr(
        search_service,
        "search_service_from_db_path",
        lambda db_path=None: _BrokenSearchService(),
    )

    before = _count_audit_actions(search_db, "search")
    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "alice",
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
    )
    assert result.exit_code == 1

    after = _count_audit_actions(search_db, "search")
    assert after == before + 1, "OBO failure must still write audit_log"

    # 直近行で allowed=0 を確認
    import sqlite3

    conn = sqlite3.connect(str(search_db))
    try:
        row = conn.execute(
            "SELECT allowed FROM audit_log WHERE action = 'search' "
            "ORDER BY audit_id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert int(row[0]) == 0  # allowed=False
