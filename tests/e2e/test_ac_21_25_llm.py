"""AC-21〜AC-25 LLM 連携 E2E テスト (T18 Phase 9 / AC-05a/05b)。

対応 AC:
    - AC-21 LLM external モード → POST /ask → 503 + Codex CLI 案内
    - AC-22 LLM embedded モード ok
    - AC-23 LLM Pre-condition 違反 (visible 外 feature が context に含まれた場合)
    - AC-24 LLM Post-condition 違反 (回答中に visible 外 path/feature が出現)
    - AC-25 LLM タイムアウト + リトライ (1 回まで) — 構造観測

出典:
    - doc/output/01_requirements.md v1.0 §5 FR-11, AC-05a/05b
    - src/feature_locator/application/llm/ask_service.py
    - src/feature_locator/api/handlers/ask.py
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from feature_locator.api.app import create_app
from feature_locator.api.deps import AppContainer
from feature_locator.api.rate_limit import RateLimiter
from feature_locator.application.acl_service import build_acl_services
from feature_locator.application.admin.auth_services import build_auth_services
from feature_locator.application.admin.user_admin_service import UserAdminService
from feature_locator.application.audit_service import build_audit_services
from feature_locator.application.impact_service import impact_service_from_db_path
from feature_locator.application.llm.ask_service import (
    AskServiceConfig,
    build_ask_services,
)
from feature_locator.application.search.search_service import (
    search_service_from_db_path,
)
from feature_locator.db.connection import create_app_engine
from feature_locator.domain.models.llm import LlmMode, LlmRequest, LlmResponse
from feature_locator.domain.services.auth_service import Argon2PasswordHasher
from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider
from tests.e2e.conftest import (
    PASSWORD_PLAIN,
    SID_GENERAL,
    _apply_migrations,
    seed_feature_with_acl,
)

pytestmark = pytest.mark.e2e


@dataclass
class _FakeLlmAdapter:
    """E2E 用の決定論的 LLM adapter。

    R1-M-3: ``call_count`` を追加し「タイムアウト時にリトライしない」
    (AskService.LLM_MAX_RETRIES 仕様) を呼出回数で検証可能にする。
    """

    answer: str = "在庫管理に関する説明です。"
    mode_value: LlmMode = LlmMode.EMBEDDED
    raise_timeout: bool = False
    call_count: int = 0

    @property
    def mode(self) -> LlmMode:
        return self.mode_value

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        self.call_count += 1
        if self.raise_timeout:
            raise TimeoutError("simulated timeout")
        return LlmResponse(
            answer=self.answer, model="fake-model", latency_ms=3, token_count=4
        )


def _build_ask_container(
    db_path: Path,
    *,
    llm_answer: str,
    llm_mode: LlmMode = LlmMode.EMBEDDED,
    raise_timeout: bool = False,
) -> tuple[AppContainer, _FakeLlmAdapter]:
    """ask_services を含む AppContainer と注入済 ``_FakeLlmAdapter`` を返す。

    R1-M-3: テスト側から ``call_count`` を観測するため adapter も返す。
    """
    engine = create_app_engine(str(db_path))
    hasher = Argon2PasswordHasher(
        time_cost=1, memory_cost_kib=8 * 1024, parallelism=1
    )
    auth_services = build_auth_services(engine, password_hasher=hasher)
    acl_services = build_acl_services(engine, provider=FakeAclProvider())
    audit_services = build_audit_services(engine)
    ua = UserAdminService(
        engine=engine,
        password_hasher=hasher,
        totp_service=auth_services.totp_service,
        sid_resolver=None,
    )
    impact = impact_service_from_db_path(
        str(db_path), acl_query_service=acl_services.query_service
    )
    search = search_service_from_db_path(str(db_path))
    rate_limiter = RateLimiter(burst=10_000, refill_per_sec=10_000.0)
    fake_llm = _FakeLlmAdapter(
        answer=llm_answer,
        mode_value=llm_mode,
        raise_timeout=raise_timeout,
    )
    ask_services = build_ask_services(
        llm_adapter=fake_llm,
        search_service=search,
        acl_query_service=acl_services.query_service,
        audit_service=audit_services.audit_service,
        config=AskServiceConfig(timeout_sec=2, max_search_context=10),
    )
    container = AppContainer(
        auth_services=auth_services,
        acl_services=acl_services,
        audit_services=audit_services,
        user_admin_service=ua,
        impact_service=impact,
        search_service=search,
        rate_limiter=rate_limiter,
        db_path=str(db_path),
        ask_services=ask_services,
    )
    return container, fake_llm


#: ``ask_client_factory`` が返すビルダー関数の型エイリアス。
#: R1-M-3: 3 要素タプル (client, container, fake_llm) を返すよう拡張。
AskClientBuilder = Callable[
    ..., tuple[TestClient, AppContainer, _FakeLlmAdapter]
]
#: ``ask_client_factory`` が yield するタプルの型。
AskFactory = tuple[Path, Path, AskClientBuilder]


@pytest.fixture
def ask_client_factory(
    tmp_path: Path, project_root: Path
) -> Iterator[AskFactory]:
    """E2E 用 (db_path, project_root, builder) を yield する factory。

    Notes:
        builder(llm_answer, llm_mode) で TestClient + Container を生成。
        各 test で異なる LLM 応答を注入できるようにするための仕掛け。
    """
    db_path = tmp_path / "ask_e2e.db"
    _apply_migrations(db_path, project_root)

    def _build(
        llm_answer: str,
        llm_mode: LlmMode = LlmMode.EMBEDDED,
        *,
        raise_timeout: bool = False,
    ) -> tuple[TestClient, AppContainer, _FakeLlmAdapter]:
        container, fake_llm = _build_ask_container(
            db_path,
            llm_answer=llm_answer,
            llm_mode=llm_mode,
            raise_timeout=raise_timeout,
        )
        app = create_app(container=container)
        for mw in getattr(app, "user_middleware", []):
            if mw.cls.__name__ == "DummyDelayMiddleware":
                mw.kwargs["min_delay_ms"] = 0
        client = TestClient(app)
        return client, container, fake_llm

    yield db_path, project_root, _build


def _seed_user_and_login(
    client: TestClient, container: AppContainer, db_path: Path
) -> dict[str, str]:
    """alice (一般) を生成 + 在庫管理を seed + login。"""
    container.user_admin_service.add_user(
        "alice", password=PASSWORD_PLAIN, sid=SID_GENERAL
    )
    seed_feature_with_acl(
        db_path,
        feature_id=10,
        canonical_name="在庫管理",
        file_id=10,
        file_path="/tmp/e2e/spec.md",
        visible_sid=SID_GENERAL,
    )
    container.acl_services.l1.invalidate_all()
    r = client.post(
        "/auth/login",
        json={"username": "alice", "password": PASSWORD_PLAIN},
    )
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def test_ac_21_llm_external_mode_returns_503(
    ask_client_factory: AskFactory,
) -> None:
    """AC-21: external モードでは POST /api/v1/ask が 503 not_available。"""
    db_path, _, build = ask_client_factory
    client, container, _ = build("unused", LlmMode.EXTERNAL)
    with client:
        headers = _seed_user_and_login(client, container, db_path)
        resp = client.post(
            "/api/v1/ask", json={"question": "在庫管理"}, headers=headers
        )
        assert resp.status_code == 503, resp.text
        body = resp.json()
        assert body["code"] == "service_unavailable"


def test_ac_22_llm_embedded_mode_returns_200(
    ask_client_factory: AskFactory,
) -> None:
    """AC-22: embedded モードでは POST /api/v1/ask が 200 ok + answer 返却。"""
    db_path, _, build = ask_client_factory
    client, container, _ = build(
        "在庫管理機能について説明します。", LlmMode.EMBEDDED
    )
    with client:
        headers = _seed_user_and_login(client, container, db_path)
        resp = client.post(
            "/api/v1/ask", json={"question": "在庫管理"}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "ok"
        assert "在庫管理" in body["answer"]


def test_ac_24_llm_post_violation_returns_422(
    ask_client_factory: AskFactory,
) -> None:
    """AC-24: 回答に未開示機能名 (売上管理) が混入 → 422 + 詳細隠蔽。

    R1-N-5: 漏洩チェックは無条件アサーションで強化する。
    """
    db_path, _, build = ask_client_factory
    client, container, _ = build(
        "売上管理機能と請求書発行機能を組み合わせてください。",
        LlmMode.EMBEDDED,
    )
    with client:
        headers = _seed_user_and_login(client, container, db_path)
        resp = client.post(
            "/api/v1/ask", json={"question": "在庫管理"}, headers=headers
        )
        assert resp.status_code == 422, resp.text
        body = resp.json()
        # AC-05b.3 / R1-N-5: 違反詳細・未開示機能名は response 全体に出さない
        body_str = str(body).lower()
        assert "violated" not in body_str
        assert "売上管理" not in str(body)
        assert "請求書発行機能" not in str(body)


def test_ac_23_llm_pre_condition_violation_returns_422(
    ask_client_factory: AskFactory,
) -> None:
    """AC-23 (R1-C-3 / R1-C-1): visible 外 feature が context に紛れた場合の
    Pre-condition 違反を /api/v1/ask が 422 で拒否することを確認する。

    シナリオ:
        1. alice に「在庫管理 (feature_id=10, file_id=10)」を seed (visible)。
        2. 別 feature「機密機能 (feature_id=99, file_id=10)」を **同じ file**
           に紐づけ、SearchService の hit に乗るよう setup する。file_id は
           ACL 越えしないが feature_id=99 は ``feature_mentions`` の独立
           クエリでは「alice の可視 feature 集合」に含まれない →
           ``LlmGuardrail.verify_pre`` が違反検出。
    """
    db_path, _, build = ask_client_factory
    client, container, fake_llm = build(
        "在庫管理機能の概要です。", LlmMode.EMBEDDED
    )
    with client:
        headers = _seed_user_and_login(client, container, db_path)

        # Pre 違反シナリオを構築する:
        #   - alice の ``file_acls`` には file_id=10 (在庫管理) が allow。
        #   - 別 feature「機密機能 (feature_id=99)」を **同じ file_id=10** に
        #     紐づける (SearchService が hit を返すように)。
        #   - ``feature_acls`` には alice 側 ``feature_id=10`` のみを allow。
        #     ``get_visible_feature_ids`` は ``feature_acls`` を優先するため
        #     可視 feature 集合 = {10} となり、99 は除外される。
        #   - SearchService は ``feature_id=99 / file_id=10`` を hit に含めるが、
        #     ``LlmGuardrail.verify_pre`` が「99 が visible_feature_ids に
        #     ない」と判定し 422 を返す (LLM は呼ばれない)。
        engine = create_app_engine(str(db_path))
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO features (feature_id, "
                    "canonical_name) VALUES (99, '機密機能')"
                )
            )
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO feature_mentions (mention_id, "
                    "feature_id, file_id, alias, folder_path) VALUES "
                    "(99, 99, 10, '機密機能', '/tmp/e2e')"
                )
            )
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO feature_acls (feature_id, sid, "
                    "perm, derived_from) VALUES (10, :sid, 'allow', 'test')"
                ),
                {"sid": SID_GENERAL},
            )
        # キャッシュを invalidate
        container.acl_services.l1.invalidate_all()

        # SearchService の hit に feature_id=99 を含めるため、検索語を
        # 「機密」にする。Pre 検証時に「alice の可視 feature 集合 ({10})
        # に含まれない」と判定される。
        resp = client.post(
            "/api/v1/ask",
            json={"question": "機密機能"},
            headers=headers,
        )

        # Pre 違反 → 422 validation_failed (汎用文言)
        assert resp.status_code == 422, resp.text
        body = resp.json()
        # 詳細・違反 feature 名は response に出さない
        assert "機密機能" not in str(body)
        assert "violated" not in str(body).lower()
        # Pre 違反時は LLM を呼ばないこと (AC-05b)
        assert fake_llm.call_count == 0


def test_ac_23_llm_unauthenticated_returns_401(
    ask_client_factory: AskFactory,
) -> None:
    """AC-23 補足: 匿名アクセスは 401 (認証必須、Pre 条件の前段)。"""
    _, _, build = ask_client_factory
    client, _, _ = build("unused", LlmMode.EMBEDDED)
    with client:
        resp = client.post("/api/v1/ask", json={"question": "anything"})
        assert resp.status_code == 401


def test_ac_25_llm_timeout_does_not_retry(
    ask_client_factory: AskFactory,
) -> None:
    """AC-25 (R1-M-3): タイムアウト時に generate が 2 回目を呼ばないこと。

    AskService は AC-05b に従いリトライを禁止する。``call_count == 1``
    で確定 (リトライしていない) を断言する。
    """
    db_path, _, build = ask_client_factory
    client, container, fake_llm = build(
        "ok", LlmMode.EMBEDDED, raise_timeout=True
    )
    with client:
        headers = _seed_user_and_login(client, container, db_path)
        resp = client.post(
            "/api/v1/ask", json={"question": "在庫管理"}, headers=headers
        )
        # タイムアウトは AC-05b 全体破棄 → 500 internal_error (汎用)
        assert resp.status_code == 500, resp.text
    assert fake_llm.call_count == 1, (
        f"timeout must not trigger retry (call_count={fake_llm.call_count})"
    )


def test_ac_25_llm_ask_records_audit_event(
    ask_client_factory: AskFactory,
) -> None:
    """AC-25 補強: /api/v1/ask 呼出は ``audit_log`` に ``action='ask'`` を残す。

    タイムアウト/リトライ自体は上の ``test_ac_25_llm_timeout_does_not_retry``
    で検証。本テストは監査記録の連続性 (NFR-S-13) を確認する。
    """
    db_path, _, build = ask_client_factory
    client, container, _ = build("ok", LlmMode.EMBEDDED)
    with client:
        headers = _seed_user_and_login(client, container, db_path)
        client.post("/api/v1/ask", json={"question": "在庫管理"}, headers=headers)
    # /ask record_event は AskService 経由でも middleware 経由でも書く
    engine = create_app_engine(str(db_path))
    with engine.connect() as conn:
        actions = [
            r[0]
            for r in conn.execute(
                text("SELECT action FROM audit_log ORDER BY audit_id ASC")
            )
        ]
    assert "ask" in actions
