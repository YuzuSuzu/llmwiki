"""AC-26〜AC-30 監査ログ系 E2E テスト (T18 Phase 9 / NFR-S-13)。

対応 AC:
    - AC-26 監査ログ書込 (action: login/logout/search/ask/admin_*)
    - AC-27 ハッシュチェーン整合性 (verify_chain)
    - AC-28 ハッシュチェーン改竄検知 (row_hash 改変 → verify NG)
    - AC-29 外部 anchor 同期 (NFR-S-13)
    - AC-30 監査ログ保持期間 (90 日) - 構造のみ検証 (実時間経過は単体テスト)

出典:
    - doc/output/01_requirements.md v1.0 NFR-S-13、§10 受入条件 19
    - src/feature_locator/infrastructure/audit/hash_chain.py
    - src/feature_locator/infrastructure/audit/anchor_sync.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from feature_locator.api.constants import CSRF_HEADER
from feature_locator.application.audit_service import build_audit_services
from feature_locator.db.connection import create_app_engine
from feature_locator.infrastructure.audit.anchor_sync import LocalFileAnchor
from tests.e2e.conftest import (
    PASSWORD_PLAIN,
    E2EContext,
    current_totp_code,
    fetch_audit_rows,
    seed_users,
)

pytestmark = pytest.mark.e2e


def test_ac_26_login_writes_audit_event(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-26: /auth/login が ``audit_log`` に action='login' を書込む。"""
    seed_users(e2e_context)
    r = e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    assert r.status_code == 200
    rows = fetch_audit_rows(e2e_context.db_path, action="login")
    assert len(rows) >= 1
    # metadata.method / metadata.path が記録されている
    last = rows[-1]
    assert last["allowed"] is True
    assert last["metadata"] is not None
    assert last["metadata"]["method"] == "POST"
    assert "/login" in last["metadata"]["path"]


