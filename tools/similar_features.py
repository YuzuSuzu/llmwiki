"""tools/similar_features.py — 類似機能検索 (external mode)。

AC-02.1〜2.3: 要求ユーザ可視範囲内の類似機能のみ返却 (機密機能は存在も漏らさない)。
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Feature Locator: 類似機能検索 (external mode)")
    parser.add_argument("feature", help="起点機能名 (例: A機能)")
    parser.add_argument("--obo", required=True, help="依頼ユーザの OBO トークン")
    parser.add_argument("--endpoint", default="https://localhost:8443")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    # TODO(T07/T12): GET /similar-features?feature=... の API コール実装
    raise NotImplementedError("Phase 6 (T12) Query API 完成後に実装")


if __name__ == "__main__":
    sys.exit(main())
