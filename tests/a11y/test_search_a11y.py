"""検索ページ /search の axe-core 検証 (T19 Phase 9)。

T19 DR M-1 追補: HTMX swap 後の DOM (検索結果カード) を再評価する。
"""

from __future__ import annotations

import pytest

from tests.a11y.conftest import login_as
from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


def test_search_page_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """/search (ログイン後 / 結果 0 件) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/search")
    page.goto(f"{base_url}/search?q=test")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(
        report, "/search", test_name="search_initial"
    )


def test_search_results_after_htmx_swap(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """HTMX で検索フォーム送信後の動的 DOM が WCAG 2.1 AA を満たす (M-1)。

    /search ページに HTMX form があり、submit 後の結果カード領域が
    networkidle まで反映される前提で、HTMX swap 完了後の DOM に対して
    axe を再実行する。
    """
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/search")
    page.goto(f"{base_url}/search")  # type: ignore[attr-defined]
    # 検索クエリ入力 → submit → HTMX swap 完了を待つ
    query_input = page.locator(  # type: ignore[attr-defined]
        'input[name="q"], #q, input[type="search"]'
    )
    if query_input.count() == 0:  # type: ignore[attr-defined]
        pytest.skip("search form not present on /search")
    query_input.first.fill("test")  # type: ignore[attr-defined]
    submit_buttons = page.locator('button[type="submit"]')  # type: ignore[attr-defined]
    if submit_buttons.count() > 0:  # type: ignore[attr-defined]
        submit_buttons.first.click()  # type: ignore[attr-defined]
    else:
        query_input.first.press("Enter")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(
        report, "/search (HTMX swap)", test_name="search_htmx_swap"
    )
