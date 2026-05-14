"""YAML 設定ファイル読込 (T06 Phase 1)。

Phase 1 Scanner が必要とする最小限のサブセットのみを読み込む:

- ``scan.target_roots``: 巡回対象 (path / label / backend)
- ``scan.include_extensions`` / ``scan.exclude_dirs`` / ``scan.old_archive_keywords``
- ``scan.network``: UNC タイムアウト等
- ``logging``: ログ設定

Phase 2 以降で他セクション (auth / acl / search / llm 等) を拡張予定。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class TargetRoot:
    """巡回対象ルート 1 件。

    Attributes:
        path: 絶対パスまたは UNC パス。
        label: 表示用ラベル (audit 系の絞り込みキー)。
        backend: ``local_fs`` または ``unc``。
    """

    path: str
    label: str
    backend: str


@dataclass(frozen=True)
class NetworkConfig:
    """UNC ネットワーク設定。"""

    auth_mode: str = "domain_integrated"
    timeout_seconds: int = 30
    retry_count: int = 3
    on_unreachable: str = "skip_and_log"
    circuit_breaker_threshold: int = 10


@dataclass(frozen=True)
class ScanConfig:
    """``scan`` セクション。"""

    target_roots: tuple[TargetRoot, ...]
    include_extensions: tuple[str, ...]
    exclude_dirs: tuple[str, ...]
    old_archive_keywords: tuple[str, ...] = field(default_factory=tuple)
    network: NetworkConfig = field(default_factory=NetworkConfig)


@dataclass(frozen=True)
class LoggingConfig:
    """``logging`` セクション。"""

    level: str = "INFO"
    format: str = "json"
    output_dir: str = "state/run_logs"
    retention_days: int = 3
    masking_enabled: bool = True


#: ``conversion`` セクションの既定値。
DEFAULT_CONVERSION_MAX_FILE_MB: int = 100
DEFAULT_CONVERSION_OUTPUT_ROOT: str = "state/raw/converted"


@dataclass(frozen=True)
class ConversionConfig:
    """``conversion`` セクション (T08 Phase 2)。

    Attributes:
        use_markitdown: ``True`` なら Office/PDF を markitdown で変換。
        max_file_mb: 変換上限サイズ (MB)。超過時は ``too_large`` でスキップ。
        on_error: ``record_and_skip`` (既定) または ``abort``。
        output_root: 変換済 ``.md`` の出力ルート (絶対 or 相対パス)。
    """

    use_markitdown: bool = True
    max_file_mb: int = DEFAULT_CONVERSION_MAX_FILE_MB
    on_error: str = "record_and_skip"
    output_root: str = DEFAULT_CONVERSION_OUTPUT_ROOT


@dataclass(frozen=True)
class Config:
    """設定ファイルのトップレベル構造。"""

    config_path: Path
    scan: ScanConfig
    logging: LoggingConfig
    conversion: ConversionConfig = field(default_factory=ConversionConfig)


def _coerce_target_roots(raw: list[dict[str, Any]] | None) -> tuple[TargetRoot, ...]:
    """target_roots の YAML 構造を ``TargetRoot`` に変換する。"""
    if not raw:
        return ()
    result: list[TargetRoot] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError(f"scan.target_roots[{idx}] is not a mapping")
        path = entry.get("path")
        if not path or not isinstance(path, str):
            raise ValueError(f"scan.target_roots[{idx}].path is required (string)")
        label = entry.get("label") or f"root-{idx}"
        backend = entry.get("backend") or "local_fs"
        if backend not in ("local_fs", "unc"):
            raise ValueError(
                f"scan.target_roots[{idx}].backend must be 'local_fs' or 'unc', got {backend!r}"
            )
        result.append(TargetRoot(path=path, label=str(label), backend=str(backend)))
    return tuple(result)


def _coerce_scan(raw: dict[str, Any] | None) -> ScanConfig:
    """``scan`` セクションを変換する。"""
    if raw is None:
        raise ValueError("config.scan section is required")
    if not isinstance(raw, dict):
        raise ValueError("config.scan must be a mapping")

    target_roots = _coerce_target_roots(raw.get("target_roots"))
    if not target_roots:
        raise ValueError("config.scan.target_roots must contain at least one entry")

    include_extensions = tuple(raw.get("include_extensions") or ())
    exclude_dirs = tuple(raw.get("exclude_dirs") or ())
    old_archive_keywords = tuple(raw.get("old_archive_keywords") or ())

    net_raw = raw.get("network") or {}
    if not isinstance(net_raw, dict):
        raise ValueError("config.scan.network must be a mapping")
    network = NetworkConfig(
        auth_mode=str(net_raw.get("auth_mode", "domain_integrated")),
        timeout_seconds=int(net_raw.get("timeout_seconds", 30)),
        retry_count=int(net_raw.get("retry_count", 3)),
        on_unreachable=str(net_raw.get("on_unreachable", "skip_and_log")),
        circuit_breaker_threshold=int(net_raw.get("circuit_breaker_threshold", 10)),
    )

    return ScanConfig(
        target_roots=target_roots,
        include_extensions=include_extensions,
        exclude_dirs=exclude_dirs,
        old_archive_keywords=old_archive_keywords,
        network=network,
    )


def _coerce_logging(raw: dict[str, Any] | None) -> LoggingConfig:
    """``logging`` セクションを変換する (省略可)。"""
    if raw is None:
        return LoggingConfig()
    if not isinstance(raw, dict):
        raise ValueError("config.logging must be a mapping")
    return LoggingConfig(
        level=str(raw.get("level", "INFO")),
        format=str(raw.get("format", "json")),
        output_dir=str(raw.get("output_dir", "state/run_logs")),
        retention_days=int(raw.get("retention_days", 3)),
        masking_enabled=bool(raw.get("masking_enabled", True)),
    )


_VALID_ON_ERROR: frozenset[str] = frozenset({"record_and_skip", "abort"})


def _coerce_conversion(raw: dict[str, Any] | None) -> ConversionConfig:
    """``conversion`` セクションを変換する (省略可)。

    Raises:
        ValueError: ``max_file_mb`` が 0 以下、または ``on_error`` が
            ``_VALID_ON_ERROR`` 以外の値の場合 (起動時 fail-fast)。
    """
    if raw is None:
        return ConversionConfig()
    if not isinstance(raw, dict):
        raise ValueError("config.conversion must be a mapping")

    on_error = str(raw.get("on_error", "record_and_skip"))
    if on_error not in _VALID_ON_ERROR:
        raise ValueError(
            f"config.conversion.on_error must be one of {sorted(_VALID_ON_ERROR)}, "
            f"got {on_error!r}"
        )

    # Major-5: max_file_mb は 0 以下を弾く (全件 too_large による誤運用防止)。
    max_file_mb = int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB))
    if max_file_mb <= 0:
        raise ValueError(
            f"config.conversion.max_file_mb must be > 0, got {max_file_mb}"
        )

    return ConversionConfig(
        use_markitdown=bool(raw.get("use_markitdown", True)),
        max_file_mb=max_file_mb,
        on_error=on_error,
        output_root=str(raw.get("output_root", DEFAULT_CONVERSION_OUTPUT_ROOT)),
    )


def load_config(path: Path) -> Config:
    """YAML 設定ファイルを読み込み、検証済 ``Config`` を返す。

    Args:
        path: 設定ファイルの絶対パス。

    Returns:
        検証済の ``Config`` インスタンス。

    Raises:
        FileNotFoundError: ファイルが存在しない。
        ValueError: スキーマが不正。
        yaml.YAMLError: YAML 構文エラー。
    """
    if not isinstance(path, Path):
        path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    if not path.is_file():
        raise ValueError(f"config path is not a file: {path}")

    with path.open("r", encoding="utf-8") as fp:
        raw = yaml.safe_load(fp)
    if not isinstance(raw, dict):
        raise ValueError(f"config root must be a mapping, got {type(raw).__name__}")

    return Config(
        config_path=path.resolve(),
        scan=_coerce_scan(raw.get("scan")),
        logging=_coerce_logging(raw.get("logging")),
        conversion=_coerce_conversion(raw.get("conversion")),
    )
