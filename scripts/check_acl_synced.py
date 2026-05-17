"""ACL 同期完了を検証する Pre-flight スクリプト (T24-F、Issue #3 対応)。

責務:
    - ``files`` / ``file_acls`` / ``feature_acls`` / ``acl_sync_state`` の件数を取得し、
      ACL 同期が実施済みかを 1 コマンドで判定する。
    - 任意の SID について ``AclQueryService.get_visible_file_ids`` 経由で可視
      file 数を確認する (NFR-S-20 に従い SID は出力時にマスクする)。

設計方針:
    - 純粋な検証ツールであり、DB を変更しない (Read-Only)。
    - 出力は単一行 JSON (stdout、機械可読)。診断ログは stderr。
    - exit code: 0=PASS / 1=ACL 未同期 / 2=入力エラー。
    - ``doc/runbooks/acl_sync.md`` §7 から呼び出される。

使用例:
    # 件数のみ確認
    python scripts/check_acl_synced.py --db state/index.db

    # 特定 SID の可視 file 数も併せて確認
    python scripts/check_acl_synced.py --db state/index.db --sid "S-1-5-21-..."

Exit code:
    0 — PASS (file_acls > 0 かつ feature_acls > 0)。
    1 — FAIL (ACL 未同期、reason を JSON で出力)。
    2 — 入力エラー (DB 不在 / 引数不正)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sqlite3
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckResult:
    """検証結果 1 件分。``--sid`` 未指定時は ``visible_files=None``。"""

    ok: bool
    files_active: int
    file_acls: int
    feature_acls: int
    acl_sync_state: int
    checked_sid: str | None
    visible_files: int | None
    reason: str | None


def _mask_sid(sid: str) -> str:
    """SID を表示用にマスクする (NFR-S-20、``cli.py`` の ``_mask_sid`` と同等)。

    Args:
        sid: 入力 SID。

    Returns:
        例: ``S-1-5-...***-1001``。短すぎる場合はそのまま返す。
    """
    if not sid or len(sid) < 12:
        return sid
    return f"{sid[:6]}...***-{sid[-4:]}"


def _count_rows(conn: sqlite3.Connection, sql: str) -> int:
    """SQL の単一スカラー結果を ``int`` で返す (テーブル未存在は ``-1``)。

    Args:
        conn: SQLite 接続。
        sql: ``SELECT count(*) ...`` 形式の SQL。

    Returns:
        件数 (テーブル未存在 / 例外時は ``-1``)。
    """
    try:
        row = conn.execute(sql).fetchone()
    except sqlite3.OperationalError as exc:
        logger.warning("count query failed: %s (%s)", sql, exc)
        return -1
    if row is None:
        return -1
    return int(row[0])


def _resolve_visible_files(db_path: Path, sid: str) -> int | None:
    """``AclQueryService.get_visible_file_ids`` 経由で可視 file 数を取得する。

    ``feature_locator`` パッケージがインポート可能でない場合 (スタンドアロン
    実行で venv 非アクティブ) は ``None`` を返してフォールバックする。

    Args:
        db_path: ``state/index.db`` の絶対パス。
        sid: 検証対象 Windows SID。

    Returns:
        可視 file_id 件数。インポート失敗 / 解決失敗時は ``None``。
    """
    try:
        from feature_locator.application.acl_service import (
            acl_services_from_db_path,
        )
    except ImportError as exc:
        logger.warning(
            "feature_locator import failed; skip visible_files check: %s",
            exc,
        )
        return None

    try:
        services = acl_services_from_db_path(str(db_path))
        visible = asyncio.run(
            services.query_service.get_visible_file_ids(sid)
        )
    except (RuntimeError, ValueError) as exc:
        logger.error(
            "visible_files resolution failed for sid=%s: %s",
            _mask_sid(sid),
            exc,
        )
        return None
    return len(visible)


def check_acl_synced(db_path: Path, sid: str | None = None) -> CheckResult:
    """ACL 同期状態を 1 回検証して ``CheckResult`` を返す。

    Args:
        db_path: ``state/index.db`` の絶対パス。
        sid: 任意。指定時は可視 file_id 数も併せて取得する。

    Returns:
        ``CheckResult``。``ok=True`` は ``file_acls > 0 かつ feature_acls > 0``。

    Raises:
        FileNotFoundError: ``db_path`` が存在しない。
    """
    # ガード節: DB ファイル存在チェック (外部出力前のバリデーション必須)
    if not db_path.exists():
        raise FileNotFoundError(f"DB file not found: {db_path}")
    if not db_path.is_file():
        raise FileNotFoundError(f"DB path is not a file: {db_path}")

    with sqlite3.connect(str(db_path)) as conn:
        files_active = _count_rows(
            conn, "SELECT count(*) FROM files WHERE status='active'"
        )
        file_acls = _count_rows(conn, "SELECT count(*) FROM file_acls")
        feature_acls = _count_rows(conn, "SELECT count(*) FROM feature_acls")
        acl_sync_state = _count_rows(conn, "SELECT count(*) FROM acl_sync_state")

    visible_files: int | None = None
    masked_sid: str | None = None
    if sid is not None:
        masked_sid = _mask_sid(sid)
        visible_files = _resolve_visible_files(db_path, sid)

    # 判定: file_acls と feature_acls が共に > 0 を必須とする
    reason: str | None = None
    if file_acls <= 0:
        reason = (
            "file_acls is empty; "
            "run `feature-locator acl-sync -c config/default.yaml`"
        )
        ok = False
    elif feature_acls <= 0:
        reason = (
            "feature_acls is empty (file_acls populated); "
            "run `feature-locator extract -c config/default.yaml` "
            "to derive feature_acls from file_acls intersection"
        )
        ok = False
    else:
        ok = True

    return CheckResult(
        ok=ok,
        files_active=files_active,
        file_acls=file_acls,
        feature_acls=feature_acls,
        acl_sync_state=acl_sync_state,
        checked_sid=masked_sid,
        visible_files=visible_files,
        reason=reason,
    )


def _build_parser() -> argparse.ArgumentParser:
    """CLI 引数 parser を組み立てる。"""
    parser = argparse.ArgumentParser(
        prog="check_acl_synced",
        description=(
            "Verify that ACL sync has been executed "
            "(see doc/runbooks/acl_sync.md §7)."
        ),
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("state/index.db"),
        help="state/index.db への path (既定: state/index.db)",
    )
    parser.add_argument(
        "--sid",
        type=str,
        default=None,
        help="任意。指定時は acl-verify 相当で可視 file_id 数を取得する",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="WARNING",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="stderr に出力する診断ログレベル (既定 WARNING)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """エントリポイント。Exit code は本 module の docstring 参照。"""
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        stream=sys.stderr,
        format='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
    )

    db_path: Path = args.db.resolve()
    sid: str | None = args.sid

    try:
        result = check_acl_synced(db_path, sid=sid)
    except FileNotFoundError as exc:
        sys.stderr.write(f"check_acl_synced: {exc}\n")
        return 2

    sys.stdout.write(json.dumps(asdict(result), ensure_ascii=False) + "\n")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
