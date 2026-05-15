"""a11y テスト用 fixture (T19 Phase 9)。

責務:
    - Playwright (Python) と axe-core (npm) が揃っていない環境では
      モジュール単位で skip する。Windows ローカル開発環境を壊さない。
    - FastAPI app を background thread で Uvicorn 起動し、Playwright から
      ``http://127.0.0.1:<port>/`` でアクセスできる base_url を提供する。
    - E2E と同じ ``E2EContext`` builder を再利用し、admin / general /
      restricted ユーザを seed 済 DB で利用可能にする。
    - axe-core JS を 1 回だけ読み込んで session スコープで共有する。

設計方針:
    - 既存 ``tests/e2e/conftest.py`` の ``_build_container`` /
      ``_apply_migrations`` を再利用 (DRY)。ただし循環 import を避ける
      ため import 関数内で遅延読み込みする。
    - Uvicorn は ``log_level="warning"`` で起動し、CI ログを汚さない。
    - サーバ起動完了は ``/health`` ポーリングで同期する。
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Optional dependency guard (Playwright + axe-core)
# ---------------------------------------------------------------------------

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright not installed; install with `pip install playwright && playwright install chromium`",
)


def _find_free_port() -> int:
    """OS から空きポートを 1 つ確保する。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ---------------------------------------------------------------------------
# axe-core JS (session scope)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def axe_js(project_root: Path) -> str:
    """axe-core JS を 1 回だけ読み込んでテスト間で共有する。"""
    from tests.a11y.helpers import axe_script_path

    try:
        path = axe_script_path(project_root)
    except FileNotFoundError as exc:
        pytest.skip(str(exc))
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Playwright browser / page
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def playwright_browser() -> Iterator[object]:
    """session スコープで Chromium を 1 個だけ起動する。"""
    pw = playwright_sync.sync_playwright().start()
    try:
        try:
            browser = pw.chromium.launch(headless=True)
        except Exception as exc:
            pytest.skip(f"Chromium launch failed: {exc}. Run 'playwright install chromium'.")
        try:
            yield browser
        finally:
            browser.close()
    finally:
        pw.stop()


@pytest.fixture
def page(playwright_browser: object) -> Iterator[object]:
    """テストごとに独立した browser_context + Page を作成する。"""
    browser = playwright_browser
    context = browser.new_context()  # type: ignore[attr-defined]
    try:
        p = context.new_page()
        yield p
    finally:
        context.close()


# ---------------------------------------------------------------------------
# FastAPI app server (background thread)
# ---------------------------------------------------------------------------


class _UvicornThread(threading.Thread):
    """Uvicorn server を daemon thread で起動するラッパ。"""

    def __init__(self, app: object, host: str, port: int) -> None:
        super().__init__(daemon=True)
        import uvicorn

        config = uvicorn.Config(
            app=app,  # type: ignore[arg-type]
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        self._server = uvicorn.Server(config)

    def run(self) -> None:
        self._server.run()

    def shutdown(self) -> None:
        self._server.should_exit = True


def _wait_until_ready(host: str, port: int, timeout: float = 10.0) -> None:
    """Uvicorn が listen 完了するまでポーリングする。"""
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            last_err = exc
        time.sleep(0.1)
    raise RuntimeError(f"server did not become ready on {host}:{port}: {last_err}")


@pytest.fixture(scope="session")
def a11y_server(
    tmp_path_factory: pytest.TempPathFactory, project_root: Path
) -> Iterator[dict[str, object]]:
    """Alembic 済 DB + 3 ユーザ seed + Uvicorn 起動した base_url を返す。

    T19 DR M-4: scope="session" に変更し、9 a11y テストで DB+Uvicorn の
    起動コストを 1 回に集約する。``tmp_path_factory.mktemp`` でセッション
    寿命のディレクトリを得る。

    Returns:
        ``{"base_url": "http://127.0.0.1:<port>",
            "ctx": E2EContext,
            "admin_totp": str}``
    """
    # 既存 E2E conftest 内 helper を遅延 import (循環防止)
    from feature_locator.api.app import create_app
    from feature_locator.infrastructure.acl.fake_acl_provider import FakeAclProvider
    from tests.e2e.conftest import (  # type: ignore[import-not-found]
        E2EContext,
        _apply_migrations,
        _build_container,
        current_totp_code,
        seed_users,
    )

    tmp_path = tmp_path_factory.mktemp("a11y")
    db_path = tmp_path / "a11y.db"
    _apply_migrations(db_path, project_root)
    acl_provider = FakeAclProvider()
    container = _build_container(db_path, acl_provider)
    ctx = E2EContext(db_path=db_path, container=container, acl_provider=acl_provider)
    seed_users(ctx)
    totp_code = current_totp_code(ctx)

    app = create_app(container=container)
    # DummyDelay を 0 にする (テスト時間短縮)
    for mw in getattr(app, "user_middleware", []):
        if mw.cls.__name__ == "DummyDelayMiddleware":
            mw.kwargs["min_delay_ms"] = 0

    port = _find_free_port()
    host = "127.0.0.1"
    thread = _UvicornThread(app, host=host, port=port)
    thread.start()
    try:
        _wait_until_ready(host, port)
        yield {
            "base_url": f"http://{host}:{port}",
            "ctx": ctx,
            "admin_totp": totp_code,
        }
    finally:
        thread.shutdown()
        thread.join(timeout=5.0)


# ---------------------------------------------------------------------------
# Login helper (form-based, Playwright)
# ---------------------------------------------------------------------------


def login_as(
    page: object,
    base_url: str,
    *,
    username: str,
    password: str = "TestPassw0rd!",
    totp_code: str = "",
    next_path: str = "/search",
) -> None:
    """Web ログインフォーム経由でセッションを確立する。"""
    page.goto(f"{base_url}/login")  # type: ignore[attr-defined]
    page.fill("#username", username)  # type: ignore[attr-defined]
    page.fill("#password", password)  # type: ignore[attr-defined]
    if totp_code:
        page.fill("#totp", totp_code)  # type: ignore[attr-defined]
    # T19 DR Mi-1: f-string で JS にユーザ値を埋めると double-quote で
    # injection 可能。Playwright Locator.fill で安全に上書きする。
    page.locator('input[name="next"]').fill(next_path)  # type: ignore[attr-defined]
    page.click('button[type="submit"]')  # type: ignore[attr-defined]
    page.wait_for_load_state("networkidle")  # type: ignore[attr-defined]


__all__ = [
    "a11y_server",
    "axe_js",
    "login_as",
    "page",
    "playwright_browser",
]
