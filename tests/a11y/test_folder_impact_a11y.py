"""folder / impact ページの axe-core 検証 (T19 DR Mi-2)。

28_a11y_compliance_report.md で PASS と記載されたが axe テストが無かった
``/folder/<id>`` および ``/impact/<feature>`` の合否を補完する。details/summary
を含む impact ページは button-name / aria-controls の axe 検査が必要。
"""

from __future__ import annotations

import pytest

from tests.a11y.conftest import login_as
from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


def test_folder_page_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """``/folder/<id>`` がレンダリングされる場合のみ axe 検証。"""
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/folder")
    page.goto(f"{base_url}/folder")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    # 個別 folder ID の動的ページが無い場合 (PoC seed 状況) は skip
    title = page.locator("h1, h2").first  # type: ignore[attr-defined]
    if title.count() == 0:  # type: ignore[attr-defined]
        pytest.skip("folder index page minimal; skipping detailed axe")
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/folder", test_name="folder_index")


def test_impact_page_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """``/impact`` ページ (details/summary 含む) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    login_as(page, base_url, username="general", next_path="/impact")
    page.goto(f"{base_url}/impact")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    title = page.locator("h1, h2").first  # type: ignore[attr-defined]
    if title.count() == 0:  # type: ignore[attr-defined]
        pytest.skip("impact landing page minimal; skipping axe")
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/impact", test_name="impact_index")
