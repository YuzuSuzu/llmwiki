"""テンプレート render テスト (T13 Phase 7)。

各 page テンプレートが少なくとも syntax error なく render できることを確認する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

#: テンプレディレクトリ。
_TEMPLATE_DIR = (
    Path(__file__).parent.parent.parent.parent / "src" / "feature_locator" / "web" / "templates"
)


@pytest.fixture(scope="module")
def env() -> Environment:
    """Jinja2 Environment を構築する (request mock を埋め込み)。"""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "htm", "xml", "j2"]),
        auto_reload=False,
    )
    env.globals["STATIC_URL_PREFIX"] = "/static"
    env.globals["DEFAULT_PAGE_SIZE"] = 20
    return env


class _DummyRequest:
    """Jinja2Templates が要求する ``request`` の最小モック。"""

    def __init__(self) -> None:
        self.url = type("Url", (), {"path": "/test"})()
        self.scope = {"type": "http"}


def _base_ctx() -> dict[str, object]:
    return {
        "request": _DummyRequest(),
        "page_title": "Test",
        "current_user": {
            "user_id": 1,
            "username": "alice",
            "display_name": "Alice",
            "is_admin": False,
            "step_up_verified": False,
        },
        "active_nav": "search",
        "error_message": None,
    }


def test_login_template_renders(env: Environment) -> None:
    """ログインテンプレートが render できる。"""
    tpl = env.get_template("pages/login.html.j2")
    out = tpl.render(
        request=_DummyRequest(),
        page_title="Sign in",
        next_path="/search",
        error_message=None,
        username_prefill="",
    )
    assert "<html" in out
    assert 'lang="ja"' in out
    assert "<h1" in out
    assert "Feature Locator" in out


def test_login_template_shows_error(env: Environment) -> None:
    """エラーメッセージが表示される (3.3.1)。"""
    tpl = env.get_template("pages/login.html.j2")
    out = tpl.render(
        request=_DummyRequest(),
        page_title="Sign in",
        next_path="/search",
        error_message="認証に失敗しました",
        username_prefill="alice",
    )
    assert "認証に失敗しました" in out
    assert 'role="alert"' in out
    assert 'aria-invalid="true"' in out


def test_search_template_renders_empty(env: Environment) -> None:
    """空状態でも render 可能。"""
    tpl = env.get_template("pages/search.html.j2")
    ctx = _base_ctx() | {
        "query": "",
        "hits": [],
        "total": 0,
    }
    out = tpl.render(**ctx)
    assert "<h1" in out
    assert 'aria-live="polite"' in out


def test_search_template_renders_hits(env: Environment) -> None:
    """検索結果カードが render される。"""
    tpl = env.get_template("pages/search.html.j2")
    ctx = _base_ctx() | {
        "query": "kinou",
        "total": 1,
        "hits": [
            {
                "feature_id": 42,
                "canonical_name": "A kinou",
                "score": 0.92,
                "file_count": 3,
                "project_labels": ["team-A"],
                "snippet": "test snippet",
            }
        ],
    }
    out = tpl.render(**ctx)
    assert "A kinou" in out
    assert "team-A" in out
    assert "0.92" in out
    assert "/impact/42" in out


def test_impact_template_renders(env: Environment) -> None:
    """影響範囲テンプレが render できる。"""
    tpl = env.get_template("pages/impact.html.j2")
    ctx = _base_ctx() | {
        "feature_id": 7,
        "report": {
            "feature_id": 7,
            "feature_name": "Test Feature",
            "cooccurring": [],
            "categorized": {},
            "archived": [],
            "confidence": 0.86,
        },
    }
    out = tpl.render(**ctx)
    assert "<h1" in out
    assert "影響範囲調査" in out
    assert "0.86" in out


def test_folder_template_renders(env: Environment) -> None:
    """フォルダテンプレが render できる。"""
    tpl = env.get_template("pages/folder.html.j2")
    ctx = _base_ctx() | {"folder_path": "/work/x"}
    out = tpl.render(**ctx)
    assert "<h1" in out
    assert "フォルダ詳細" in out
    assert "/work/x" in out


def test_admin_users_template_step_up_required(env: Environment) -> None:
    """step-up MFA 未完了時はモーダルが render される。"""
    tpl = env.get_template("pages/admin/users.html.j2")
    ctx = _base_ctx() | {
        "users": [],
        "step_up_required": True,
        "active_nav": "admin",
    }
    ctx["current_user"]["is_admin"] = True  # type: ignore[index]
    out = tpl.render(**ctx)
    assert 'role="dialog"' in out
    assert 'aria-modal="true"' in out
    assert "再認証が必要" in out


def test_admin_users_template_with_rows(env: Environment) -> None:
    """ユーザ行が render される。"""
    tpl = env.get_template("pages/admin/users.html.j2")
    ctx = _base_ctx() | {
        "users": [
            {
                "user_id": 1,
                "username": "alice",
                "display_name": "Alice T",
                "sid_masked": "S-1-5-21-1-2-3-***",
                "status": "active",
                "is_admin": False,
                "created_at": "2026-05-14",
            }
        ],
        "step_up_required": False,
        "active_nav": "admin",
    }
    out = tpl.render(**ctx)
    assert "alice" in out
    assert "Alice T" in out
    assert "S-1-5-21-1-2-3-***" in out


@pytest.mark.parametrize(
    "tpl_path",
    [
        "pages/errors/403.html.j2",
        "pages/errors/404.html.j2",
        "pages/errors/500.html.j2",
    ],
)
def test_error_templates_render(env: Environment, tpl_path: str) -> None:
    """エラーページが render できる。"""
    tpl = env.get_template(tpl_path)
    out = tpl.render(
        request=_DummyRequest(),
        page_title="Error",
        current_user=None,
        error_code=403,
        error_message="test error",
    )
    assert "<h1" in out
    assert 'lang="ja"' in out
