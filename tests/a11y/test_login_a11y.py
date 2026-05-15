"""ログインページの axe-core WCAG 2.1 AA 検証 (T19 Phase 9)。

検証対象:
    - GET /login (未認証)
    - フォーム検証エラー後の /login (aria-invalid 等)

合格基準:
    - axe-core の Critical / Serious violations が 0 件であること
    - Moderate / Minor は report として残すが pass 判定
"""

from __future__ import annotations

import pytest

from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


def test_login_page_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """/login (未認証) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    page.goto(f"{base_url}/login")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/login")


def test_login_page_with_form_error_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """誤認証後の /login (role=alert + aria-invalid) も WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    page.goto(f"{base_url}/login")  # type: ignore[attr-defined]
    page.fill("#username", "no-such-user")  # type: ignore[attr-defined]
    page.fill("#password", "WrongPass!")  # type: ignore[attr-defined]
    page.click('button[type="submit"]')  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/login (form-error)")
