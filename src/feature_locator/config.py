"""YAML 設定ファイル読込 (T06 Phase 1)。

Phase 1 Scanner が必要とする最小限のサブセットのみを読み込む:

- ``scan.target_roots``: 巡回対象 (path / label / backend)
- ``scan.include_extensions`` / ``scan.exclude_dirs`` / ``scan.old_archive_keywords``
- ``scan.network``: UNC タイムアウト等
- ``logging``: ログ設定

Phase 2 以降で他セクション (auth / acl / search / llm 等) を拡張予定。
"""

from __future__ import annotations

import os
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


#: ``llm`` セクションの既定値 (T14 Phase 8)。
DEFAULT_LLM_TIMEOUT_SEC: int = 30
DEFAULT_LLM_MAX_SEARCH_CONTEXT: int = 20
DEFAULT_LLM_DEPLOYMENT: str = "gpt-4o"
DEFAULT_LLM_API_KEY_ENV: str = "FL_AZURE_OPENAI_API_KEY"
#: T24-BY: OpenAI 公式 API (api.openai.com) 用デフォルト。
DEFAULT_OPENAI_API_KEY_ENV: str = "FL_OPENAI_API_KEY"
DEFAULT_OPENAI_MODEL: str = "gpt-4o-mini"
#: タイミング攻撃対策の最小応答時間 (秒、NFR-S-17 / R2-M-2 / H-2)。
DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC: float = 0.2
#: ``min_response_latency_sec`` の環境変数オーバーライド名 (H-2)。
LLM_MIN_RESPONSE_LATENCY_ENV: str = "FL_LLM_MIN_RESPONSE_LATENCY_SEC"


@dataclass(frozen=True)
class LlmConfig:
    """``llm`` セクション (FR-11 / FR-22)。

    Attributes:
        mode: ``external`` (既定) / ``embedded`` / ``none`` / ``codex_cli`` /
            ``openai_api`` (T24-BY)。
        azure_endpoint: 明示指定の Azure OpenAI endpoint。
            None なら ``FL_AZURE_OPENAI_ENDPOINT`` 環境変数を参照。
        azure_api_key_env: API キーの環境変数名 (既定 ``FL_AZURE_OPENAI_API_KEY``)。
        azure_deployment: deployment 名 (既定 ``gpt-4o``)。
        openai_api_key_env: T24-BY: OpenAI 公式 API key 環境変数名
            (既定 ``FL_OPENAI_API_KEY``)。``mode=openai_api`` で必須。
        openai_model: T24-BY: OpenAI モデル名 (既定 ``gpt-4o-mini``)。
        timeout_sec: LLM 呼出タイムアウト秒。
        max_search_context: LLM に送る top-N 件数 (token 上限管理)。
        min_response_latency_sec: NFR-S-17 サイドチャネル対策の最小応答時間 (秒)。
            ``AskService`` のタイミング padding に利用 (H-2)。環境変数
            ``FL_LLM_MIN_RESPONSE_LATENCY_SEC`` で本番校正可能。
    """

    mode: str = "external"
    azure_endpoint: str | None = None
    azure_api_key_env: str = DEFAULT_LLM_API_KEY_ENV
    azure_deployment: str = DEFAULT_LLM_DEPLOYMENT
    openai_api_key_env: str = DEFAULT_OPENAI_API_KEY_ENV
    openai_model: str = DEFAULT_OPENAI_MODEL
    timeout_sec: int = DEFAULT_LLM_TIMEOUT_SEC
    max_search_context: int = DEFAULT_LLM_MAX_SEARCH_CONTEXT
    min_response_latency_sec: float = DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC


