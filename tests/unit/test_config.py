"""``feature_locator.config`` の単体テスト (H-2 / T17)。

``LlmConfig`` の ``min_response_latency_sec`` が YAML / 環境変数の
優先順位で正しく反映されることを検証する。AskService timing padding
の本番校正パスを保証する。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.config import (
    DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC,
    LLM_MIN_RESPONSE_LATENCY_ENV,
    LlmConfig,
    load_config,
)

_BASE_SCAN_YAML = """
scan:
  target_roots:
    - path: C:/tmp/repo
      label: repo
      backend: local_fs
  include_extensions: [".md"]
  exclude_dirs: ["node_modules"]
"""


def _write_yaml(tmp_path: Path, body: str) -> Path:
    """テスト用 YAML を ``tmp_path`` 配下に書き出す。"""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(body, encoding="utf-8")
    return cfg_path


class TestLlmConfigDefaults:
    """``LlmConfig`` の既定値。"""

    def test_min_response_latency_default(self) -> None:
        """dataclass default は ``DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC``。"""
        assert LlmConfig().min_response_latency_sec == pytest.approx(
            DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC
        )

    def test_default_is_positive(self) -> None:
        """0 より大きいこと (NFR-S-17 タイミング padding 有効)。"""
        assert DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC > 0


class TestLlmConfigYamlOverride:
    """YAML 値が default を上書きすること。"""

    def test_yaml_value_is_used(self, tmp_path: Path) -> None:
        cfg_path = _write_yaml(
            tmp_path,
            _BASE_SCAN_YAML + "\nllm:\n  mode: external\n  min_response_latency_sec: 0.5\n",
        )
        cfg = load_config(cfg_path)
        assert cfg.llm.min_response_latency_sec == pytest.approx(0.5)

    def test_yaml_zero_is_allowed(self, tmp_path: Path) -> None:
        """テスト用に 0 (padding 無効) も受け付ける。"""
        cfg_path = _write_yaml(
            tmp_path,
            _BASE_SCAN_YAML + "\nllm:\n  mode: external\n  min_response_latency_sec: 0\n",
        )
        cfg = load_config(cfg_path)
        assert cfg.llm.min_response_latency_sec == pytest.approx(0.0)

    def test_yaml_negative_is_rejected(self, tmp_path: Path) -> None:
        cfg_path = _write_yaml(
            tmp_path,
            _BASE_SCAN_YAML + "\nllm:\n  mode: external\n  min_response_latency_sec: -1\n",
        )
        with pytest.raises(ValueError, match="min_response_latency_sec"):
            load_config(cfg_path)


class TestLlmConfigEnvOverride:
    """環境変数 ``FL_LLM_MIN_RESPONSE_LATENCY_SEC`` が最優先。"""

    def test_env_overrides_yaml(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        cfg_path = _write_yaml(
            tmp_path,
            _BASE_SCAN_YAML + "\nllm:\n  mode: external\n  min_response_latency_sec: 0.5\n",
        )
        monkeypatch.setenv(LLM_MIN_RESPONSE_LATENCY_ENV, "1.25")
        cfg = load_config(cfg_path)
        assert cfg.llm.min_response_latency_sec == pytest.approx(1.25)

    def test_env_overrides_default_when_no_yaml(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg_path = _write_yaml(tmp_path, _BASE_SCAN_YAML)
        monkeypatch.setenv(LLM_MIN_RESPONSE_LATENCY_ENV, "0.75")
        cfg = load_config(cfg_path)
        assert cfg.llm.min_response_latency_sec == pytest.approx(0.75)

    def test_env_invalid_raises(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        cfg_path = _write_yaml(tmp_path, _BASE_SCAN_YAML)
        monkeypatch.setenv(LLM_MIN_RESPONSE_LATENCY_ENV, "not-a-float")
        with pytest.raises(ValueError, match=LLM_MIN_RESPONSE_LATENCY_ENV):
            load_config(cfg_path)

    def test_env_empty_falls_back_to_yaml(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg_path = _write_yaml(
            tmp_path,
            _BASE_SCAN_YAML + "\nllm:\n  mode: external\n  min_response_latency_sec: 0.4\n",
        )
        monkeypatch.setenv(LLM_MIN_RESPONSE_LATENCY_ENV, "")
        cfg = load_config(cfg_path)
        assert cfg.llm.min_response_latency_sec == pytest.approx(0.4)
