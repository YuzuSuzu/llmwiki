"""エラーページ (403 / 404 / 500) の axe-core 検証 (T19 Phase 9)。

未認証で /_errors/<code> にアクセスすると、各エラーページがレンダリングされる
(``tests/e2e/test_ac_31_38_ui_misc.py`` test_ac_34_* と同経路)。
"""

from __future__ import annotations

import pytest

from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


@pytest.mark.parametrize("status_code", [403, 404, 500])
def test_error_page_passes_wcag_aa(
    page: object,
    axe_js: str,
    a11y_server: dict[str, object],
    status_code: int,
) -> None:
    """エラーページ (403 / 404 / 500) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    # Playwright は 4xx/5xx でも DOM をレンダリングするので goto OK
    page.goto(  # type: ignore[attr-defined]
        f"{base_url}/_errors/{status_code}",
        wait_until="networkidle",
    )
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, f"/_errors/{status_code}")
