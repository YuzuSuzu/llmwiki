"""``audit_log.html.j2`` の render テスト (T13 / FR-19、R2-m-1)。

step-up MFA 完了の有無による分岐 (modal 表示 / テーブル表示) と、
1 行あたりの主要セル (audit_id / ts / action / user_id / row_hash 末尾 8) が
適切に render されることを検証する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

#: テンプレディレクトリ (本プロジェクト固定)。
_TEMPLATE_DIR = (
    Path(__file__).parent.parent.parent.parent
    / "src"
    / "feature_locator"
    / "web"
    / "templates"
)


@pytest.fixture(scope="module")
def env() -> Environment:
    """audit_log.html.j2 専用 Jinja2 Environment。"""
    environment = Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "htm", "xml", "j2"]),
        auto_reload=False,
    )
    environment.globals["STATIC_URL_PREFIX"] = "/static"
    environment.globals["DEFAULT_PAGE_SIZE"] = 20
    return environment


class _DummyRequest:
    """Jinja2Templates が要求する request の最小モック。"""

    def __init__(self) -> None:
        self.url = type("Url", (), {"path": "/admin/audit-log"})()
        self.scope = {"type": "http"}


def _base_ctx() -> dict[str, object]:
    return {
        "request": _DummyRequest(),
        "page_title": "監査ログ",
        "current_user": {
            "user_id": 1,
            "username": "admin",
            "display_name": "Admin",
            "is_admin": True,
            "step_up_verified": True,
        },
        "active_nav": "admin",
        "error_message": None,
    }


class TestAuditLogTemplate:
    """``pages/admin/audit_log.html.j2`` の render 挙動。"""

    def test_step_up_required_shows_modal(self, env: Environment) -> None:
        """step_up_required=True ならモーダルが表示される。"""
        tpl = env.get_template("pages/admin/audit_log.html.j2")
        ctx = _base_ctx() | {
            "audit_entries": [],
            "step_up_required": True,
        }
        out = tpl.render(**ctx)
        assert 'role="dialog"' in out or "再認証" in out

    def test_empty_log_renders_placeholder(self, env: Environment) -> None:
        """エントリ 0 件のとき placeholder 行が render される。"""
        tpl = env.get_template("pages/admin/audit_log.html.j2")
        ctx = _base_ctx() | {
            "audit_entries": [],
            "step_up_required": False,
        }
        out = tpl.render(**ctx)
        assert "<h1" in out
        assert "監査ログ" in out
        assert "監査ログがありません" in out

    def test_entries_render_basic_cells(self, env: Environment) -> None:
        """audit_id / ts / action / user_id / row_hash 末尾 8 が表示される。"""
        tpl = env.get_template("pages/admin/audit_log.html.j2")
        long_hash = "f" * 56 + "deadbeef"  # 末尾 8 = "deadbeef"
        ctx = _base_ctx() | {
            "audit_entries": [
                {
                    "audit_id": 101,
                    "ts": "2026-05-15T00:00:00",
                    "action": "search",
                    "user_id": 7,
                    "resource_type": "file",
                    "resource_id": 42,
                    "allowed": True,
                    "row_hash": long_hash,
                }
            ],
            "step_up_required": False,
        }
        out = tpl.render(**ctx)
        assert "101" in out
        assert "2026-05-15T00:00:00" in out
        assert "search" in out
        assert "deadbeef" in out  # 末尾 8 切り出し
        assert long_hash not in out  # 全体は表示されない

    def test_denied_entry_shows_warning_icon(self, env: Environment) -> None:
        """``allowed=False`` の行は denied アイコンが付与される。"""
        tpl = env.get_template("pages/admin/audit_log.html.j2")
        ctx = _base_ctx() | {
            "audit_entries": [
                {
                    "audit_id": 1,
                    "ts": "2026-05-15T00:00:00",
                    "action": "search",
                    "user_id": None,
                    "resource_type": None,
                    "resource_id": None,
                    "allowed": False,
                    "row_hash": "0" * 64,
                }
            ],
            "step_up_required": False,
        }
        out = tpl.render(**ctx)
        assert 'aria-label="denied"' in out

    def test_a11y_attributes_present(self, env: Environment) -> None:
        """caption / scope / aria-labelledby が存在する (WCAG 1.3.1)。"""
        tpl = env.get_template("pages/admin/audit_log.html.j2")
        ctx = _base_ctx() | {
            "audit_entries": [],
            "step_up_required": False,
        }
        out = tpl.render(**ctx)
        assert "<caption" in out
        assert 'scope="col"' in out
        assert 'aria-labelledby="audit-table-heading"' in out
