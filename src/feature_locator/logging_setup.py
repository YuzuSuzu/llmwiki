"""構造化ログ (JSON) と機密値マスキングのセットアップスケルトン。

要件:

- 出力は JSON 構造化ログ (CLAUDE.md / architecture rules 準拠)
- ``NFR-S-14`` に従い、ログ書込時に機密値 (PII / クレデンシャル / トークン) を
  マスキングする ``MaskingFilter`` を全 logger に attach する
- ``audit`` logger は別ハンドラに分岐し、hash chain を担保する writer に渡す
- Windows のジョブ環境 (Service / Scheduled Task) でも安全に動くこと

参照: 04_architecture.md §11 監査ログ / §12 NFR-S-14
"""

from __future__ import annotations

import logging
from typing import Any


class MaskingFilter(logging.Filter):
    """機密値マスキング用 logging Filter (NFR-S-14)。

    実装は Phase 1 で具体化する。マスク対象パターン (regex) は
    ``config.yaml`` の ``logging.mask_patterns`` から読み込む方針。
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401, A003
        """全レコードを通す（マスキング本体は Phase 1 で実装）。"""
        raise NotImplementedError("MaskingFilter.filter は Phase 1 で実装する")


def configure_logging(level: str = "INFO", *, json_output: bool = True) -> None:
    """ルート logger を JSON 構造化出力でセットアップする。

    Args:
        level: ログレベル (``DEBUG`` / ``INFO`` / ``WARNING`` / ``ERROR``)。
        json_output: True なら JSON 構造化、False なら人間向けフォーマット。

    Raises:
        NotImplementedError: Phase 0 では未実装。
    """
    raise NotImplementedError("logging_setup.configure_logging は Phase 1 で実装する")


def get_audit_logger() -> logging.Logger:
    """監査ログ専用 logger を返す（hash chain writer に転送）。

    Raises:
        NotImplementedError: Phase 0 では未実装。
    """
    raise NotImplementedError("logging_setup.get_audit_logger は Phase 9c で実装する")


def _redact(value: Any) -> str:  # noqa: ANN401
    """マスキング補助関数（Phase 1 で実装）。"""
    raise NotImplementedError
