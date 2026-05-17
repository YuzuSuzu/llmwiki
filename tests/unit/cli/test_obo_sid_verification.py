"""OBO admin SID 実検証ロジック単体テスト (T24-O P2 #2)。

``cli._verify_caller_process_sid`` と
``cli._resolve_obo_requesting_sid`` の SID 突合動作を検証する。

検証マトリクス:

    | FL_ENV     | pywin32 | actual SID  | claimed | 期待挙動                           |
    |------------|---------|-------------|---------|-----------------------------------|
    | (unset)    | False   | -           | x       | WARN + 通過 (PoC fallback)         |
    | production | False   | -           | x       | _SearchFeatureAuthError (pywin32必須) |
    | (unset)    | True    | None        | x       | WARN + 通過 (取得失敗 dev fallback) |
    | production | True    | None        | x       | _SearchFeatureAuthError (fail-secure) |
    | (unset)    | True    | "S-X"       | "S-X"  | 通過 (一致)                         |
    | (unset)    | True    | "S-A"       | "S-B"  | _SearchFeatureAuthError (詐称検知) |
    | production | True    | "S-A"       | "S-B"  | _SearchFeatureAuthError (詐称検知) |
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from feature_locator.cli import (
    _resolve_obo_requesting_sid,
    _SearchFeatureAuthError,
    _verify_caller_process_sid,
    app,
)
from feature_locator.infrastructure.credential import process_token

# =============================================================================
# _verify_caller_process_sid 単体テスト (純粋ロジック)
# =============================================================================


@pytest.mark.noautouse_obo_sid
def test_pywin32_missing_dev_passes_with_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """dev (FL_ENV 未設定) + pywin32 不在 → WARN ログを出して通過。"""
    import logging

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)

    with caplog.at_level(logging.WARNING, logger="feature_locator.cli"):
        # 例外を投げないこと
        _verify_caller_process_sid(
            claimed_admin_sid="S-1-5-21-arbitrary",
            production=False,
        )
    assert any("pywin32 unavailable" in r.getMessage() for r in caplog.records)


@pytest.mark.noautouse_obo_sid
def test_pywin32_missing_production_rejects() -> None:
    """production + pywin32 不在 → fail-secure (例外)。"""
    import unittest.mock as mock

    with mock.patch.object(process_token, "_PYWIN32_AVAILABLE", False):
        with pytest.raises(_SearchFeatureAuthError, match="pywin32"):
            _verify_caller_process_sid(
                claimed_admin_sid="S-1-5-21-arbitrary",
                production=True,
            )


@pytest.mark.noautouse_obo_sid
def test_pywin32_available_actual_sid_none_dev_passes(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """dev + pywin32 利用可能 + SID 取得失敗 → WARN + 通過。"""
    import logging

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token,
        "get_current_process_sid",
        lambda: None,
    )

    with caplog.at_level(logging.WARNING, logger="feature_locator.cli"):
        _verify_caller_process_sid(
            claimed_admin_sid="S-1-5-21-x",
            production=False,
        )
    assert any(
        "failed to obtain caller process SID" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.noautouse_obo_sid
def test_pywin32_available_actual_sid_none_production_rejects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """production + SID 取得失敗 → fail-secure。"""
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token, "get_current_process_sid", lambda: None
    )

    with pytest.raises(
        _SearchFeatureAuthError, match="could not obtain caller process SID"
    ):
        _verify_caller_process_sid(
            claimed_admin_sid="S-1-5-21-x",
            production=True,
        )


@pytest.mark.noautouse_obo_sid
def test_actual_sid_matches_claimed_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """実 SID と claimed が一致 → 例外なし。"""
    sid = "S-1-5-21-AAAA-BBBB-CCCC-1234"
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token, "get_current_process_sid", lambda: sid
    )

    # production / dev 両方で通過すること (詐称ではないため)
    _verify_caller_process_sid(claimed_admin_sid=sid, production=False)
    _verify_caller_process_sid(claimed_admin_sid=sid, production=True)


@pytest.mark.noautouse_obo_sid
def test_actual_sid_mismatch_rejects_in_dev(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """dev でも実 SID 不一致 → fail-secure (詐称検知)。"""
    import logging

    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token,
        "get_current_process_sid",
        lambda: "S-1-5-21-ATTACKER-1001",
    )

    with caplog.at_level(logging.WARNING, logger="feature_locator.cli"):
        with pytest.raises(_SearchFeatureAuthError, match="does not match"):
            _verify_caller_process_sid(
                claimed_admin_sid="S-1-5-21-VICTIM-9999",
                production=False,
            )
    assert any("mismatch" in r.getMessage() for r in caplog.records)


@pytest.mark.noautouse_obo_sid
def test_actual_sid_mismatch_rejects_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """production でも実 SID 不一致 → fail-secure。"""
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token,
        "get_current_process_sid",
        lambda: "S-1-5-21-A",
    )

    with pytest.raises(_SearchFeatureAuthError, match="does not match"):
        _verify_caller_process_sid(
            claimed_admin_sid="S-1-5-21-B",
            production=True,
        )


# =============================================================================
# _resolve_obo_requesting_sid 統合 (production 強制 + pywin32 不在)
# =============================================================================


@pytest.mark.noautouse_obo_sid
def test_resolve_obo_in_production_without_pywin32_rejects(
    search_db: Path,
    bob_admin_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``FL_ENV=production`` + pywin32 不在 → admin SID 検証で例外。

    本番起動ガードが正しく ``_resolve_obo_requesting_sid`` 経路に
    届いていることを検証する (CLI ハンドラ呼び出し前のヘルパ層で
    fail-secure することで、DB アクセス前に拒否)。
    """
    monkeypatch.setenv("FL_ENV", "production")
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)

    with pytest.raises(_SearchFeatureAuthError, match="pywin32"):
        _resolve_obo_requesting_sid(
            target_username="alice",
            admin_sid=bob_admin_sid,
            db_path=search_db,
        )


