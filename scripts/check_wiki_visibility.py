"""Wiki 生成物の不可視機能名漏洩を検査する (AUD-C-2, NFR-S-25 / 要件 §10 #17)。

責務:
    指定された ``wiki-root`` 配下の Markdown ファイルを走査し、
    ``acl-snapshot`` で「不可視」と宣言された機能名 (canonical_name) が
    本文に出現していないかを検査する。

設計方針:
    - 機能名は NFKC で正規化したうえで visible / invisible 集合に分類する。
    - Wiki 本文も NFKC 正規化した上で部分一致検索する (substring match)。
    - 漏洩を検出したら JSON で詳細 (機能名は SHA-256 truncated hash、平文は
      ログ / 戻り値に絶対に含めない) を ``stdout`` に出し ``exit 1``。
      NFR-S-20 (機能名機密) に従って機能名は出力に出さない。
    - acl-snapshot 仕様 (admin 視点): visible_feature_names と
      invisible_feature_names を併記。invisible は本来 wiki に現れて
      はいけない、admin 視点でも非公開な機能名集合。

CLI 引数:
    --wiki-root: state/wiki などのルート (再帰探索)。
    --acl-snapshot: JSON、形式 ::

        {
          "visible_feature_names": ["機能A", "機能B"],
          "invisible_feature_names": ["機能X", "機能Y"]
        }

    --strict: invisible が visible にも含まれていたら警告 (検証用)。
    --report-out: 漏洩レポートを書き出すパス (任意)。

Exit code:
    0 — 漏洩なし。
    1 — 漏洩検出 (詳細は stdout JSON + report)。
    2 — 入力エラー (snapshot 不正 / wiki-root 不在)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


def _normalize(name: str) -> str:
    """機能名 / 本文を NFKC で正規化する (zero-width も除去)。"""
    if not name:
        return ""
    nfkc = unicodedata.normalize("NFKC", name)
    # NFR-S-20: zero-width 系の挿入を除去
    for ch in ("​", "‌", "‍", "﻿"):
        nfkc = nfkc.replace(ch, "")
    return nfkc


def _hash(name: str) -> str:
    """機能名の SHA-256 (先頭 16 hex)。レポート用 (平文を出さない)。"""
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


@dataclass
class LeakageHit:
    """漏洩 1 件の構造化情報。"""

    file_path: str
    name_hash: str
    occurrences: int


@dataclass
class CheckReport:
    """検査全体のレポート。"""

    wiki_root: str
    files_scanned: int
    invisible_count: int
    visible_count: int
    leakages: list[LeakageHit] = field(default_factory=list)

    def to_json(self) -> str:
        """JSON シリアライズ (CI 出力 + artifact)。"""
        return json.dumps(
            {
                "wiki_root": self.wiki_root,
                "files_scanned": self.files_scanned,
                "invisible_count": self.invisible_count,
                "visible_count": self.visible_count,
                "leakage_count": len(self.leakages),
                "leakages": [
                    {
                        "file_path": h.file_path,
                        "name_hash": h.name_hash,
                        "occurrences": h.occurrences,
                    }
                    for h in self.leakages
                ],
            },
            ensure_ascii=False,
            indent=2,
        )


def _load_snapshot(path: Path) -> tuple[set[str], set[str]]:
    """ACL snapshot JSON を読んで visible / invisible 集合を返す。"""
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"acl-snapshot must be a JSON object: {path}")
    visible_raw = raw.get("visible_feature_names", [])
    invisible_raw = raw.get("invisible_feature_names", [])
    if not isinstance(visible_raw, list) or not isinstance(invisible_raw, list):
        raise ValueError(
            "visible_feature_names / invisible_feature_names must be arrays"
        )
    visible = {_normalize(str(n)) for n in visible_raw if str(n).strip()}
    invisible = {_normalize(str(n)) for n in invisible_raw if str(n).strip()}
    return visible, invisible


def _walk_wiki_files(root: Path) -> Iterable[Path]:
    """``root`` 配下の Markdown ファイルを yield する。"""
    if not root.is_dir():
        return
    for p in root.rglob("*.md"):
        if p.is_file():
            yield p


def check_wiki_visibility(
    *,
    wiki_root: Path,
    visible: set[str],
    invisible: set[str],
    strict: bool = False,
) -> CheckReport:
    """Wiki 配下の漏洩を検査する。

    Args:
        wiki_root: state/wiki などのルート。
        visible: 可視機能名集合 (NFKC 正規化済)。
        invisible: 不可視機能名集合 (NFKC 正規化済)。
        strict: ``True`` で visible ∩ invisible が空でない場合に
            stderr に警告を出す (検証ヘルパ)。

    Returns:
        ``CheckReport``。``leakages`` が空なら問題なし。
    """
    if strict:
        overlap = visible & invisible
        if overlap:
            logger.warning(
                "snapshot has overlap (visible ∩ invisible)",
                extra={"overlap_count": len(overlap)},
            )

    leakages: list[LeakageHit] = []
    scanned = 0
    for file_path in _walk_wiki_files(wiki_root):
        scanned += 1
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning(
                "wiki file unreadable", extra={"path": str(file_path), "error": str(exc)}
            )
            continue
        norm_text = _normalize(text)
        for inv_name in invisible:
            if not inv_name:
                continue
            count = norm_text.count(inv_name)
            if count > 0:
                leakages.append(
                    LeakageHit(
                        file_path=str(
                            file_path.relative_to(wiki_root)
                            if wiki_root in file_path.parents or file_path == wiki_root
                            else file_path
                        ),
                        name_hash=_hash(inv_name),
                        occurrences=count,
                    )
                )

    return CheckReport(
        wiki_root=str(wiki_root),
        files_scanned=scanned,
        invisible_count=len(invisible),
        visible_count=len(visible),
        leakages=leakages,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-root", required=True, type=Path)
    parser.add_argument("--acl-snapshot", required=True, type=Path)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--report-out", type=Path, default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if not args.wiki_root.exists():
        sys.stderr.write(f"wiki-root does not exist: {args.wiki_root}\n")
        return 2
    if not args.acl_snapshot.exists():
        sys.stderr.write(f"acl-snapshot does not exist: {args.acl_snapshot}\n")
        return 2

    try:
        visible, invisible = _load_snapshot(args.acl_snapshot)
    except (json.JSONDecodeError, ValueError) as exc:
        sys.stderr.write(f"invalid acl-snapshot: {exc}\n")
        return 2

    report = check_wiki_visibility(
        wiki_root=args.wiki_root,
        visible=visible,
        invisible=invisible,
        strict=args.strict,
    )
    out_json = report.to_json()
    sys.stdout.write(out_json + "\n")
    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(out_json, encoding="utf-8")

    return 1 if report.leakages else 0


if __name__ == "__main__":
    sys.exit(main())
