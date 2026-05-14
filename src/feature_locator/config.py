"""YAML 設定ファイル読込スケルトン。

実装方針 (Phase 1 以降で具体化):

- YAML を読み込み Pydantic ``Config`` モデルに検証する
- secrets は DPAPI 経由 (``infrastructure.credential.DpapiCredentialProvider``)
- 環境変数オーバーライドは ``pydantic-settings`` で実装予定
- ``target_roots`` / ``llm_mode`` / ``acl_cache`` 等のセクションを持つ

参照: 04_architecture.md §5.2 / 09_implementation_roadmap.md Phase 0
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    """設定ファイルのトップレベル構造（プレースホルダ）。"""

    config_path: Path


def load_config(path: Path) -> Config:
    """YAML 設定ファイルを読み込み、検証済 ``Config`` を返す。

    Args:
        path: 設定ファイルの絶対パス。

    Returns:
        検証済の ``Config`` インスタンス。

    Raises:
        NotImplementedError: Phase 0 では未実装。
    """
    raise NotImplementedError("config.load_config は Phase 1 (T06) で実装する")