@dataclass(frozen=True)
class AuthConfig:
    """``auth`` セクション (T24-AA / T24-AG)。

    Attributes:
        totp_required: admin ユーザに対する TOTP 検証を要求するか。
            既定 ``False`` = 開発・PoC では admin も password のみで通る。
            production では ``true`` を強く推奨する (NFR-S-04 / 2FA 要件)。
        acl_enforce: NTFS ACL ベースの可視性 filter を強制するか (T24-AG)。
            既定 ``False`` = ``file_acls`` テーブルを参照せず全件可視扱い。
            ``acl-sync`` 未実行の開発機で「賢者」等の検索を成立させるための
            緩和設定。``true`` で本来の SID ベース ACL filter (NFR-S-04 /
            可視性ガード)。production では ``true`` を強く推奨。
    """

    totp_required: bool = False
    acl_enforce: bool = False


@dataclass(frozen=True)
class SafetyConfig:
    """``safety`` セクション (T24-BW-1)。

    LLM 外部送信の kill-switch + 関連セーフティ設定。

    Attributes:
        external_send_disabled: ``True`` で codex_cli / openai_api / embedded
            mode の外部 LLM 呼出を **runtime で完全ブロック** する (NFR-S-02
            強化)。インシデント対応時に config 1 行で egress を即時停止可能。
            既定 ``False`` (通常運用)。``True`` 時は audit_log に
            ``status='kill_switch'`` で記録されてユーザには
            ``not_available`` 応答が返る。
    """

    external_send_disabled: bool = False


@dataclass(frozen=True)
class Config:
    """設定ファイルのトップレベル構造。"""

    config_path: Path
    scan: ScanConfig
    logging: LoggingConfig
    conversion: ConversionConfig = field(default_factory=ConversionConfig)
    llm: LlmConfig = field(default_factory=LlmConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)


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
            f"config.conversion.on_error must be one of {sorted(_VALID_ON_ERROR)}, got {on_error!r}"
        )

    # Major-5: max_file_mb は 0 以下を弾く (全件 too_large による誤運用防止)。
    max_file_mb = int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB))
    if max_file_mb <= 0:
        raise ValueError(f"config.conversion.max_file_mb must be > 0, got {max_file_mb}")

    return ConversionConfig(
        use_markitdown=bool(raw.get("use_markitdown", True)),
        max_file_mb=max_file_mb,
        on_error=on_error,
        output_root=str(raw.get("output_root", DEFAULT_CONVERSION_OUTPUT_ROOT)),
    )


_VALID_LLM_MODES: frozenset[str] = frozenset(
    {"external", "embedded", "codex_cli", "openai_api", "none"}
)


