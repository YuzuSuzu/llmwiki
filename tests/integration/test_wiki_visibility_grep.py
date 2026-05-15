"""Wiki visibility grep CLI の integration テスト (AUD-C-2, NFR-S-25)。

要件 §10 #17 / NFR-S-20 (機能名機密) の防衛線として、Wiki 生成物に
ACL snapshot で「不可視」と分類された機能名が漏洩していないかを
検査するスクリプト ``scripts/check_wiki_visibility.py`` の動作を確認する。

検証シナリオ:
    1. visible のみを含む正常な Wiki → exit 0、leakage_count == 0。
    2. invisible 機能名混入 → exit 1、leakage に hash 化済機能名のみ含む。
    3. NFKC 異形 (全角・zero-width) が invisible 集合に正規化判定される。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


def _project_root() -> Path:
    """tests/ 上方の git ルートを返す。"""
    here = Path(__file__).resolve()
    for parent in [here, *here.parents]:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError("pyproject.toml not found above test file")


@pytest.fixture
def script_path() -> Path:
    """check_wiki_visibility.py の絶対パス。"""
    return _project_root() / "scripts" / "check_wiki_visibility.py"


def _run_script(
    script: Path, wiki_root: Path, snapshot: Path
) -> tuple[int, dict[str, object]]:
    """スクリプトを subprocess 実行して (returncode, parsed JSON) を返す。"""
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--wiki-root",
            str(wiki_root),
            "--acl-snapshot",
            str(snapshot),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    parsed: dict[str, object]
    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError:
        parsed = {}
    return result.returncode, parsed


def _write_snapshot(
    snapshot_path: Path,
    *,
    visible: list[str],
    invisible: list[str],
) -> None:
    """テスト用 ACL snapshot を書き出す。"""
    snapshot_path.write_text(
        json.dumps(
            {
                "visible_feature_names": visible,
                "invisible_feature_names": invisible,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_visible_only_wiki_passes(tmp_path: Path, script_path: Path) -> None:
    """visible 機能名のみ含む Wiki は exit 0 / leakage なし。"""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "feature_a.md").write_text(
        "# 機能A\n\n本機能の説明。",
        encoding="utf-8",
    )

    snapshot = tmp_path / "acl.json"
    _write_snapshot(
        snapshot,
        visible=["機能A"],
        invisible=["機能X"],
    )

    code, parsed = _run_script(script_path, wiki, snapshot)
    assert code == 0
    assert parsed["leakage_count"] == 0
    assert parsed["files_scanned"] == 1


def test_invisible_feature_name_leakage_fails(
    tmp_path: Path, script_path: Path
) -> None:
    """invisible 機能名が混入したら exit 1 + name_hash で報告。"""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    invisible_name = "極秘機能Z"
    (wiki / "leaked.md").write_text(
        f"# 公開ページ\n\nこのページに `{invisible_name}` の参照が混ざっている。",
        encoding="utf-8",
    )

    snapshot = tmp_path / "acl.json"
    _write_snapshot(
        snapshot,
        visible=["機能A"],
        invisible=[invisible_name],
    )

    code, parsed = _run_script(script_path, wiki, snapshot)
    assert code == 1
    assert parsed["leakage_count"] == 1
    leak = next(iter(parsed["leakages"]))  # type: ignore[arg-type]
    assert isinstance(leak, dict)
    # 出力に平文機能名が含まれていないこと (NFR-S-20)
    assert "極秘機能" not in json.dumps(parsed, ensure_ascii=False)
    # name_hash は 16 hex chars
    assert isinstance(leak["name_hash"], str)
    assert len(leak["name_hash"]) == 16
    assert leak["occurrences"] >= 1


def test_nfkc_variant_invisible_is_detected(
    tmp_path: Path, script_path: Path
) -> None:
    """NFKC 異形 (全角英字) で書かれた invisible でも検出される。"""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    # 全角 ABC = U+FF21 U+FF22 U+FF23。NFKC で半角 'ABC' に正規化される
    full_width_name = "ＡＢＣ機能"  # NFKC で ABC機能 になる
    (wiki / "page.md").write_text(
        f"アーカイブ: {full_width_name} の旧版。",
        encoding="utf-8",
    )

    snapshot = tmp_path / "acl.json"
    _write_snapshot(
        snapshot,
        visible=[],
        invisible=["ABC機能"],  # 半角で登録、ファイルは全角
    )

    code, parsed = _run_script(script_path, wiki, snapshot)
    assert code == 1
    assert parsed["leakage_count"] >= 1


def test_missing_wiki_root_returns_2(tmp_path: Path, script_path: Path) -> None:
    """wiki-root 不在は exit 2 (入力エラー)。"""
    snapshot = tmp_path / "acl.json"
    _write_snapshot(snapshot, visible=[], invisible=[])
    code, _ = _run_script(script_path, tmp_path / "nonexistent_wiki", snapshot)
    assert code == 2
