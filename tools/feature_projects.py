"""tools/feature_projects.py — プロジェクト横断検索 (external mode、FR-30)。

機能 X が出現する全プロジェクト一覧を時系列ソートで取得。
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Feature Locator: プロジェクト横断 (external mode)")
    parser.add_argument("feature", help="検索対象機能名")
    parser.add_argument("--obo", required=True, help="依頼ユーザの OBO トークン")
    parser.add_argument("--endpoint", default="https://localhost:8443")
    parser.add_argument("--sort", choices=["updated_desc", "updated_asc"], default="updated_desc")
    args = parser.parse_args()

    # TODO(T07/T12): GET /feature-projects?feature=... の API コール実装
    raise NotImplementedError("Phase 6 (T12) Query API 完成後に実装")


if __name__ == "__main__":
    sys.exit(main())
