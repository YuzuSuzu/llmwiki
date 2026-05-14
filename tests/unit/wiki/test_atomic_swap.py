"""``wiki.atomic_swap`` の単体テスト (T11 Phase 5)。

検証観点:
    - tmp → rename で最終内容のみが現れる (半生成不可視)。
    - 既存ファイルを上書きできる。
    - 親ディレクトリ未作成でも mkdir される。
    - 書込失敗時に tmp が残らない (リーク防止)。
    - append_log_line が改行付きで蓄積する。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from feature_locator.wiki.atomic_swap import (
    TMP_SUFFIX,
    append_log_line,
    atomic_write,
)


def test_atomic_write_creates_target_and_no_tmp_remains(tmp_path: Path) -> None:
    """正常系: 出力後 tmp ファイルが残らない。"""
    target = tmp_path / "wiki" / "features" / "001_foo.md"
    written = atomic_write(target, "hello world")
    assert written == target
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == "hello world"
    tmp = target.parent / (target.name + TMP_SUFFIX)
    assert not tmp.exists(), "tmp file must not leak after success"


def test_atomic_write_overwrites_existing_file(tmp_path: Path) -> None:
    """上書きできる (古い内容が消える)。"""
    target = tmp_path / "out.md"
    target.write_text("old", encoding="utf-8")
    atomic_write(target, "new")
    assert target.read_text(encoding="utf-8") == "new"


def test_atomic_write_unicode_roundtrip(tmp_path: Path) -> None:
    """UTF-8 日本語/絵文字相当の Unicode が壊れない。"""
    target = tmp_path / "page.md"
    content = "# 機能: 発注機能\n- alias: 発注 / 注文\n"
    atomic_write(target, content)
    assert target.read_bytes() == content.encode("utf-8")


def test_atomic_write_rejects_non_path() -> None:
    """``target`` が ``Path`` でない場合 TypeError。"""
    with pytest.raises(TypeError):
        atomic_write("not-a-path", "x")  # type: ignore[arg-type]


def test_atomic_write_rejects_none_content(tmp_path: Path) -> None:
    """``content=None`` で ValueError。"""
    with pytest.raises(ValueError):
        atomic_write(tmp_path / "x.md", None)  # type: ignore[arg-type]


def test_atomic_write_cleans_up_tmp_on_replace_failure(tmp_path: Path) -> None:
    """rename 失敗時に tmp ファイルが削除される (リーク防止)。"""
    target = tmp_path / "out.md"

    def failing_replace(_tmp: Path, _target: Path) -> None:
        raise OSError("simulated replace failure")

    with pytest.raises(OSError):
        atomic_write(target, "x", replace_func=failing_replace)

    tmp = target.parent / (target.name + TMP_SUFFIX)
    assert not tmp.exists(), "tmp file must be cleaned up after replace failure"
    assert not target.exists(), "target must not be created when replace fails"


def test_atomic_write_partial_write_not_observable(tmp_path: Path) -> None:
    """並行リーダ視点: rename 前は target を観測できない (半生成不可視)。

    write_func で「target に直接書き始めたが完了しない」状況を模擬しても、
    atomic_write は tmp を経由するので target は出現しない。
    """
    target = tmp_path / "out.md"

    def partial_writer(tmp: Path, data: bytes) -> None:
        # tmp に途中まで書く
        tmp.write_bytes(data[: len(data) // 2])
        # この瞬間に reader が target を見ても何も無いはず
        assert not target.exists()
        raise OSError("simulated write failure mid-way")

    with pytest.raises(OSError):
        atomic_write(target, "abcdefgh", write_func=partial_writer)
    assert not target.exists()
    tmp = target.parent / (target.name + TMP_SUFFIX)
    assert not tmp.exists()


def test_append_log_line_appends_lines(tmp_path: Path) -> None:
    """``append_log_line`` で複数行が累積する。"""
    log_path = tmp_path / "log.md"
    append_log_line(log_path, "first")
    append_log_line(log_path, "second\n")  # 末尾改行ありでも 1 行扱い
    text = log_path.read_text(encoding="utf-8")
    assert text.splitlines() == ["first", "second"]


def test_atomic_write_replace_uses_same_directory(tmp_path: Path) -> None:
    """tmp は target と同じディレクトリに作られる (異 FS 跨ぎ回避)。"""
    captured: dict[str, Path] = {}

    def custom_writer(tmp: Path, data: bytes) -> None:
        captured["tmp"] = tmp
        tmp.write_bytes(data)

    def custom_replace(tmp: Path, target: Path) -> None:
        os.replace(tmp, target)

    target = tmp_path / "nested" / "dir" / "out.md"
    atomic_write(target, "ok", write_func=custom_writer, replace_func=custom_replace)
    assert captured["tmp"].parent == target.parent
