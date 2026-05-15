"""/ask 自然言語問い合わせページの axe-core 検証 (T19 Phase 9)。

T19 DR M-1 追補: HTMX swap 後の DOM (LLM 回答パネル / エラーメッセージ) を
再評価する。
"""

from __future__ import annotations

import pytest

from tests.a11y.conftest import login_as
from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


def test_ask_page_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """/ask が WCAG 2.1 AA を満たす (LLM mode によらず構造のみ評価)。"""
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/ask")
    page.goto(f"{base_url}/ask")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(
        report, "/ask", test_name="ask_initial"
    )


def test_ask_response_after_htmx_swap(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """HTMX swap 後の DOM (回答 / エラー) が WCAG 2.1 AA を満たす (M-1)。

    LLM mode が none / external であれば 503 / not_available が
    aria-live="polite" 領域に挿入される。その状態の DOM 構造を検査する。
    """
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/ask")
    page.goto(f"{base_url}/ask")  # type: ignore[attr-defined]
    question_input = page.locator(  # type: ignore[attr-defined]
        'textarea[name="question"], input[name="question"], #question'
    )
    if question_input.count() == 0:  # type: ignore[attr-defined]
        pytest.skip("question form not present on /ask")
    question_input.first.fill("テスト質問")  # type: ignore[attr-defined]
    submit_buttons = page.locator('button[type="submit"]')  # type: ignore[attr-defined]
    if submit_buttons.count() == 0:  # type: ignore[attr-defined]
        pytest.skip("submit button not present on /ask")
    submit_buttons.first.click()  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(
        report, "/ask (HTMX swap)", test_name="ask_htmx_swap"
    )
