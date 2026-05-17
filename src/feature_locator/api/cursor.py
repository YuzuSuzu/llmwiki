"""Cursor pagination 実装 (T12 Phase 6)。

概要:
    cursor は ``encode_cursor`` で HMAC-sha256 付き base64url 文字列に
    エンコードし、``decode_cursor`` で復号 + 整合性検証する。

設計判断 (PoC):
    本番では DPAPI で秘密鍵をラップする予定 (T22 Hardening)。
    現状は環境変数 ``FL_CURSOR_SECRET`` または起動時生成のメモリ秘鍵で動作させる。
    暗号化までは行わず HMAC + base64url で改ざん検知のみとする
    (内部状態は機密ではなく integrity が重要、NFR-S-14)。

参照:
- doc/output/03_api_design.md v0.3 §5 (Pagination)
- doc/output/01_requirements.md v1.0 NFR-S-14
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from feature_locator.api.constants import CURSOR_TTL_SEC
from feature_locator.api.schemas.errors import InvalidCursor

logger = logging.getLogger(__name__)

#: HMAC アルゴリズム。
_HMAC_ALG = hashlib.sha256
#: 秘鍵バイト長 (HMAC-SHA256 推奨)。
_SECRET_BYTES: int = 32
#: 区切り文字 (payload と signature)。
_SEP: bytes = b"."


#: 起動時に ``FL_CURSOR_SECRET`` を必須にするためのフラグ環境変数 (Major-T12-2)。
#:
#: ``FL_REQUIRE_CURSOR_SECRET=1`` (本番) を設定すると ``FL_CURSOR_SECRET`` 未指定で
#: ``RuntimeError`` を投げる。multi-worker / 再起動越し cursor 互換性のため。
_REQUIRE_SECRET_ENV: str = "FL_REQUIRE_CURSOR_SECRET"  # noqa: S105  # env var name, not a secret


def _resolve_secret() -> bytes:
    """秘鍵を解決する。

    1. 環境変数 ``FL_CURSOR_SECRET`` (hex / base64url)
    2. プロセス起動時に生成したランダム鍵 (再起動で cursor 無効化)
       — ``FL_REQUIRE_CURSOR_SECRET=1`` 設定時は (1) 必須、欠如時 ``RuntimeError``。
    """
    raw = os.environ.get("FL_CURSOR_SECRET")
    if raw:
        try:
            return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        except (ValueError, base64.binascii.Error):
            try:
                return bytes.fromhex(raw)
            except ValueError:
                logger.warning("FL_CURSOR_SECRET decode failed; using random secret")
    require = os.environ.get(_REQUIRE_SECRET_ENV, "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if require:
        raise RuntimeError(
            "FL_CURSOR_SECRET is required when FL_REQUIRE_CURSOR_SECRET is set"
        )
    if not _SECRET_CACHE:
        _SECRET_CACHE.append(secrets.token_bytes(_SECRET_BYTES))
    return _SECRET_CACHE[0]


#: モジュールローカルキャッシュ (テスト時にクリアできるよう list)。
_SECRET_CACHE: list[bytes] = []


@dataclass(frozen=True)
class CursorState:
    """ページング状態。

    Attributes:
        offset: 次に返す結果のオフセット。
        sort_key: 並びキー (score_desc / file_id_asc 等)。
        filter_hash: フィルタ条件のハッシュ (改ざん防止)。
        issued_at: 発行時刻 (unix epoch、TTL 判定用)。
        extra: 追加 metadata。
    """

    offset: int
    sort_key: str = "score_desc"
    filter_hash: str = ""
    issued_at: float = field(default_factory=lambda: time.time())
    extra: dict[str, Any] = field(default_factory=dict)


def _b64url_encode(data: bytes) -> str:
    """base64url (パディング無し) エンコード。"""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    """base64url (パディング無し) デコード。"""
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


def encode_cursor(state: CursorState | dict[str, Any]) -> str:
    """``CursorState`` を base64url + HMAC で 1 文字列にする。

    Args:
        state: 状態オブジェクトまたは dict。

    Returns:
        ``<payload>.<signature>`` 形式の安全な不透明文字列。
    """
    if isinstance(state, CursorState):
        payload_dict = asdict(state)
    elif isinstance(state, dict):
        payload_dict = dict(state)
    else:
        raise TypeError("state must be CursorState or dict")
    raw = json.dumps(payload_dict, ensure_ascii=False, sort_keys=True).encode("utf-8")
    secret = _resolve_secret()
    sig = hmac.new(secret, raw, _HMAC_ALG).digest()
    return f"{_b64url_encode(raw)}.{_b64url_encode(sig)}"


def decode_cursor(cursor: str, *, ttl_sec: int = CURSOR_TTL_SEC) -> CursorState:
    """cursor を復号 + 検証する。

    Args:
        cursor: ``encode_cursor`` が発行した文字列。
        ttl_sec: 許容経過秒。0 以下なら TTL を無効化。

    Returns:
        ``CursorState``。

    Raises:
        InvalidCursor: 改ざん / フォーマット異常 / 期限切れ。
    """
    if not isinstance(cursor, str) or "." not in cursor:
        raise InvalidCursor("cursor format invalid")
    payload_b64, sig_b64 = cursor.split(".", 1)
    try:
        raw = _b64url_decode(payload_b64)
        sig = _b64url_decode(sig_b64)
    except (ValueError, base64.binascii.Error) as exc:
        raise InvalidCursor("cursor base64 decode failed") from exc

    secret = _resolve_secret()
    expected = hmac.new(secret, raw, _HMAC_ALG).digest()
    if not hmac.compare_digest(expected, sig):
        raise InvalidCursor("cursor signature mismatch")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidCursor("cursor json decode failed") from exc
    if not isinstance(payload, dict):
        raise InvalidCursor("cursor payload must be object")

    issued_at = float(payload.get("issued_at", 0.0))
    if ttl_sec > 0 and (time.time() - issued_at) > ttl_sec:
        raise InvalidCursor("cursor expired")

    return CursorState(
        offset=int(payload.get("offset", 0)),
        sort_key=str(payload.get("sort_key", "score_desc")),
        filter_hash=str(payload.get("filter_hash", "")),
        issued_at=issued_at,
        extra=dict(payload.get("extra", {})),
    )


__all__ = ["CursorState", "decode_cursor", "encode_cursor"]