def _coerce_llm(raw: dict[str, Any] | None) -> LlmConfig:
    """``llm`` セクションを変換する (省略可、T14 Phase 8)。

    Raises:
        ValueError: ``mode`` が ``_VALID_LLM_MODES`` 以外、または
            ``timeout_sec`` / ``max_search_context`` が 0 以下のとき。
    """
    if raw is None:
        # H-2: llm セクション省略時でも env オーバーライドを受け付ける。
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("config.llm must be a mapping")

    mode = str(raw.get("mode", "external"))
    if mode not in _VALID_LLM_MODES:
        raise ValueError(f"config.llm.mode must be one of {sorted(_VALID_LLM_MODES)}, got {mode!r}")
    timeout_sec = int(raw.get("timeout_sec", DEFAULT_LLM_TIMEOUT_SEC))
    if timeout_sec <= 0:
        raise ValueError(f"config.llm.timeout_sec must be > 0, got {timeout_sec}")
    max_ctx = int(raw.get("max_search_context", DEFAULT_LLM_MAX_SEARCH_CONTEXT))
    if max_ctx <= 0:
        raise ValueError(f"config.llm.max_search_context must be > 0, got {max_ctx}")
    endpoint = raw.get("azure_endpoint") or raw.get("endpoint") or None
    if endpoint is not None and not isinstance(endpoint, str):
        raise ValueError("config.llm.azure_endpoint must be a string")
    api_key_env = str(raw.get("api_key_env", DEFAULT_LLM_API_KEY_ENV))
    deployment = str(raw.get("deployment", DEFAULT_LLM_DEPLOYMENT))
    # T24-BY: OpenAI 公式 API 設定 (optional)
    openai_api_key_env = str(
        raw.get("openai_api_key_env", DEFAULT_OPENAI_API_KEY_ENV)
    )
    openai_model = str(raw.get("openai_model", DEFAULT_OPENAI_MODEL))
    # H-2: min_response_latency_sec の優先順位
    #   1. 環境変数 FL_LLM_MIN_RESPONSE_LATENCY_SEC
    #   2. YAML config.llm.min_response_latency_sec
    #   3. DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC (0.2)
    raw_latency: Any = raw.get("min_response_latency_sec", DEFAULT_LLM_MIN_RESPONSE_LATENCY_SEC)
    env_latency_raw = os.environ.get(LLM_MIN_RESPONSE_LATENCY_ENV)
    if env_latency_raw is not None and env_latency_raw.strip() != "":
        try:
            raw_latency = float(env_latency_raw)
        except ValueError as exc:
            raise ValueError(
                f"{LLM_MIN_RESPONSE_LATENCY_ENV} must be a float, got {env_latency_raw!r}"
            ) from exc
    try:
        min_latency = float(raw_latency)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"config.llm.min_response_latency_sec must be a float, got {raw_latency!r}"
        ) from exc
    if min_latency < 0:
        raise ValueError(f"config.llm.min_response_latency_sec must be >= 0, got {min_latency}")
    return LlmConfig(
        mode=mode,
        azure_endpoint=endpoint,
        azure_api_key_env=api_key_env,
        azure_deployment=deployment,
        openai_api_key_env=openai_api_key_env,
        openai_model=openai_model,
        timeout_sec=timeout_sec,
        max_search_context=max_ctx,
        min_response_latency_sec=min_latency,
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
        llm=_coerce_llm(raw.get("llm")),
        auth=_coerce_auth(raw.get("auth")),
        safety=_coerce_safety(raw.get("safety")),
    )


def _coerce_safety(raw: dict[str, Any] | None) -> SafetyConfig:
    """``safety`` セクションを変換する (T24-BW-1、省略可)。

    環境変数オーバーライド: ``FL_LLM_EXTERNAL_SEND_DISABLED=true`` で
    config.yaml を編集せず runtime で kill-switch を有効化可能 (緊急対応用)。
    """
    env_kill = os.environ.get("FL_LLM_EXTERNAL_SEND_DISABLED", "").strip().lower()
    env_killed = env_kill in ("1", "true", "yes", "on")
    if raw is None:
        return SafetyConfig(external_send_disabled=env_killed)
    if not isinstance(raw, dict):
        raise ValueError("config.safety must be a mapping")
    yaml_killed = raw.get("external_send_disabled", False)
    if not isinstance(yaml_killed, bool):
        raise ValueError(
            "config.safety.external_send_disabled must be bool, got "
            f"{type(yaml_killed).__name__}"
        )
    # 環境変数で true ならそれが最優先 (緊急時の上書き)
    return SafetyConfig(external_send_disabled=env_killed or yaml_killed)


def _coerce_auth(raw: dict[str, Any] | None) -> AuthConfig:
    """``auth`` セクションを変換する (T24-AA、省略可)。

    Raises:
        ValueError: ``totp_required`` が bool 以外。
    """
    if raw is None:
        return AuthConfig()
    if not isinstance(raw, dict):
        raise ValueError("config.auth must be a mapping")
    totp_required = raw.get("totp_required", False)
    if not isinstance(totp_required, bool):
        raise ValueError(
            f"config.auth.totp_required must be bool, got {type(totp_required).__name__}"
        )
    acl_enforce = raw.get("acl_enforce", False)
    if not isinstance(acl_enforce, bool):
        raise ValueError(
            f"config.auth.acl_enforce must be bool, got {type(acl_enforce).__name__}"
        )
    return AuthConfig(totp_required=totp_required, acl_enforce=acl_enforce)
