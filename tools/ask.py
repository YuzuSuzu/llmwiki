"""tools/ask.py — external モード Codex CLI 用 ask ヘルパ (T14 Phase 8)。

外部 (Codex CLI) 側で LLM 回答を生成するため、本スクリプトは
**LLM 呼び出しを一切行わず**、Feature Locator 内部の構造化検索結果のみを
JSON で標準出力に書き出す。Codex CLI は本出力 + question を使って
モデルに問い合わせる責務を持つ (AC-05a)。

使用例:
    python tools/ask.py "在庫管理の最新仕様は?" --sid S-1-5-21-... --db state/index.db

出力 JSON:
    {
      "question": "...",
      "requesting_sid": "...",
      "results": [
          {"feature_id": 1, "canonical_name": "...", "file_count": 3, ...},
          ...
      ]
    }
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


async def _fetch_visible_file_ids(db_path: str | None, sid: str) -> set[int] | None:
    """ACL から可視 file_id を取得する (sid 未マップなら ``None``)。"""
    from feature_locator.application.acl_service import acl_services_from_db_path

    services = acl_services_from_db_path(db_path)
    try:
        return await services.query_service.get_visible_file_ids(sid)
    except (RuntimeError, ValueError) as exc:
        logger.warning("acl resolution failed: %s", exc)
        return set()


def _search(
    db_path: str | None, query: str, limit: int, visible: set[int] | None
) -> list[dict[str, object]]:
    """構造化検索結果を取得する (LLM への送信なし)。"""
    from feature_locator.application.search.search_service import (
        search_service_from_db_path,
    )

    svc = search_service_from_db_path(db_path)
    hits = svc.search(query, limit=limit, offset=0, visible_file_ids=visible)
    return [
        {
            "feature_id": int(h.feature_id),
            "canonical_name": str(h.canonical_name),
            "file_count": int(h.file_count),
            "project_labels": list(h.project_labels),
            "score": float(h.score),
        }
        for h in hits
    ]


def main() -> int:
    """エントリポイント。"""
    parser = argparse.ArgumentParser(
        description="Feature Locator: external mode ask helper"
    )
    parser.add_argument("question", help="自然言語の質問文")
    parser.add_argument(
        "--sid", required=True, help="依頼ユーザの Windows SID (ACL フィルタ用)"
    )
    parser.add_argument(
        "--db", default=None, help="DB ファイルパス (省略時は state/index.db)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="返却する検索結果の最大件数 (default 20、max 100)",
    )
    args = parser.parse_args()

    # R1-N-1 / R1-M-2: プロジェクト共通の JSON 構造化ロギングを使用する
    # (logging.basicConfig + 手動 JSON は他モジュールの formatter と
    # 整合せず、特殊文字混入時に不正 JSON を生むため)。
    from feature_locator.logging_setup import configure_logging

    configure_logging(level="INFO", json_output=True)

    if not args.question.strip():
        print("ask: question must not be empty", file=sys.stderr)
        return 2

    limit = max(1, min(100, int(args.limit)))
    db_path = str(Path(args.db).resolve()) if args.db else None

    visible = asyncio.run(_fetch_visible_file_ids(db_path, args.sid))
    results = _search(db_path, args.question.strip(), limit, visible)
    payload = {
        "question": args.question.strip(),
        "requesting_sid": args.sid,
        "results": results,
        "mode": "external",
        "note": "LLM call must happen on the Codex CLI side (server-side egress forbidden).",
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
