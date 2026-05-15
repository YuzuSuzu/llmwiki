"""管理画面 /ui/admin/* の axe-core 検証 (T19 Phase 9)。

対象:
    - /ui/admin/users (step-up MFA 前 = モーダル表示)
    - /ui/admin/users (step-up 完了後 = 一覧表示)
    - /ui/admin/audit-log (step-up 完了後)
"""

from __future__ import annotations

import pytest

from tests.a11y.conftest import login_as
from tests.a11y.helpers import assert_no_blocking_violations, run_axe

pytestmark = pytest.mark.a11y


def _admin_login_step_up(page: object, base_url: str, totp_code: str) -> None:
    """admin でログイン + step-up MFA を完了する。"""
    login_as(
        page,
        base_url,
        username="admin",
        totp_code=totp_code,
        next_path="/ui/admin/users",
    )


def test_admin_users_step_up_modal_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """step-up MFA モーダル (role=dialog) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    # totp 無しでログイン → step-up 未完了でモーダル表示
    login_as(page, base_url, username="admin", next_path="/ui/admin/users")
    page.goto(f"{base_url}/ui/admin/users")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/ui/admin/users (step-up modal)")


def test_admin_users_list_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """step-up 完了後の /ui/admin/users (テーブル) が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    totp = str(a11y_server["admin_totp"])
    _admin_login_step_up(page, base_url, totp)
    page.goto(f"{base_url}/ui/admin/users")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/ui/admin/users (list)")


def test_admin_audit_log_passes_wcag_aa(
    page: object, axe_js: str, a11y_server: dict[str, object]
) -> None:
    """/ui/admin/audit-log が WCAG 2.1 AA を満たす。"""
    base_url = str(a11y_server["base_url"])
    totp = str(a11y_server["admin_totp"])
    _admin_login_step_up(page, base_url, totp)
    page.goto(f"{base_url}/ui/admin/audit-log")  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]
    report = run_axe(page, axe_js=axe_js)  # type: ignore[arg-type]
    assert_no_blocking_violations(report, "/ui/admin/audit-log")
