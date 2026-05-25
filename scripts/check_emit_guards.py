"""emit_incident 呼出が try/except で囲まれているか CI チェック (T24-BH / TR-INC-13)。

incident_logger の emit が失敗すると本体機能が壊れる可能性があるため、
呼出側は必ず ``try/except Exception:`` でラップしフォールバック logger に残す
ことを Runbook §5.5 で規約化している。本スクリプトはその規約を **CI で物理強制** する。

検査方針:
- ``ast`` モジュールで src/feature_locator/ 以下を walk
- ``emit_incident(...)`` Call を見つけたら、その親 statement が ``Try`` ノード内か確認
- そうでなければ違反として行番号と関数名を出力、exit 1

抑制マーカ ``# noqa: INC001``:
- 当該行に付与すれば違反としてカウントしない (テスト / ヘルパ関数等の意図的除外用)

使い方:
    .\.venv\Scripts\python.exe scripts\check_emit_guards.py
    .\.venv\Scripts\python.exe scripts\check_emit_guards.py --paths src/feature_locator
    .\.venv\Scripts\python.exe scripts\check_emit_guards.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path


def _is_emit_incident_call(node: ast.Call) -> bool:
    """``emit_incident(...)`` 呼出かを判定する。"""
    func = node.func
    if isinstance(func, ast.Name) and func.id == "emit_incident":
        return True
    if isinstance(func, ast.Attribute) and func.attr == "emit_incident":
        return True
    return False


def _has_noqa_marker(source_lines: list[str], lineno: int) -> bool:
    """当該行に ``# noqa: INC001`` が含まれるか。"""
    if lineno - 1 >= len(source_lines):
        return False
    return "noqa: INC001" in source_lines[lineno - 1]


def _find_violations(file_path: Path) -> list[dict]:
    """1 ファイル内の違反箇所を抽出する。

    Returns:
        ``[{"file": str, "lineno": int, "function": str, "code": str}, ...]``
    """
    source = file_path.read_text(encoding="utf-8")
    source_lines = source.splitlines()
    try:
        tree = ast.parse(source, filename=str(file_path))
    except SyntaxError:
        return []  # 解析失敗ファイルはスキップ

    violations: list[dict] = []

    # 親ノードへの参照を埋め込む (ast 標準では親追跡が無いので手動付与)
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._parent = parent  # type: ignore[attr-defined]

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_emit_incident_call(node):
            continue
        if _has_noqa_marker(source_lines, node.lineno):
            continue

        # 親を辿って Try 内に居るか確認 (関数定義の境界まで)
        in_try = False
        current = getattr(node, "_parent", None)
        function_name = "<module>"
        while current is not None:
            if isinstance(current, ast.Try):
                in_try = True
                break
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function_name = current.name
                # 関数境界を超えてしまったので、その上の Try は対象外
                break
            current = getattr(current, "_parent", None)

        if in_try:
            continue

        # 関数名がまだ取れていない場合は親を辿る
        current = getattr(node, "_parent", None)
        while current is not None and function_name == "<module>":
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function_name = current.name
                break
            current = getattr(current, "_parent", None)

        violations.append({
            "file": str(file_path),
            "lineno": node.lineno,
            "function": function_name,
            "code": source_lines[node.lineno - 1].strip()[:120],
        })
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="emit_incident の try/except 抜けチェック (CI gate)"
    )
    parser.add_argument(
        "--paths",
        nargs="+",
        default=["src/feature_locator"],
        help="検査対象 (既定 src/feature_locator)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="JSON 形式で出力 (CI 統合用)",
    )
    args = parser.parse_args(argv)

    all_violations: list[dict] = []
    for path_str in args.paths:
        root = Path(path_str)
        if not root.exists():
            print(f"WARNING: path not found: {root}", file=sys.stderr)
            continue
        for py_file in root.rglob("*.py"):
            # incident_logger.py 自身は emit_incident を内部実装するので除外
            if py_file.name == "incident_logger.py":
                continue
            all_violations.extend(_find_violations(py_file))

    if args.json:
        print(json.dumps({"violations": all_violations, "count": len(all_violations)}, ensure_ascii=False))
    else:
        if not all_violations:
            print("OK: emit_incident 呼出は全て try/except でガードされています")
        else:
            print(f"FAIL: {len(all_violations)} 件の emit_incident 呼出が try/except で囲まれていません:")
            for v in all_violations:
                print(f"  {v['file']}:{v['lineno']} in {v['function']}()")
                print(f"    {v['code']}")
            print()
            print("対処: 該当箇所を以下のパターンでラップしてください:")
            print("  try:")
            print("      emit_incident(...)")
            print("  except Exception:")
            print("      logger.exception('incident_emit_failed', extra={...})")
            print()
            print("意図的に除外する場合は当該行に # noqa: INC001 を付与")

    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
