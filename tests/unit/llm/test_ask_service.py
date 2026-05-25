"""AskService ユニットテスト (T14 Phase 8 / AC-05b)。

FakeLlmAdapter / FakeAcl / FakeAudit を注入し、Pre / Post 違反 / external
モード / 監査記録の各シナリオを検証する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from feature_locator.application.llm.ask_service import (
    AskService,
    AskServiceConfig,
)
from feature_locator.application.search.search_service import FeatureHit
from feature_locator.domain.models.llm import (
    LlmMode,
    LlmRequest,
    LlmResponse,
)
from feature_locator.domain.services.llm_guardrail import LlmGuardrail

SID = "S-1-5-21-FAKE-USER"


# ----------------------- Test doubles -----------------------


@dataclass
class FakeLlmAdapter:
    """テスト用 LlmAdapter (応答を固定 / 例外も差し込み可)。"""

    response_answer: str = "在庫管理機能の仕様は spec.md にあります。"
    raise_runtime: bool = False
    raise_timeout: bool = False
    mode_value: LlmMode = LlmMode.EMBEDDED
    last_request: LlmRequest | None = None

    @property
    def mode(self) -> LlmMode:
        return self.mode_value

    def generate(self, request: LlmRequest, *, timeout_sec: int) -> LlmResponse:
        self.last_request = request
        if self.raise_runtime:
            raise RuntimeError("simulated upstream failure")
        if self.raise_timeout:
            raise TimeoutError("simulated timeout")
        return LlmResponse(
            answer=self.response_answer,
            model="fake-model",
            latency_ms=10,
            token_count=12,
        )


@dataclass
class FakeSearchService:
    """テスト用 SearchService (固定 hits を返す)。"""

    hits: list[FeatureHit] = field(default_factory=list)
    visible_filter_received: set[int] | None = None

    def search(
        self,
        query: str,
        *,
        limit: int,
        offset: int,
        visible_file_ids: set[int] | None,
    ) -> list[FeatureHit]:
        self.visible_filter_received = visible_file_ids
        return list(self.hits[:limit])


@dataclass
class FakeAclQueryService:
    """テスト用 AclQueryService (固定可視 file_id / feature_id を返す)。

    R1-C-1: ``get_visible_feature_ids`` を実装する。LLM Pre 検証が
    structured_results 由来でなく独立した ACL クエリで動作することを
    検証可能にする。
    """

    visible: set[int] = field(default_factory=set)
    visible_features: set[int] = field(default_factory=set)

    async def get_visible_file_ids(self, sid: str) -> set[int]:
        return set(self.visible)

    async def get_visible_feature_ids(self, sid: str) -> set[int]:
        return set(self.visible_features)


@dataclass
class FakeAuditService:
    """テスト用 AuditService (record_event を array に積む)。"""

    events: list[dict[str, Any]] = field(default_factory=list)

    def record_event(
        self,
        *,
        action: str,
        user_id: int | None,
        resource_type: str | None,
        resource_id: int | None,
        allowed: bool,
        query: str | None = None,
        metadata: dict[str, Any] | None = None,
        ts: object = None,
    ) -> int:
        self.events.append(
            {
                "action": action,
                "user_id": user_id,
                "allowed": allowed,
                "metadata": metadata or {},
            }
        )
        return len(self.events)


def _make_service(
    *,
    llm: FakeLlmAdapter,
    hits: list[FeatureHit] | None = None,
    visible: set[int] | None = None,
    visible_features: set[int] | None = None,
    audit: FakeAuditService | None = None,
) -> tuple[AskService, FakeSearchService, FakeAclQueryService, FakeAuditService]:
    """テスト用 AskService factory。

    Args:
        visible_features: ``None`` の場合は ``hits`` の feature_id 集合を
            自動的に可視扱いに含める (R1-C-1: 既存正常系テストを保つため)。
    """
    search = FakeSearchService(hits=hits or [])
    if visible_features is None:
        derived = {int(h.feature_id) for h in (hits or [])}
    else:
        derived = set(visible_features)
    acl = FakeAclQueryService(
        visible=visible or set(), visible_features=derived
    )
    audit_service = audit or FakeAuditService()
    service = AskService(
        llm_adapter=llm,
        guardrail=LlmGuardrail(),
        search_service=search,  # type: ignore[arg-type]
        acl_query_service=acl,  # type: ignore[arg-type]
        audit_service=audit_service,  # type: ignore[arg-type]
        config=AskServiceConfig(timeout_sec=5, max_search_context=10),
    )
    return service, search, acl, audit_service


# ----------------------- Tests -----------------------


@pytest.mark.asyncio
async def test_ask_no_db_hits_falls_back_to_llm_general_knowledge() -> None:
    """T24-BV: DB hit 0 件でも LLM フォールバック呼出を実行 (T24-BR 撤回)。

    ユーザ要件変更: 「DB にない場合でも AI 一般知識として回答してよい」
    prompt 側で「DB 該当なし」「一般知識として」の H2 セクションを必ず出力させる。
    """
    from feature_locator.infrastructure.llm.codex_cli_adapter import _build_prompt

    llm = FakeLlmAdapter(response_answer="## DB 状況\n該当なし\n\n## 一般知識としての回答\n...")
    service, _, _, audit = _make_service(llm=llm, hits=[], visible={10})
    report = await service.ask("DB に無い質問", requesting_sid=SID, user_id=42)

    # LLM が呼ばれている (structured_results=() のまま渡される)
    assert llm.last_request is not None
    assert llm.last_request.structured_results == ()
    assert report.status == "ok"
    assert report.response is not None
    # ★ DR #4: prompt セクション指示の検証 (regression 検知)
    prompt = _build_prompt(llm.last_request)
    assert "## DB 状況" in prompt
    assert "## 一般知識としての回答" in prompt
    assert "DB 該当なしモード" in prompt
    # ★ DR #1: 監査メタに hit_count / fallback 記録 (運用評価可能)
    ok_events = [e for e in audit.events if e["action"] == "ask" and e["allowed"] is True]
    assert len(ok_events) >= 1
    meta = ok_events[-1]["metadata"]
    assert meta.get("hit_count") == 0
    assert meta.get("fallback") is True


@pytest.mark.asyncio
async def test_ask_external_mode_returns_not_available_without_calling_llm() -> None:
    """external モードでは LLM を呼ばずに not_available を返す。"""
    llm = FakeLlmAdapter(mode_value=LlmMode.EXTERNAL)
    service, _, _, audit = _make_service(llm=llm)
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "not_available"
    assert llm.last_request is None
    # 監査ログには記録される (allowed=False)
    assert any(e["allowed"] is False for e in audit.events)


@pytest.mark.asyncio
async def test_ask_returns_ok_on_happy_path() -> None:
    """正常系: status=ok / response 付き / 監査 allowed=True 記録。"""
    hits = [
        FeatureHit(
            feature_id=1,
            canonical_name="在庫管理",
            score=0.9,
            file_count=2,
            project_labels=("local-dev",),
        )
    ]
    llm = FakeLlmAdapter(response_answer="在庫管理機能の仕様の概要です。")
    service, search, _, audit = _make_service(llm=llm, hits=hits, visible={10})
    report = await service.ask("在庫", requesting_sid=SID, user_id=42)

    assert report.status == "ok"
    assert report.response is not None
    assert "在庫管理機能" in report.response.answer
    # ACL フィルタが SearchService に渡ること
    assert search.visible_filter_received == {10}
    # 監査記録: allowed=True
    assert any(e["allowed"] is True and e["action"] == "ask" for e in audit.events)


@pytest.mark.asyncio
async def test_ask_pre_violation_blocks_llm_call() -> None:
    """R1-C-1 / R1-M-6: structured に不可視 feature_id があれば LLM を呼ばずに
    ``validation_failed``。

    visible_feature_ids は ACL から独立に取得されるため、SearchService が
    返す hit に対し ``feature_id`` がそこに含まれない場合 Pre 違反になる。
    """
    hits = [
        FeatureHit(
            feature_id=99,  # ACL の可視集合 ({1}) には含まれない
            canonical_name="不可視機能",
            score=0.7,
            file_count=1,
        )
    ]
    llm = FakeLlmAdapter()
    audit = FakeAuditService()
    service, _, _, _ = _make_service(
        llm=llm,
        hits=hits,
        visible={10},
        visible_features={1},  # feature_id=99 を意図的に除外
        audit=audit,
    )
    report = await service.ask("不可視", requesting_sid=SID, user_id=42)
    assert report.status == "validation_failed", report
    assert report.guardrail is not None
    assert not report.guardrail.ok
    # LLM は呼ばれない (AC-05b)
    assert llm.last_request is None
    # 監査記録 (allowed=False, status=pre_failed)
    assert any(
        e["allowed"] is False
        and e.get("metadata", {}).get("status") == "pre_failed"
        for e in audit.events
    ), audit.events
    # R1-M-4: validation_failed 時の sources は外部出力に乗らない
    assert report.sources == ()


@pytest.mark.asyncio
async def test_ask_post_violation_discards_response() -> None:
    """LLM が不可視機能名を含めた回答を返したら全体破棄 (AC-05b.3)。"""
    hits = [
        FeatureHit(
            feature_id=1,
            canonical_name="在庫管理",
            score=0.9,
            file_count=2,
        )
    ]
    # LLM 応答に「売上管理機能」(未開示) を含める → Post 違反
    llm = FakeLlmAdapter(
        response_answer="在庫管理機能と売上管理機能を参照してください。"
    )
    service, _, _, audit = _make_service(llm=llm, hits=hits, visible={10})
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "validation_failed"
    assert report.guardrail is not None
    assert not report.guardrail.ok
    # 監査記録: allowed=False
    assert any(e["allowed"] is False for e in audit.events)


@pytest.mark.asyncio
async def test_ask_llm_runtime_error_returns_error() -> None:
    """LLM が RuntimeError を投げたら status=error、リトライしない。"""
    llm = FakeLlmAdapter(raise_runtime=True)
    hits = [FeatureHit(feature_id=1, canonical_name="在庫管理", score=0.5, file_count=1)]
    service, _, _, audit = _make_service(llm=llm, hits=hits, visible={10})
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "error"
    assert any(e["allowed"] is False for e in audit.events)


@pytest.mark.asyncio
async def test_ask_llm_timeout_returns_error() -> None:
    """LLM タイムアウトは status=error (リトライは adapter 内、ここでは伝播のみ)。"""
    llm = FakeLlmAdapter(raise_timeout=True)
    hits = [FeatureHit(feature_id=1, canonical_name="在庫管理", score=0.5, file_count=1)]
    service, _, _, _ = _make_service(llm=llm, hits=hits, visible={10})
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "error"
    assert report.reason == "llm_timeout"


@pytest.mark.asyncio
async def test_ask_empty_question_returns_error() -> None:
    """空文字 / 空白のみ質問は status=error。"""
    llm = FakeLlmAdapter()
    service, _, _, _ = _make_service(llm=llm)
    report = await service.ask("   ", requesting_sid=SID, user_id=42)
    assert report.status == "error"


@pytest.mark.asyncio
async def test_ask_none_mode_returns_not_available() -> None:
    """mode=none は LLM 呼ばず not_available。"""
    llm = FakeLlmAdapter(mode_value=LlmMode.NONE)
    service, _, _, _ = _make_service(llm=llm)
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "not_available"


# --------------------------- R2-C-2 audit redaction ---------------------------


@pytest.mark.asyncio
async def test_ask_post_violation_redacts_feature_name_in_audit() -> None:
    """R2-C-2 / NFR-S-20: Post 違反時の audit_log.metadata に機能名平文を残さない。

    旧実装は ``violated_sample = ["feature_name=売上管理機能", ...]`` のように
    機能名を平文で audit_log に書き込んでいた。修正後は SHA-256 hash 化された
    形式 (``feature_name=<sha256:xxxxxxxx>``) で保存されること。
    """
    hits = [
        FeatureHit(
            feature_id=1,
            canonical_name="在庫管理",
            score=0.9,
            file_count=2,
        )
    ]
    secret_name = "売上管理機能"
    llm = FakeLlmAdapter(response_answer=f"在庫管理機能と{secret_name}を参照してください。")
    service, _, _, audit = _make_service(llm=llm, hits=hits, visible={10})
    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "validation_failed"

    # post_failed エントリを取得
    post_failed = [
        e for e in audit.events
        if e.get("metadata", {}).get("status") == "post_failed"
    ]
    assert post_failed, audit.events
    meta = post_failed[0]["metadata"]
    # violated_sample が含まれる
    assert "violated_sample" in meta
    sample = meta["violated_sample"]
    # 機能名平文が一切含まれないこと (NFR-S-20)
    for entry in sample:
        assert secret_name not in entry, (
            f"audit metadata leaked feature name: {entry}"
        )
    # SHA-256 hash 形式が含まれる
    assert any("<sha256:" in entry for entry in sample), sample
    # reason 平文が含まれないこと
    assert "reason" not in meta, meta
    assert secret_name not in str(meta), meta


# --------------------------- R2-M-2 timing-attack padding ---------------------------


@pytest.mark.asyncio
async def test_ask_pads_min_latency_for_timing_attack_defense(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2-M-2 / NFR-S-17: pre 違反 と 成功 の応答時間がほぼ同じになるよう padding。

    R2-M-3 改: ``time.monotonic()`` 精度依存 (Windows では約 15ms 粒度) を
    排除するため、``asyncio.sleep`` の呼出引数を直接検証する。
    padding が必要な経路では ``asyncio.sleep(positive)`` が必ず 1 回呼ばれ、
    その引数が ``min_latency_sec`` 近傍であることを確認する。
    """
    import asyncio as _asyncio

    hits = [
        FeatureHit(
            feature_id=99,  # ACL の visible_features={1} に含まれない
            canonical_name="不可視機能",
            score=0.7,
            file_count=1,
        )
    ]
    llm = FakeLlmAdapter()
    search = FakeSearchService(hits=hits)
    acl = FakeAclQueryService(visible={10}, visible_features={1})
    audit = FakeAuditService()
    service = AskService(
        llm_adapter=llm,
        guardrail=LlmGuardrail(),
        search_service=search,  # type: ignore[arg-type]
        acl_query_service=acl,  # type: ignore[arg-type]
        audit_service=audit,  # type: ignore[arg-type]
        config=AskServiceConfig(
            timeout_sec=2, max_search_context=10, min_latency_sec=0.15
        ),
    )

    # ``asyncio.sleep`` をモック化して呼出引数を捕捉する。本来の sleep を
    # 待つと wall-clock 精度 (Windows GIL タイマー 15ms 粒度) に依存して
    # flaky になる。padding 計算ロジックそのものを検証する。
    sleep_calls: list[float] = []
    real_sleep = _asyncio.sleep

    async def _spy_sleep(seconds: float) -> None:
        sleep_calls.append(float(seconds))
        # 0 で実 sleep を呼んで他の coroutine に yield する。
        await real_sleep(0)

    monkeypatch.setattr(
        "feature_locator.application.llm.ask_service.asyncio.sleep", _spy_sleep
    )

    report = await service.ask("質問", requesting_sid=SID, user_id=42)
    assert report.status == "validation_failed"
    # padding 用 sleep が 1 回呼ばれ、引数 > 0 であること。
    positive = [s for s in sleep_calls if s > 0]
    assert len(positive) == 1, sleep_calls
    # padding 値は min_latency_sec=0.15 を上回らない範囲 (0 < x <= 0.15)。
    assert 0 < positive[0] <= 0.15, positive
