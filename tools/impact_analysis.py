"""tools/impact_analysis.py — 影響範囲調査 (external mode、FR-29)。

機能 X の変更影響を要件/設計/実装/テスト/その他カテゴリ別に取得。
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Feature Locator: 影響範囲調査 (external mode)")
    parser.add_argument("feature", help="分析対象機能名")
    parser.add_argument("--obo", required=True, help="依頼ユーザの OBO トークン")
    parser.add_argument("--endpoint", default="https://localhost:8443")
    args = parser.parse_args()

    # TODO(T07/T12): GET /impact-analysis?feature=... の API コール実装
    raise NotImplementedError("Phase 6 (T12) Query API 完成後に実装")


if __name__ == "__main__":
    sys.exit(main())
