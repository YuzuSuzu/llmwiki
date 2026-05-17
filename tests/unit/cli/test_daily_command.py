"""``feature-locator daily`` オーケストレータコマンドのユニットテスト (T24-A)。

設計方針:
    - Application 層 service.run_once() の呼出しは ``_daily_phase_runner`` を
      monkeypatch で差し替えてシミュレートする (SQLite/FS から切り離した
      高速ユニットテスト)。
    - 出力 JSON (stable schema) と exit code を厳密検証する。
    - fail_fast の True/False 双方の挙動を検証する。
    - 例外発生時にトレースバックが stdout に漏れないこと (機密漏洩防止) を確認する。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from feature_locator import cli as cli_module
from feature_locator.cli import DAILY_PHASES, app

# -----------------------------------------------------------------------------
# Fake Report dataclasses (各 Application Service Report の最小代替)
# -----------------------------------------------------------------------------


@dataclass
class _FakeScan:
    run_id: str = "scan-001"
    db_path: str = "/tmp/index.db"
    added: int = 1
    modified: int = 2
    deleted: int = 0
    unchanged: int = 5
    errors: list[dict[str, str]] = field(default_factory=list)
    roots_scanned: list[str] = field(default_factory=lambda: ["/data/root"])


@dataclass
class _FakeConvert:
    run_id: str = "conv-001"
    converted: int = 3
    skipped: int = 0
    failed: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    output_dir: str = "/tmp/converted"


@dataclass
class _FakeExtract:
    run_id: str = "ext-001"
    files_processed: int = 4
    features_added: int = 7
    mentions_added: int = 12
    errors: list[dict[str, str]] = field(default_factory=list)


@dataclass
class _FakeSimilarity:
    run_id: str = "sim-001"
    groups_created: int = 2
    cooccurrence_pairs: int = 8
    similarity_pairs: int = 4
    errors: list[dict[str, str]] = field(default_factory=list)


@dataclass
class _FakeWiki:
    run_id: str = "wiki-001"
    wiki_dir: str = "/tmp/wiki"
    features_rendered: int = 7
    folders_rendered: int = 3
    indexes_rendered: int = 5
    errors: list[dict[str, str]] = field(default_factory=list)


def _default_fake_results() -> dict[str, Any]:
    """全 phase が成功する fake Report 群。"""
    return {
        "scan": _FakeScan(),
        "convert": _FakeConvert(),
        "index": {"files_with_body": 9, "raw_fts_rows": 9, "delta": 0},
        "extract": _FakeExtract(),
        "similarity": _FakeSimilarity(),
        "update-wiki": _FakeWiki(),
    }


@pytest.fixture
def runner() -> CliRunner:
    """Typer CliRunner。

    Note:
        新しい ``typer.testing.CliRunner`` は ``mix_stderr`` を受け付けない。
        既定で stdout/stderr は分離されている (``result.stdout`` / ``result.stderr``)。
    """
    return CliRunner()


@pytest.fixture
def fake_config(tmp_path: Path) -> Path:
    """daily が読まないが Typer 引数として実在パスを要求するため空ファイルを作る。"""
    cfg = tmp_path / "config.yaml"
    cfg.write_text("# fake config (daily monkeypatch では参照しない)\n", encoding="utf-8")
    return cfg


def _install_phase_runner(
    monkeypatch: pytest.MonkeyPatch, results: dict[str, Any]
) -> list[str]:
    """``_daily_phase_runner`` を fake 結果を返す関数で差し替える。

    Returns:
        実際に呼ばれた phase 名のリスト (呼出し順)。
    """
    called: list[str] = []

    def _fake_runner(
        phase: str,
        cfg_path: Path,
        *,
        db_path: Path | None,
        wiki_dir: Path | None,
    ) -> Any:
        called.append(phase)
        if phase not in results:
            raise AssertionError(f"unexpected phase: {phase}")
        value = results[phase]
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(cli_module, "_daily_phase_runner", _fake_runner)
    return called


# -----------------------------------------------------------------------------
# Happy path
# -----------------------------------------------------------------------------


class TestDailyHappyPath:
    """全 phase 成功時の挙動。"""

    def test_runs_all_phases_in_order(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``scan → convert → index → extract → similarity → update-wiki`` 順で呼ばれる。"""
        called = _install_phase_runner(monkeypatch, _default_fake_results())
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 0, result.stdout + (result.stderr or "")
        assert called == list(DAILY_PHASES)

    def test_outputs_aggregate_json_with_all_fields(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """top-level JSON が安定スキーマ (run_id/ok/phases/...) を持つ。"""
        _install_phase_runner(monkeypatch, _default_fake_results())
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 0
        # 最終行が JSON 集約結果。
        last_line = result.stdout.strip().splitlines()[-1]
        summary = json.loads(last_line)
        for key in (
            "run_id",
            "started_at",
            "finished_at",
            "elapsed_sec",
            "fail_fast",
            "ok",
            "phases",
        ):
            assert key in summary, f"missing key: {key}"
        assert summary["run_id"].startswith("daily-")
        assert summary["fail_fast"] is True
        assert summary["ok"] is True
        assert isinstance(summary["phases"], list)
        assert [p["name"] for p in summary["phases"]] == list(DAILY_PHASES)
        for phase_record in summary["phases"]:
            assert phase_record["ok"] is True
            assert phase_record["error"] is None
            assert isinstance(phase_record["elapsed_sec"], (int, float))
            assert isinstance(phase_record["result"], dict)

    def test_scan_phase_result_mirrors_scan_subcommand_schema(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """scan phase の result が ``scan`` 単独サブコマンドと同じ schema を出す。"""
        _install_phase_runner(monkeypatch, _default_fake_results())
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        scan_result = next(p["result"] for p in summary["phases"] if p["name"] == "scan")
        assert set(scan_result.keys()) >= {
            "run_id",
            "db_path",
            "added",
            "modified",
            "deleted",
            "unchanged",
            "errors",
            "roots_scanned",
        }


# -----------------------------------------------------------------------------
# Fail-fast 挙動
# -----------------------------------------------------------------------------


class TestDailyFailFast:
    """fail_fast=True (既定) で最初の失敗 phase 後に中断する。"""

    def test_stops_on_phase_exception_when_fail_fast(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """convert で例外発生 → index 以降は呼ばれず exit 1。"""
        results = _default_fake_results()
        results["convert"] = RuntimeError("converter blew up")
        called = _install_phase_runner(monkeypatch, results)
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 1
        assert called == ["scan", "convert"]
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        assert summary["ok"] is False
        convert_record = next(
            p for p in summary["phases"] if p["name"] == "convert"
        )
        assert convert_record["ok"] is False
        assert convert_record["error"] is not None
        assert convert_record["error"]["type"] == "RuntimeError"
        assert "converter blew up" in convert_record["error"]["message"]

    def test_stops_on_partial_errors_when_fail_fast(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """scan が errors を持つ → convert 以降は呼ばれず exit 1。"""
        results = _default_fake_results()
        results["scan"] = _FakeScan(
            errors=[{"path": "x", "error": "io"}], added=0, modified=0, deleted=0
        )
        called = _install_phase_runner(monkeypatch, results)
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 1
        assert called == ["scan"]
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        assert summary["ok"] is False
        assert summary["phases"][0]["ok"] is False
        # errors はカウントだけ出す (詳細は echo しない設計)
        assert summary["phases"][0]["result"]["errors"] == 1

    def test_index_delta_nonzero_is_failure(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """index phase の delta != 0 は失敗扱い (raw_fts 不整合)。"""
        results = _default_fake_results()
        results["index"] = {"files_with_body": 10, "raw_fts_rows": 9, "delta": -1}
        called = _install_phase_runner(monkeypatch, results)
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 1
        assert called == ["scan", "convert", "index"]
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        index_record = next(p for p in summary["phases"] if p["name"] == "index")
        assert index_record["ok"] is False
        assert index_record["result"]["delta"] == -1


# -----------------------------------------------------------------------------
# Continue-on-error 挙動
# -----------------------------------------------------------------------------


class TestDailyContinueOnError:
    """``--continue-on-error`` で全 phase を最後まで実行する。"""

    def test_continues_through_failure_when_disabled(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """convert で例外発生でも index/extract/similarity/update-wiki まで実行。"""
        results = _default_fake_results()
        results["convert"] = RuntimeError("converter blew up")
        called = _install_phase_runner(monkeypatch, results)
        result = runner.invoke(
            app,
            ["daily", "--config", str(fake_config), "--continue-on-error"],
        )
        assert result.exit_code == 1, result.stdout + (result.stderr or "")
        # 全 phase 実行されている
        assert called == list(DAILY_PHASES)
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        assert summary["fail_fast"] is False
        assert summary["ok"] is False
        # convert だけ失敗、他は ok
        for phase_record in summary["phases"]:
            if phase_record["name"] == "convert":
                assert phase_record["ok"] is False
            else:
                assert phase_record["ok"] is True, phase_record


# -----------------------------------------------------------------------------
# 機密漏洩防止
# -----------------------------------------------------------------------------


class TestDailySecurity:
    """機密漏洩防止: stdout JSON にトレースバックを出さない。"""

    def test_traceback_not_in_stdout(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """例外発生時、stdout JSON には type/message のみで Python トレースバックを含めない。"""
        results = _default_fake_results()
        results["extract"] = ValueError("secret-token=ABCDEF should never leak")
        _install_phase_runner(monkeypatch, results)
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 1
        # stdout の最終行 (JSON) に "Traceback" 文字列が無いこと。
        last_line = result.stdout.strip().splitlines()[-1]
        assert "Traceback" not in last_line
        # error.message は dict 文字列に格納されているのでメッセージ自体は出る
        # (これは "details が見えること" を担保するため意図的)。
        summary = json.loads(last_line)
        extract_record = next(p for p in summary["phases"] if p["name"] == "extract")
        assert extract_record["error"]["type"] == "ValueError"
        assert "secret-token=ABCDEF" in extract_record["error"]["message"]


# -----------------------------------------------------------------------------
# _daily_phase_runner / _phase_result_to_dict / _phase_has_errors の単体テスト
# -----------------------------------------------------------------------------


class TestPhaseHelpers:
    """internal helper の境界ケース。"""

    def test_phase_result_to_dict_rejects_unknown_phase(self) -> None:
        """未知 phase は ``ValueError`` を上げる。"""
        with pytest.raises(ValueError, match="unknown daily phase"):
            cli_module._phase_result_to_dict("bogus", _FakeScan())

    def test_phase_runner_rejects_unknown_phase(self, tmp_path: Path) -> None:
        """未知 phase dispatcher も ``ValueError``。"""
        with pytest.raises(ValueError, match="unknown daily phase"):
            cli_module._daily_phase_runner(
                "bogus", tmp_path / "cfg.yaml", db_path=None, wiki_dir=None
            )

    def test_phase_has_errors_returns_false_for_empty_errors(self) -> None:
        """``errors`` 空のレポートは ok 扱い。"""
        assert cli_module._phase_has_errors("scan", _FakeScan()) is False

    def test_phase_has_errors_returns_true_for_nonempty_errors(self) -> None:
        """``errors`` 非空は失敗扱い。"""
        rep = _FakeScan(errors=[{"path": "x", "error": "io"}])
        assert cli_module._phase_has_errors("scan", rep) is True

    def test_phase_has_errors_index_delta_zero_is_ok(self) -> None:
        """index は delta=0 で ok。"""
        assert (
            cli_module._phase_has_errors(
                "index", {"files_with_body": 5, "raw_fts_rows": 5, "delta": 0}
            )
            is False
        )

    def test_phase_has_errors_index_malformed_is_failure(self) -> None:
        """index の戻り値が想定外型 (リスト等) なら安全側で失敗扱い。"""
        assert cli_module._phase_has_errors("index", ["bad"]) is True

    def test_daily_phases_constant_is_immutable_tuple(self) -> None:
        """phase 列は不変 tuple で公開されている (順序固定の文書化)。"""
        assert isinstance(DAILY_PHASES, tuple)
        assert DAILY_PHASES == (
            "scan",
            "convert",
            "index",
            "extract",
            "similarity",
            "update-wiki",
        )

    def test_run_id_format(self) -> None:
        """``daily-<uuid12>`` 形式 (英数 12 文字)。"""
        rid = cli_module._daily_run_id()
        assert rid.startswith("daily-")
        suffix = rid.split("-", 1)[1]
        assert len(suffix) == 12
        assert all(c in "0123456789abcdef" for c in suffix)


# -----------------------------------------------------------------------------
# Round 2 追加: config pre-validation / continue-on-error 複合 / timestamp 形式
# -----------------------------------------------------------------------------


class TestDailyConfigValidation:
    """``--config`` の事前パス検証 (Round 2 追加)。"""

    def test_missing_config_exits_with_code_2(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """存在しない config パスは phase 実行前に exit 2 で停止する。"""
        called = _install_phase_runner(monkeypatch, _default_fake_results())
        missing = tmp_path / "no_such_config.yaml"
        result = runner.invoke(app, ["daily", "--config", str(missing)])
        assert result.exit_code == 2
        # phase は 1 つも呼ばれていない (早期検証)
        assert called == []
        # エラーは stderr に出す (stdout は機械可読 JSON のみ)
        combined = (result.stderr or "") + result.stdout
        assert "config file not found" in combined

    def test_config_pointing_to_directory_exits_with_code_2(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``--config`` がディレクトリでも exit 2 (is_file=False)。"""
        called = _install_phase_runner(monkeypatch, _default_fake_results())
        a_dir = tmp_path / "subdir"
        a_dir.mkdir()
        result = runner.invoke(app, ["daily", "--config", str(a_dir)])
        assert result.exit_code == 2
        assert called == []


class TestDailyContinueOnErrorAggregation:
    """``--continue-on-error`` で **複数失敗** があっても exit 1 & summary 完備。"""

    def test_multiple_failures_aggregated(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """convert 例外 + index delta 不整合 + extract errors 非空 でも全 phase 実行。"""
        results = _default_fake_results()
        results["convert"] = RuntimeError("conv boom")
        results["index"] = {"files_with_body": 5, "raw_fts_rows": 4, "delta": -1}
        results["extract"] = _FakeExtract(
            errors=[{"path": "/tmp/x.md", "error": "parse"}]
        )
        called = _install_phase_runner(monkeypatch, results)
        result = runner.invoke(
            app,
            ["daily", "--config", str(fake_config), "--continue-on-error"],
        )
        assert result.exit_code == 1
        # 全 6 phase 実行されている
        assert called == list(DAILY_PHASES)
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        assert summary["fail_fast"] is False
        assert summary["ok"] is False
        names_to_ok = {p["name"]: p["ok"] for p in summary["phases"]}
        assert names_to_ok["scan"] is True
        assert names_to_ok["convert"] is False
        assert names_to_ok["index"] is False
        assert names_to_ok["extract"] is False
        assert names_to_ok["similarity"] is True
        assert names_to_ok["update-wiki"] is True


class TestDailyHelpText:
    """``--help`` テキストの回帰検出 (Round 3 追加)。

    Public CLI 契約として ``--fail-fast/--continue-on-error`` と ``--db``
    ``--wiki-dir`` がヘルプに掲載されていることを保証する。
    """

    def test_help_lists_orchestrator_options(self, runner: CliRunner) -> None:
        """``daily --help`` に主要オプションが現れる。"""
        result = runner.invoke(app, ["daily", "--help"])
        assert result.exit_code == 0
        # Typer 出力の壊れ防止のため、複数キーワードを部分一致で確認。
        help_text = result.stdout
        assert "--config" in help_text
        assert "--fail-fast" in help_text or "--continue-on-error" in help_text
        # --db / --wiki-dir は Round 2 追加のサブパス上書き
        assert "--db" in help_text
        assert "--wiki-dir" in help_text


class TestDailyTimestampFormat:
    """started_at / finished_at の ISO 8601 + tz 形式 (Round 2 追加)。"""

    def test_timestamps_are_iso8601_with_tz(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """started_at / finished_at は ``+00:00`` を含む ISO 8601 文字列。"""
        from datetime import datetime

        _install_phase_runner(monkeypatch, _default_fake_results())
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 0
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        # +00:00 を含むこと (UTC)
        assert "+00:00" in summary["started_at"]
        assert "+00:00" in summary["finished_at"]
        # datetime.fromisoformat が成功すること (parse-back safety)
        parsed_start = datetime.fromisoformat(summary["started_at"])
        parsed_end = datetime.fromisoformat(summary["finished_at"])
        assert parsed_end >= parsed_start
        # elapsed_sec は >= 0
        assert summary["elapsed_sec"] >= 0
