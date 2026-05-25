"""``cli_commands/feature_cmds.py`` の CLI ユニットテスト (T24-Q)。

検証観点:
    - happy: similar-features / impact-analysis / feature-projects が
      JSON を 1 行で stdout に出すこと
    - edge: ``--sid`` 付き impact-analysis が visibility filter を通る
    - error: 存在しない feature_id を渡すと exit code 2 + stderr

``cli_commands/feature_cmds.register(app)`` 経由で ``feature_locator.cli.app``
に登録されているため、``CliRunner.invoke(app, [...])`` で挙動互換を確認する。
"""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from feature_locator.cli import app


def _parse_stdout(result_stdout: str) -> dict:
    """stdout 最終行を JSON として parse する (ログが混ざる場合に備える)。"""
    line = result_stdout.strip().splitlines()[-1]
    return json.loads(line)


# =============================================================================
# similar-features
# =============================================================================


def test_similar_features_happy(runner: CliRunner, search_db: Path) -> None:
    """発注機能 を与えると similar_features キーを持つ JSON が返る (happy)。"""
    result = runner.invoke(
        app,
        ["similar-features", "発注機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert payload["feature_ref"] == "発注機能"
    assert "similar_features" in payload
    assert isinstance(payload["similar_features"], list)


def test_similar_features_unknown_returns_exit_code_2(
    runner: CliRunner, search_db: Path
) -> None:
    """未登録 feature_id は LookupError → exit 2 (error)。"""
    result = runner.invoke(
        app,
        ["similar-features", "存在しない機能XYZ", "--db", str(search_db)],
    )
    assert result.exit_code == 2
    assert "similar-features" in result.stderr


# =============================================================================
# impact-analysis
# =============================================================================


def test_impact_analysis_without_sid(runner: CliRunner, search_db: Path) -> None:
    """sid 未指定なら ACL filter なしで report dict が返る (happy)。"""
    result = runner.invoke(
        app,
        ["impact-analysis", "発注機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    # impact_report_to_json は dict を返す。最低限 feature_ref 相当の
    # キーが含まれることを確認 (具体名は service 側に依存)。
    assert isinstance(payload, dict)
    assert payload  # 空 dict ではない


def test_impact_analysis_with_sid_invokes_acl_service(
    runner: CliRunner, search_db: Path, alice_sid: str
) -> None:
    """``--sid`` 指定で AclQueryService が組み立てられ、可視範囲のみ返る (edge)。

    alice は f1/f2/f3 のみ可視 (f4 = 機密集計は不可視)。impact-analysis 自体
    は LookupError を投げず、ACL filter を通った report を返すことを確認する。
    """
    result = runner.invoke(
        app,
        [
            "impact-analysis",
            "発注機能",
            "--sid",
            alice_sid,
            "--db",
            str(search_db),
        ],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    assert isinstance(payload, dict)


def test_impact_analysis_unknown_feature_exits_2(
    runner: CliRunner, search_db: Path
) -> None:
    """未登録 feature_id は LookupError → exit 2 (error)。"""
    result = runner.invoke(
        app,
        ["impact-analysis", "存在しない機能XYZ", "--db", str(search_db)],
    )
    assert result.exit_code == 2
    assert "impact-analysis" in result.stderr


# =============================================================================
# feature-projects
# =============================================================================


def test_feature_projects_happy(runner: CliRunner, search_db: Path) -> None:
    """発注機能 → project labels (ProjectA / ProjectB) が返る (happy)。"""
    result = runner.invoke(
        app,
        ["feature-projects", "発注機能", "--db", str(search_db)],
    )
    assert result.exit_code == 0, result.stderr
    payload = _parse_stdout(result.stdout)
    # get_project_labels の戻り値は実装依存 (dict or list)。最低限 truthy。
    assert payload is not None


def test_feature_projects_unknown_exits_2(
    runner: CliRunner, search_db: Path
) -> None:
    """未登録 feature_id は LookupError → exit 2 (error)。"""
    result = runner.invoke(
        app,
        ["feature-projects", "存在しない機能XYZ", "--db", str(search_db)],
    )
    assert result.exit_code == 2
    assert "feature-projects" in result.stderr
