"""UNCBackend: ``\\\\server\\share`` 向け StorageBackend 実装 (T06 Phase 1)。

``LocalFsBackend`` を継承しつつ、UNC 特有の以下を上書きする:

- ``OSError`` (network)時に最大 ``retry_count`` 回まで再試行 (exponential backoff)。
- サーキットブレーカ: 連続失敗が ``circuit_breaker_threshold`` を超えたら
  一時的に open/read を ``OSError`` で即時失敗させる (FR スキップ + ログ)。

ドメイン統合認証は Windows OS が SMB クライアント越しに行う。
``pywin32`` 等の追加依存は持たない。

参照:
- 01_requirements.md v0.9 NFR-N-04 (UNC retry)
- 04_architecture.md v0.4 §8.1 (Network)
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Iterator
from typing import BinaryIO

from feature_locator.infrastructure.storage.local_fs import (
    LocalFileMetadata,
    LocalFsBackend,
)

logger = logging.getLogger(__name__)


class _CircuitBreaker:
    """単純なカウンタ式サーキットブレーカ。

    ``record_failure`` を連続で呼ばれて ``threshold`` を超えると ``is_open``
    が True を返し、その後 ``record_success`` が来るまで遮断状態を維持する。
    """

    def __init__(self, threshold: int) -> None:
        self._threshold = max(1, int(threshold))
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        """遮断中かどうか。"""
        return self._opened_at is not None

    def record_success(self) -> None:
        """成功時に呼び出す (カウンタリセット + 遮断解除)。"""
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        """失敗時に呼び出す (閾値超過で遮断)。"""
        self._failures += 1
        if self._failures >= self._threshold and self._opened_at is None:
            self._opened_at = time.monotonic()
            logger.warning(
                "circuit breaker opened",
                extra={"failures": self._failures, "threshold": self._threshold},
            )

    def reset(self) -> None:
        """手動リセット (テスト/管理用)。"""
        self._failures = 0
        self._opened_at = None


def _is_retryable(exc: BaseException) -> bool:
    """retry 対象の例外か判定する。

    Windows の SMB タイムアウトは ``OSError`` で上がる。
    ``FileNotFoundError`` / ``PermissionError`` は retry してもムダなので除外。
    """
    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError)):
        return False
    return isinstance(exc, OSError)


class UNCBackend(LocalFsBackend):
    """UNC パス専用 StorageBackend。

    ネットワーク断時に最大 ``retry_count`` 回まで指数バックオフで再試行し、
    連続失敗が閾値を超えるとサーキットブレーカで一時遮断する。
    """

    def __init__(
        self,
        *,
        retry_count: int = 3,
        retry_backoff_seconds: float = 1.0,
        circuit_breaker_threshold: int = 10,
        timeout_seconds: int = 30,
        follow_symlinks: bool = False,
    ) -> None:
        """初期化。

        Args:
            retry_count: open/read の最大再試行回数。
            retry_backoff_seconds: 1 回目の待機秒 (以降 2 倍ずつ増やす)。
            circuit_breaker_threshold: サーキットブレーカ閾値。
            timeout_seconds: ログ表示用 (実 SMB タイムアウトは OS が制御)。
            follow_symlinks: シンボリックリンクを辿るか。
        """
        super().__init__(follow_symlinks=follow_symlinks)
        self._retry_count = max(0, int(retry_count))
        self._backoff = max(0.0, float(retry_backoff_seconds))
        self._timeout_seconds = int(timeout_seconds)
        self._breaker = _CircuitBreaker(circuit_breaker_threshold)

    # ------------------------------------------------------------------
    # サーキットブレーカ
    # ------------------------------------------------------------------

    def reset_breaker(self) -> None:
        """サーキットブレーカを手動リセットする (テスト / 運用)。"""
        self._breaker.reset()

    @property
    def breaker_open(self) -> bool:
        """サーキットブレーカ遮断中かどうか。"""
        return self._breaker.is_open

    # ------------------------------------------------------------------
    # retry ラッパ
    # ------------------------------------------------------------------

    def _check_breaker(self, op: str, path: str) -> None:
        """サーキットブレーカ遮断中なら即時例外を投げる。"""
        if self._breaker.is_open:
            msg = f"UNC circuit breaker open: {op}({path})"
            logger.warning(msg)
            raise OSError(msg)

    def _with_retry(self, op: str, path: str, func):  # type: ignore[no-untyped-def]
        """``func`` を retry + breaker 付きで呼び出す。"""
        self._check_breaker(op, path)
        last_exc: BaseException | None = None
        wait = self._backoff
        for attempt in range(self._retry_count + 1):
            try:
                result = func()
                self._breaker.record_success()
                return result
            except BaseException as exc:
                if not _is_retryable(exc):
                    raise
                last_exc = exc
                logger.warning(
                    "UNC operation failed, will retry",
                    extra={
                        "op": op,
                        "path": path,
                        "attempt": attempt + 1,
                        "max": self._retry_count + 1,
                        "error": str(exc),
                    },
                )
                self._breaker.record_failure()
                if self._breaker.is_open:
                    break
                if attempt < self._retry_count:
                    time.sleep(wait)
                    wait *= 2
        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------
    # オーバーライド: read 系のみ retry を入れる
    # ------------------------------------------------------------------

    def read_bytes(self, source_path: str) -> bytes:
        """retry 付きで UNC ファイルを読む。"""
        return self._with_retry(
            "read_bytes", source_path, lambda: super(UNCBackend, self).read_bytes(source_path)
        )

    def get_metadata(self, source_path: str) -> LocalFileMetadata:
        """retry 付きで stat を取る。"""
        return self._with_retry(
            "get_metadata",
            source_path,
            lambda: super(UNCBackend, self).get_metadata(source_path),
        )

    def open_read_stream(self, source_path: str) -> BinaryIO:
        """retry 付きで読み取りストリームを開く。"""
        return self._with_retry(
            "open_read_stream",
            source_path,
            lambda: super(UNCBackend, self).open_read_stream(source_path),
        )

    def list_files(self, root: str) -> Iterator[LocalFileMetadata]:
        """``os.walk`` のジェネレータは retry しにくいので breaker のみ評価し、
        個別ファイルの stat 失敗は基底クラス側でログに留める。
        """
        self._check_breaker("list_files", root)
        if not os.path.exists(root):
            logger.warning("UNC root unreachable", extra={"root": root})
            self._breaker.record_failure()
            return
        yield from super().list_files(root)
        self._breaker.record_success()
