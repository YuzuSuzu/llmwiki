"""incident_rotate.py テスト (T24-BD)。

検証ポイント:
1. 古い resolved レコードが purge される
2. open / acknowledged レコードは age に関係なく保持される
3. --archive 指定で archive/<YYYY-MM>/ にコピーされる
4. ファイル不存在時は skipped=True を返す
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.incident_rotate import rotate


def _write_jsonl(path: Path, records: list[dict]) -> None:
    """テスト用 fixture: incidents.jsonl を書き出す。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fp:
        for r in records:
            fp.write(json.dumps(r, ensure_ascii=False))
            fp.write("\n")


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_rotate_purges_old_resolved(tmp_path: Path) -> None:
    """resolved かつ retention 超過のレコードが purge される。"""
    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"
    old_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    fresh_ts = datetime.now(timezone.utc).isoformat()

    _write_jsonl(log_path, [
        {"incident_id": "1", "status": "resolved", "resolved_at": old_ts, "fingerprint": "a"},
        {"incident_id": "2", "status": "resolved", "resolved_at": fresh_ts, "fingerprint": "b"},
        {"incident_id": "3", "status": "open", "resolved_at": None, "fingerprint": "c"},
    ])

    result = rotate(log_path, archive=False, retention_days=7)
    assert result["purged"] == 1
    assert result["kept"] == 2

    remaining = _read_jsonl(log_path)
    fingerprints = {r["fingerprint"] for r in remaining}
    assert fingerprints == {"b", "c"}, "古い resolved だけが消えるべき"


def test_rotate_preserves_open_records(tmp_path: Path) -> None:
    """open レコードは age に関係なく保持される。"""
    log_path = tmp_path / "incidents.jsonl"
    old_ts = (datetime.now(timezone.utc) - timedelta(days=365)).isoformat()

    _write_jsonl(log_path, [
        {"incident_id": "1", "status": "open", "resolved_at": None,
         "first_seen": old_ts, "fingerprint": "a"},
    ])

    result = rotate(log_path, retention_days=7)
    assert result["purged"] == 0
    assert result["kept"] == 1


def test_rotate_skips_when_file_absent(tmp_path: Path) -> None:
    """ファイル不存在は skipped=True で返す。"""
    log_path = tmp_path / "does_not_exist.jsonl"
    result = rotate(log_path, archive=True, retention_days=7)
    assert result["skipped"] is True
    assert result["kept"] == 0


def test_rotate_archive_creates_monthly_copy(tmp_path: Path) -> None:
    """--archive 指定で archive/<YYYY-MM>/ にコピーされる。"""
    log_path = tmp_path / "log" / "alert" / "incidents.jsonl"
    _write_jsonl(log_path, [
        {"incident_id": "1", "status": "open", "fingerprint": "a"},
    ])

    result = rotate(log_path, archive=True, retention_days=7)
    assert result["archived_path"] is not None

    archived = Path(result["archived_path"])
    assert archived.exists()
    # ファイル名は incidents-YYYY-MM-DD.jsonl 形式
    assert archived.name.startswith("incidents-")
    assert archived.suffix == ".jsonl"
    # archive 配下の親フォルダは YYYY-MM 形式
    assert len(archived.parent.name) == 7 and archived.parent.name[4] == "-"


def test_rotate_handles_malformed_lines(tmp_path: Path) -> None:
    """JSON 不正行はスキップされ、有効行のみ残る。"""
    log_path = tmp_path / "incidents.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        '{"incident_id": "1", "status": "open", "fingerprint": "a"}\n'
        'GARBAGE INVALID JSON\n'
        '{"incident_id": "2", "status": "open", "fingerprint": "b"}\n',
        encoding="utf-8",
    )

    result = rotate(log_path, retention_days=7)
    assert result["kept"] == 2  # 不正行はスキップ
    assert result["purged"] == 0