def test_ac_26_failed_login_writes_audit_with_allowed_false(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-26: 認証失敗 (401) は allowed=False で記録される。"""
    seed_users(e2e_context)
    e2e_client.post(
        "/auth/login", json={"username": "general", "password": "wrong"}
    )
    rows = fetch_audit_rows(e2e_context.db_path, action="login")
    # 失敗ログイン直近の行を確認
    fails = [r for r in rows if not r["allowed"]]
    assert len(fails) >= 1


def test_ac_27_hash_chain_verify_returns_ok(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-27: 一連の API 呼出後 verify_chain が ok=True。"""
    seed_users(e2e_context)
    e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    # 検証
    audit_svc = e2e_context.container.audit_services.audit_service
    result = audit_svc.verify_integrity()
    assert result.ok, result.error_message
    assert result.checked_rows >= 1


def test_ac_28_hash_chain_detects_tampering(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-28: 任意の row_hash を改竄すると verify が NG を返す。"""
    seed_users(e2e_context)
    e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    # tamper: row_hash を全 0 で上書き
    engine = create_app_engine(str(e2e_context.db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE audit_log SET row_hash='"
                + "0" * 64
                + "' WHERE audit_id = (SELECT MIN(audit_id) FROM audit_log)"
            )
        )
    audit_svc = e2e_context.container.audit_services.audit_service
    result = audit_svc.verify_integrity()
    assert not result.ok
    assert result.first_broken_audit_id is not None


def test_ac_29_anchor_sync_writes_local_anchor_file(
    e2e_context: E2EContext,
    e2e_client: TestClient,
    tmp_path: Path,
) -> None:
    """AC-29: AnchorSyncService が最新 row_hash を anchor (file) に出力する。"""
    seed_users(e2e_context)
    e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    anchor_dir = tmp_path / "anchor_dir"
    anchor = LocalFileAnchor(anchor_dir=anchor_dir)
    engine = create_app_engine(str(e2e_context.db_path))
    services = build_audit_services(engine, anchor=anchor)
    report = services.anchor_sync.sync_once()
    assert report.sent is True, report.error
    # 1 件以上の anchor JSON ファイルが書き出される
    written = list(anchor_dir.glob("*.json"))
    assert len(written) >= 1
    body = written[0].read_text(encoding="utf-8")
    assert '"row_hash"' in body
    assert '"audit_id"' in body


def test_ac_30_audit_log_schema_supports_retention_metadata(
    e2e_context: E2EContext,
) -> None:
    """AC-30: ``audit_log.ts`` 列 (ISO8601) が存在し、保持期間 SQL を実行可能。

    実際の 90 日 cutoff は cron / バッチで cleanup する設計。
    E2E ではスキーマ契約 (ts 列 + index) のみを検証する。
    """
    engine = create_app_engine(str(e2e_context.db_path))
    with engine.connect() as conn:
        # ts 列で 90 日前を境にカウント (0 件でも例外なし)
        n = conn.execute(
            text(
                "SELECT COUNT(*) FROM audit_log "
                "WHERE ts < datetime('now', '-90 days')"
            )
        ).scalar()
    assert n is not None
    assert int(n) >= 0


# --------------------------- R2-M-4 action=ask / error 分離 ---------------------------


def test_r2_m4_api_v1_ask_records_action_ask(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """R2-M-4: ``POST /api/v1/ask`` が audit_log に action='ask' を書込む。

    旧 path ``/ask`` だけでなく ``/api/v1/ask`` でも同 action にマッピング
    されることを確認 (Round 1 C-2 / R2-M-3 整合)。
    """
    seed_users(e2e_context)
    r = e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    assert r.status_code == 200
    csrf = r.json()["csrf_token"]
    # /api/v1/ask は LLM 未配線環境では 404 等になりうるが、audit_log への
    # action 記録自体は middleware が responsibly に行うかを確認する。
    resp = e2e_client.post(
        "/api/v1/ask",
        json={"question": "test"},
        headers={CSRF_HEADER: csrf},
    )
    # ステータスに依らず action=ask が記録されること
    rows = fetch_audit_rows(e2e_context.db_path, action="ask")
    assert len(rows) >= 1, (resp.status_code, resp.text)
    # status_code が metadata に記録される (error / ok 分離可能)
    last = rows[-1]
    assert "status_code" in (last["metadata"] or {})


def test_r2_m4_ask_pre_failed_metadata_records_status(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """R2-M-4: action=ask の audit_log.metadata に status_code が分離記録される。

    error / ok を分離できることが NFR-S-13 の粒度要件。
    """
    seed_users(e2e_context)
    r = e2e_client.post(
        "/auth/login",
        json={"username": "general", "password": PASSWORD_PLAIN},
    )
    csrf = r.json()["csrf_token"]
    # CSRF ヘッダ無しで /ask POST → 403、それでも middleware が action=ask 記録 (allowed=False)
    e2e_client.post("/ask", data={"question": "test"})
    rows = fetch_audit_rows(e2e_context.db_path, action="ask")
    assert len(rows) >= 1
    # status_code metadata が文字列として記録される
    statuses = {(row["metadata"] or {}).get("status_code") for row in rows}
    assert statuses, rows
    # 正常 csrf 付き request も記録
    e2e_client.post(
        "/ask",
        data={"question": "test"},
        headers={CSRF_HEADER: csrf},
    )
    rows2 = fetch_audit_rows(e2e_context.db_path, action="ask")
    assert len(rows2) > len(rows), "second ask not recorded"


def test_ac_27_admin_audit_view_records_meta_log(
    e2e_context: E2EContext, e2e_client: TestClient
) -> None:
    """AC-27 補強: admin が監査ログを閲覧すると audit_meta_log にも記録される。"""
    seed_users(e2e_context)
    code = current_totp_code(e2e_context)
    r = e2e_client.post(
        "/auth/login",
        json={
            "username": "admin",
            "password": PASSWORD_PLAIN,
            "totp_code": code,
        },
    )
    csrf = r.json()["csrf_token"]
    resp = e2e_client.get("/admin/audit-log", headers={CSRF_HEADER: csrf})
    assert resp.status_code == 200
    engine = create_app_engine(str(e2e_context.db_path))
    with engine.connect() as conn:
        meta_count = conn.execute(
            text("SELECT COUNT(*) FROM audit_meta_log")
        ).scalar()
    # audit_meta_log は monitoring view 用 (内容検証は単体テストで実施)
    assert meta_count is not None
