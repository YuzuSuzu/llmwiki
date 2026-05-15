"""LLM Pre/Post-condition guardrail latency 検証 (T21 Phase 9 / AC-05b)。

シナリオ:
    1. ``LlmGuardrail.verify_pre`` / ``verify_post`` を gold-set ベース request
       で N 回反復計測
    2. p50 / p95 / p99 を benchmark_results/ に出力
    3. p95 < 50ms を assert (LLM 本体呼出 latency への影響を 10% 未満に抑える
       ことを担保。NFR-P-01 600ms に対して 50ms 以下なら 8% 程度)

留意点:
    - 本テストはドメイン純粋関数 (``LlmGuardrail``) を直接計測する。
      LLM adapter 呼出や DB アクセスは含まない (guardrail 単体の性能特性)。
"""

from __future__ import annotations

import logging
import time

import pytest

from feature_locator.domain.models.llm import LlmRequest, LlmResponse
from feature_locator.domain.services.llm_guardrail import LlmGuardrail
from tests.benchmark.helpers import (
    get_active_profile,
    measure_latencies,
    write_metrics,
)

logger = logging.getLogger(__name__)

#: guardrail 単体の p95 上限 (ms)、本番判定では NFR-P-01 全体に対する 10% 目安。
GUARDRAIL_P95_MS_LIMIT: float = 50.0


def _make_request(structured_results_size: int) -> LlmRequest:
    """``LlmRequest`` を ``size`` 件の structured_results 付きで組み立てる。"""
    structured = tuple(
        {
            "feature_id": i,
            "file_id": i * 10,
            "canonical_name": f"Bench機能_{i:04d}",
            "path": f"/bench/folder/file_{i:06d}.md",
            "file_name": f"file_{i:06d}.md",
        }
        for i in range(structured_results_size)
    )
    return LlmRequest(
        question="影響範囲は?",
        requesting_sid="S-BENCH-1",
        visible_feature_ids=frozenset(range(structured_results_size)),
        visible_file_ids=frozenset(i * 10 for i in range(structured_results_size)),
        structured_results=structured,
    )


def _make_response(reference_count: int) -> LlmResponse:
    """``LlmResponse`` を答えテキスト + reference 入りで作成する。"""
    text = "在庫管理機能と売上管理機能の影響範囲は以下の通り:\n" + "\n".join(
        f"- Bench機能_{i:04d} は file_{i:06d}.md を参照" for i in range(reference_count)
    )
    return LlmResponse(answer=text, model="bench-model", latency_ms=100)


@pytest.mark.slow
def test_llm_pre_condition_latency() -> None:
    """verify_pre が p95 < 50ms (structured_results=20 件)。"""
    guardrail = LlmGuardrail()
    request = _make_request(structured_results_size=20)
    profile = get_active_profile()
    iterations = max(200, profile.request_count // 5)

    samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        guardrail.verify_pre(request)
        samples.append(time.perf_counter() - t0)

    stats = measure_latencies(samples)
    write_metrics(
        "LLM_pre_condition_latency",
        profile,
        {
            "scenario": "verify_pre",
            "structured_results_size": 20,
            "limit_p95_ms": GUARDRAIL_P95_MS_LIMIT,
            "latency": stats.to_dict(),
            "pass": stats.p95_ms < GUARDRAIL_P95_MS_LIMIT,
        },
    )

    logger.info(
        "verify_pre latency: p50=%.3fms p95=%.3fms p99=%.3fms",
        stats.p50_ms,
        stats.p95_ms,
        stats.p99_ms,
    )
    assert stats.p95_ms < GUARDRAIL_P95_MS_LIMIT, (
        f"verify_pre p95={stats.p95_ms:.3f}ms over {GUARDRAIL_P95_MS_LIMIT}ms"
    )


@pytest.mark.slow
def test_llm_post_condition_latency() -> None:
    """verify_post が p95 < 50ms (構造化検索結果 20 件 + 回答テキスト)。"""
    guardrail = LlmGuardrail()
    request = _make_request(structured_results_size=20)
    response = _make_response(reference_count=10)
    profile = get_active_profile()
    iterations = max(200, profile.request_count // 5)

    samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        guardrail.verify_post(response, request)
        samples.append(time.perf_counter() - t0)

    stats = measure_latencies(samples)
    write_metrics(
        "LLM_post_condition_latency",
        profile,
        {
            "scenario": "verify_post",
            "structured_results_size": 20,
            "response_text_length": len(response.answer),
            "limit_p95_ms": GUARDRAIL_P95_MS_LIMIT,
            "latency": stats.to_dict(),
            "pass": stats.p95_ms < GUARDRAIL_P95_MS_LIMIT,
        },
    )

    logger.info(
        "verify_post latency: p50=%.3fms p95=%.3fms p99=%.3fms",
        stats.p50_ms,
        stats.p95_ms,
        stats.p99_ms,
    )
    assert stats.p95_ms < GUARDRAIL_P95_MS_LIMIT, (
        f"verify_post p95={stats.p95_ms:.3f}ms over {GUARDRAIL_P95_MS_LIMIT}ms"
    )
