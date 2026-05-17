"""Audit anchor sync (T16 Phase 9c、ADR-013 / NFR-S-13)。

責務:
    - ``audit_log`` の最新 ``row_hash`` を外部 (内部 LAN 別マシン) に署名送信
    - PoC では ``state/audit/anchor/<timestamp>.json`` にローカル保存
    - 失敗時はリトライ + ``logger.error`` でアラート

設計:
    - ``Anchor`` Protocol を切って実装差し替え可能 (LocalFileAnchor / HttpAnchor)
    - ``AnchorSyncService.sync_once`` は最新行 1 件分だけ送る (差分送信)
    - 1 時間ごとの定期実行は scheduler 側 (CLI hardening-* で trigger)

参照:
- doc/output/04_architecture.md v0.4 ADR-013
- doc/output/01_requirements.md v1.0 NFR-S-13
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from feature_locator.audit.db_gateways import SqlAlchemyAuditGateway
from feature_locator.infrastructure.time.utc_clock import aware_utc_now

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """**tz-aware UTC** で現在時刻を返す (T24-J、Issue P1 #1)。"""
    return aware_utc_now()

#: audit anchor 同期間隔 (秒、定数化)。
AUDIT_ANCHOR_SYNC_INTERVAL_SEC: int = 3600

#: anchor 送信リトライ回数。
ANCHOR_RETRY_MAX: int = 3

#: anchor リトライ間隔 (秒)。指数バックオフのベース。
ANCHOR_RETRY_BACKOFF_SEC: float = 1.0


@dataclass(frozen=True)
class AnchorPayload:
    """1 回の anchor 送信内容。"""

    audit_id: int
    row_hash: str
    ts: str  # 送信時刻 ISO8601


@dataclass(frozen=True)
class AnchorSyncReport:
    """``sync_once`` の結果。"""

    sent: bool
    audit_id: int | None
    row_hash: str | None
    error: str | None


class Anchor(Protocol):
    """外部 anchor 送信 Port。

    実装:
        - ``LocalFileAnchor`` (PoC): state/audit/anchor/*.json
        - ``HttpAnchor`` (本番想定スケルトン): POST + 署名
    """

    def submit(self, payload: AnchorPayload) -> None:
        """1 回送信する。失敗時は例外を投げる (上位がリトライ判断)。"""
        ...


class LocalFileAnchor:
    """PoC 用ローカル保存 anchor。``state/audit/anchor/<ts>.json`` に書き込む。"""

    def __init__(self, *, anchor_dir: str | Path = "state/audit/anchor") -> None:
        """Args: anchor_dir: 保存ディレクトリ。"""
        self._dir = Path(anchor_dir)

    def submit(self, payload: AnchorPayload) -> None:
        """JSON 1 ファイルに書き出す (atomic write、Major-T16-2 で tmp cleanup 追加)。

        T24-J: ``payload.ts`` は aware UTC ISO 文字列 (``...+00:00``) になり、
        ファイル名に ``+`` / ``:`` が含まれる。Windows / POSIX 双方で有効だが、
        URL / シェル誤展開リスクを下げるため ``:``→``-`` ``+``→``Z`` に正規化する。
        """
        self._dir.mkdir(parents=True, exist_ok=True)
        # 例: "2026-05-17T10-00-00Z00-00_audit_42.json" (+00:00 → Z00-00)
        safe_ts = payload.ts.replace(":", "-").replace("+", "Z")
        target = self._dir / f"{safe_ts}_audit_{payload.audit_id}.json"
        tmp = target.with_suffix(".json.tmp")
        body = {
            "audit_id": payload.audit_id,
            "row_hash": payload.row_hash,
            "ts": payload.ts,
        }
        try:
            tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            tmp.replace(target)
        except OSError:
            # replace 失敗 / write 失敗時に tmp ファイル残骸を残さない (T11 atomic_swap 整合)
            tmp.unlink(missing_ok=True)
            raise


class HttpAnchor:
    """本番想定の HTTP POST anchor (スケルトン)。

    認証ヘッダ / 署名 / TLS pin は別 task で実装。現状は接続を試みず
    ``NotImplementedError`` を投げる安全側設計。
    """

    def __init__(self, *, endpoint: str) -> None:
        """Args: endpoint: 送信先 URL (HTTPS)。"""
        if not endpoint.startswith("https://"):
            raise ValueError("HttpAnchor endpoint must be HTTPS")
        self._endpoint = endpoint

    def submit(self, payload: AnchorPayload) -> None:
        """本番実装は別 task。PoC ではローカル保存を使う運用とする。"""
        raise NotImplementedError(
            "HttpAnchor is a production-only scaffold; use LocalFileAnchor for PoC"
        )


class AnchorSyncService:
    """``audit_log`` 最新行を外部 anchor に同期するサービス。"""

    def __init__(
        self,
        *,
        gateway: SqlAlchemyAuditGateway,
        anchor: Anchor,
        retry_max: int = ANCHOR_RETRY_MAX,
        backoff_sec: float = ANCHOR_RETRY_BACKOFF_SEC,
    ) -> None:
        """初期化。"""
        self._gw = gateway
        self._anchor = anchor
        self._retry_max = int(retry_max)
        self._backoff = float(backoff_sec)

    def sync_once(self) -> AnchorSyncReport:
        """最新行 1 件分を anchor に送信する。

        Returns:
            ``AnchorSyncReport``。テーブル空なら ``sent=False`` で返す。
        """
        last = self._gw.get_last_audit_row()
        if last is None:
            return AnchorSyncReport(
                sent=False, audit_id=None, row_hash=None, error="empty_audit_log"
            )

        payload = AnchorPayload(
            audit_id=last.audit_id,
            row_hash=last.row_hash,
            ts=_utc_now().isoformat(timespec="seconds"),
        )

        last_err: Exception | None = None
        for attempt in range(1, self._retry_max + 1):
            try:
                self._anchor.submit(payload)
                logger.info(
                    "anchor sync ok",
                    extra={"audit_id": last.audit_id, "attempt": attempt},
                )
                return AnchorSyncReport(
                    sent=True,
                    audit_id=last.audit_id,
                    row_hash=last.row_hash,
                    error=None,
                )
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                logger.warning(
                    "anchor sync failed",
                    extra={
                        "attempt": attempt,
                        "max": self._retry_max,
                        "error": str(exc),
                    },
                )
                if attempt < self._retry_max:
                    time.sleep(self._backoff * (2 ** (attempt - 1)))

        logger.error(
            "anchor sync exhausted retries",
            extra={"audit_id": last.audit_id, "error": str(last_err)},
        )
        return AnchorSyncReport(
            sent=False,
            audit_id=last.audit_id,
            row_hash=last.row_hash,
            error=str(last_err) if last_err else "unknown",
        )
