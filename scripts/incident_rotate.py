r"""日次ローテーションスクリプト (T24-BD / TR-INC-2)。

``log/alert/incidents.jsonl`` を ``log/alert/archive/YYYY-MM/incidents-YYYY-MM-DD.jsonl``
へ移動する。タスクスケジューラで毎日 00:05 などに実行する想定。

動作仕様:

1. 現在の ``log/alert/incidents.jsonl`` を読み込み、``status='resolved'`` で
   ``resolved_at`` が **既定保持期間 (RESOLVED_RETENTION_DAYS=7)** より古い
   レコードを除外しつつ、それ以外は新ファイル ``incidents.jsonl`` に再書き出す
2. アーカイブが必要な場合、``--archive`` オプション指定で当日分を
   ``archive/<YYYY-MM>/incidents-<YYYY-MM-DD>.jsonl`` にコピー保管する
3. ロック競合を避けるため、``IncidentLogger`` の write lock を尊重する
   (``threading.Lock`` 経由、同プロセス内のみ。本スクリプトは別プロセスから
   呼ばれることを想定するが、現状の incident_logger は同プロセス内 lock のみ
   なので競合は ``filelock`` 導入後に厳密化する。TR-INC-3 参照)

CLI 例:
    .\.venv\Scripts\python.exe scripts/incident_rotate.py
    .\.venv\Scripts\python.exe scripts/incident_rotate.py --archive
    .\.venv\Scripts\python.exe scripts/incident_rotate.py --retention-days 14
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

#: resolved incident の保持日数 (env ``INCIDENT_RESOLVED_RETENTION_DAYS`` 優先)
DEFAULT_RESOLVED_RETENTION_DAYS: int = 7


def _parse_iso(ts: str) -> datetime | None:
    """ISO 8601 文字列を datetime に変換。失敗時は None。"""
    try:
        # Python 3.11+ は colon 入り tz offset を直接解釈する
        return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None


def _now_local() -> datetime:
    """現在時刻 (ローカル TZ)。"""
    return datetime.now().astimezone()


def _is_old_resolved(record: dict, *, cutoff: datetime) -> bool:
    """resolved 状態かつ cutoff より古ければ True。"""
    if record.get("status") != "resolved":
        return False
    resolved_at = record.get("resolved_at")
    if not isinstance(resolved_at, str):
        return False
    parsed = _parse_iso(resolved_at)
    if parsed is None:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed < cutoff


def rotate(
    log_path: Path,
    *,
    archive: bool = False,
    retention_days: int = DEFAULT_RESOLVED_RETENTION_DAYS,
) -> dict:
    """rotation を 1 回実行する。

    Returns:
        ``{"kept": N, "purged": M, "archived_path": "..."}`` の dict。
    """
    if not log_path.exists():
        return {"kept": 0, "purged": 0, "archived_path": None, "skipped": True}

    # 1. 読み込み
    records: list[dict] = []
    with log_path.open("r", encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    # 2. archive コピー (オプション)
    archived_path: str | None = None
    if archive and records:
        now = _now_local()
        archive_dir = log_path.parent / "archive" / now.strftime("%Y-%m")
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_file = archive_dir / f"incidents-{now.strftime('%Y-%m-%d')}.jsonl"
        shutil.copyfile(log_path, archive_file)
        archived_path = str(archive_file)

    # 3. 古い resolved を purge
    cutoff = _now_local() - timedelta(days=retention_days)
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)

    kept_records: list[dict] = []
    purged_count = 0
    for rec in records:
        if _is_old_resolved(rec, cutoff=cutoff):
            purged_count += 1
            continue
        kept_records.append(rec)

    # 4. atomic write で再書き出し
    tmp_path = log_path.with_suffix(log_path.suffix + ".rotate.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fp:
        for rec in kept_records:
            fp.write(json.dumps(rec, ensure_ascii=False, default=str))
            fp.write("\n")
    os.replace(tmp_path, log_path)

    return {
        "kept": len(kept_records),
        "purged": purged_count,
        "archived_path": archived_path,
        "skipped": False,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Rotate log/alert/incidents.jsonl (T24-BD)."
    )
    parser.add_argument(
        "--log-path",
        type=Path,
        default=Path(os.getenv("INCIDENT_LOG_PATH", "log/alert/incidents.jsonl")),
        help="incidents.jsonl のパス (環境変数 INCIDENT_LOG_PATH も尊重)",
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="当日分を archive/<YYYY-MM>/ にコピー保管する",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=int(
            os.getenv(
                "INCIDENT_RESOLVED_RETENTION_DAYS",
                str(DEFAULT_RESOLVED_RETENTION_DAYS),
            )
        ),
        help="resolved レコードの保持日数 (既定 7)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    result = rotate(
        args.log_path,
        archive=args.archive,
        retention_days=args.retention_days,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
