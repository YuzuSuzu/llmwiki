"""tools/search_feature.py — external モード Codex CLI 用ツール。

Codex CLI からこのスクリプトを呼び出すと、認証済ユーザの OBO トークンで
Feature Locator API にアクセスし、ACL フィルタ済の JSON 結果を stdout に返す。

NFR-S-15 / AC-05a.1: サービストークン単独ではなく依頼ユーザの OBO トークンで認可。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Feature Locator: 機能名検索 (external mode)")
    parser.add_argument("query", help="検索クエリ文字列 (例: A機能)")
    parser.add_argument("--limit", type=int, default=20, help="最大件数 (default: 20, max: 100)")
    parser.add_argument(
        "--obo",
        required=True,
        help="依頼ユーザの OBO トークン (環境変数 FL_OBO_TOKEN から取得推奨)",
    )
    parser.add_argument(
        "--endpoint",
        default="https://localhost:8443",
        help="Feature Locator API エンドポイント",
    )
    parser.add_argument("--facet", action="append", help="ファセット指定 (複数可)")
    args = parser.parse_args()

    # TODO(T07/T12): API 接続実装 (requests + cert verify)
    # response = requests.get(
    #     f"{args.endpoint}/search-feature",
    #     params={"query": args.query, "limit": args.limit, "facet": args.facet},
    #     headers={"Authorization": f"OBO {args.obo}"},
    #     verify=True,
    # )
    # response.raise_for_status()
    # print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    raise NotImplementedError("Phase 6 (T12) Query API 完成後に実装")


if __name__ == "__main__":
    sys.exit(main())