@pytest.mark.noautouse_obo_sid
def test_resolve_obo_in_production_with_matching_sid_passes(
    search_db: Path,
    bob_admin_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """production + pywin32 ありで実 SID が claimed と一致 → 通過。"""
    monkeypatch.setenv("FL_ENV", "production")
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token, "get_current_process_sid", lambda: bob_admin_sid
    )

    resolution = _resolve_obo_requesting_sid(
        target_username="alice",
        admin_sid=bob_admin_sid,
        db_path=search_db,
    )
    assert resolution.admin_user_id > 0


@pytest.mark.noautouse_obo_sid
def test_resolve_obo_rejects_spoofed_admin_sid(
    search_db: Path,
    bob_admin_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dev でも詐称検知: 自己申告 bob だが実 SID は別人 → 拒否。"""
    monkeypatch.delenv("FL_ENV", raising=False)
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", True)
    monkeypatch.setattr(
        process_token,
        "get_current_process_sid",
        lambda: "S-1-5-21-ATTACKER-9999",
    )

    with pytest.raises(_SearchFeatureAuthError, match="does not match"):
        _resolve_obo_requesting_sid(
            target_username="alice",
            admin_sid=bob_admin_sid,
            db_path=search_db,
        )


# =============================================================================
# CLI 経由 E2E (production guard が exit 2 に変換される)
# =============================================================================


@pytest.mark.noautouse_obo_sid
def test_cli_obo_in_production_without_pywin32_exits_2(
    runner: CliRunner,
    search_db: Path,
    bob_admin_sid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``FL_ENV=production`` + pywin32 不在で search-feature --user は exit 2。"""
    monkeypatch.setattr(process_token, "_PYWIN32_AVAILABLE", False)

    result = runner.invoke(
        app,
        [
            "search-feature", "機能",
            "--user", "alice",
            "--admin-sid", bob_admin_sid,
            "--db", str(search_db),
        ],
        env={"FL_ENV": "production"},
    )
    assert result.exit_code == 2
    assert "pywin32" in result.stderr.lower()
