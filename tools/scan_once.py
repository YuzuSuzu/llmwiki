"""tools/scan_once.py — 単発スキャン実行 (管理者用、external mode)。

通常は daily バッチで実行するが、手動で 1 回スキャンを起動する場合に使用。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Feature Locator: 単発スキャン (admin)")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/default.yaml"),
        help="設定ファイルパス",
    )
    parser.add_argument(
        "--target-root",
        help="特定ルートのみスキャン (省略時は全 target_roots)",
    )
    parser.add_argument("--dry-run", action="store_true", help="実行せず計画のみ表示")
    args = parser.parse_args()

    # TODO(T06): scanner.crawler.run_once() を呼び出し
    raise NotImplementedError("Phase 1 (T06) Scanner+DB 完成後に実装")


if __name__ == "__main__":
    sys.exit(main())
