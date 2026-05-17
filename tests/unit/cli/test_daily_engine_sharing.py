"""T24-M: daily orchestrator が 1 度だけ engine を生成することの検証。

旧実装: 6 phase * (config load + create_app_engine) = 12 回の重い処理
新実装: 1 phase load + 1 engine 生成 + 6 phase 軽量 dispatch

参照: doc/output/56_t24m_engine_sharing.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from feature_locator import cli as cli_module
from feature_locator.cli import DAILY_PHASES, app


@pytest.fixture
def runner() -> CliRunner:
    """typer CliRunner。"""
    return CliRunner()


@pytest.fixture
def fake_config(tmp_path: Path) -> Path:
    """``config/default.yaml`` をコピーして target_roots を ``tmp_path`` の空ディレクトリにした YAML を返す。

    実際の scan は target_roots 内に何もファイルがないので I/O は最小限。
    """
    src = Path("config/default.yaml").resolve()
    body = yaml.safe_load(src.read_text(encoding="utf-8"))
    # 空の target_root を 1 つ用意 (config validation 通過のため)
    empty_root = tmp_path / "empty_root"
    empty_root.mkdir()
    body["scan"]["target_roots"] = [
        {"path": str(empty_root), "label": "empty", "backend": "local_fs"}
    ]
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(body), encoding="utf-8")
    return cfg_path


class TestDailyEngineSharing:
    """T24-M: daily 内で create_app_engine が 1 回しか呼ばれない。"""

    def test_daily_shared_engine_used_once(
        self,
        runner: CliRunner,
        fake_config: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``create_app_engine`` の呼出回数を計測し、shared engine 経路で 1 回だけになる。

        本テストは daily の monkeypatch を行わず、実際の cli ループに
        engine 共有判定 (``_daily_phase_runner is _default_daily_phase_runner``)
        を通させる。各 phase の Service.run_once() は内部で gateway 経由で
        engine.connect() を呼ぶが、create_app_engine は orchestrator が
        最初に 1 回呼ぶのみ。
        """
        call_count = {"n": 0}
        from feature_locator.db import connection as db_conn_mod

        original_create = db_conn_mod.create_app_engine

        def _counting_create(*args: Any, **kwargs: Any):  # type: ignore[no-untyped-def]
            call_count["n"] += 1
            return original_create(*args, **kwargs)

        # ``feature_locator.cli`` 内の ``_default_daily_phase_runner`` も
        # ``feature_locator.application.*`` 系も同じシンボルを参照するため、
        # 元 module に対して setattr する。
        monkeypatch.setattr(db_conn_mod, "create_app_engine", _counting_create)
        # application.scanner_service など、from-import で取り込まれる
        # 参照も差し替える (これらが各 service の run_once 内部で呼ばれる
        # 旧経路を完全に閉じる)。
        for mod_path in (
            "feature_locator.application.scanner_service",
            "feature_locator.application.converter_service",
            "feature_locator.application.extractor_service",
            "feature_locator.application.similarity_service",
            "feature_locator.application.wiki_service",
            "feature_locator.application.impact_service",
            "feature_locator.application.search.search_service",
            "feature_locator.application.admin.user_admin_service",
            "feature_locator.application.admin.auth_services",
            "feature_locator.application.acl_service",
            "feature_locator.api.app",
        ):
            import importlib

            mod = importlib.import_module(mod_path)
            if hasattr(mod, "create_app_engine"):
                monkeypatch.setattr(mod, "create_app_engine", _counting_create)

        db_file = tmp_path / "state" / "index.db"
        result = runner.invoke(
            app,
            [
                "daily",
                "--config",
                str(fake_config),
                "--db",
                str(db_file),
                "--continue-on-error",  # 部分失敗があっても全 phase 回す
            ],
        )

        # 「shared engine 経路」では create_app_engine の呼出が 1 回だけ。
        assert call_count["n"] == 1, (
            f"shared engine path should call create_app_engine exactly once, "
            f"got {call_count['n']}. exit_code={result.exit_code}, "
            f"stdout={result.stdout!r}, exception={result.exception!r}"
        )

    def test_daily_phase_runner_monkeypatch_path_still_works(
        self,
        runner: CliRunner,
        fake_config: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """旧テスト互換: ``_daily_phase_runner`` を patch すれば shared engine 経路は skip される。

        ``index`` phase は dict 返却が許容され、他 phase は run_id 等の属性を
        要求するため、SimpleNamespace で最小限を満たす fake を返す。
        """
        from types import SimpleNamespace

        called: list[str] = []

        def _fake(phase: str, *args: Any, **kwargs: Any) -> Any:  # type: ignore[no-untyped-def]
            called.append(phase)
            if phase == "index":
                return {"files_with_body": 0, "raw_fts_rows": 0, "delta": 0}
            # 他 phase は dataclass-like (_phase_result_to_dict が読む属性のみ)
            return SimpleNamespace(
                run_id=f"fake-{phase}",
                db_path="",
                output_dir="",
                wiki_dir="",
                added=0,
                modified=0,
                deleted=0,
                unchanged=0,
                converted=0,
                skipped=0,
                failed=0,
                files_processed=0,
                features_added=0,
                mentions_added=0,
                groups_created=0,
                cooccurrence_pairs=0,
                similarity_pairs=0,
                features_rendered=0,
                folders_rendered=0,
                indexes_rendered=0,
                errors=[],
                roots_scanned=(),
            )

        monkeypatch.setattr(cli_module, "_daily_phase_runner", _fake)
        result = runner.invoke(app, ["daily", "--config", str(fake_config)])
        assert result.exit_code == 0, result.stdout + (result.stderr or "")
        assert called == list(DAILY_PHASES)
