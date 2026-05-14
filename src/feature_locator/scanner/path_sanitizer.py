r"""ソースパス → 変換後 ``.md`` ファイル名サニタイズ (T08 Phase 2)。

ADR-016 (Office staging) と要件 R-20 (UNC パスサニタイズ) に従い、
``\\server\share\foo\bar.xlsx`` のような UNC / ローカルパスを Windows
ファイル名として安全な ``.md`` ファイル名に変換する。

設計:
- 元拡張子は捨てて ``.md`` 単独 (``foo.xlsx.md`` のような重複を作らない)。
- パス区切り (``\``, ``/``) は ``_`` に置換。
- 駆動文字 ``C:`` は ``c`` に正規化。UNC 先頭 ``\\`` は ``unc_`` プレフィクス。
- 日本語ファイル名は NFC 正規化して保持 (Windows NTFS 互換)。
- Windows 予約文字 ``< > : " | ? *`` は ``_`` に置換。
- 200 文字超過時は ``sha256[:16]`` ハッシュへ短縮 (衝突回避)。

参照:
- 01_requirements.md v1.0 R-20 (UNC sanitize)
- 02_functional_design.md v0.4 §4.7
"""

from __future__ import annotations

import hashlib
import re
import string
import unicodedata
from pathlib import Path

#: ファイル名 (拡張子を除いた基底部) の最大長。
MAX_FILENAME_LENGTH: int = 200

#: ハッシュ短縮時に使う sha256 hex の先頭バイト数。
PATH_HASH_LENGTH: int = 16

#: Windows ファイル名で禁止される文字 (``\\`` ``/`` ``:`` 以外も含む)。
_FORBIDDEN_CHARS: re.Pattern[str] = re.compile(r'[<>:"|?*\x00-\x1f]')

#: 連続する区切り文字を 1 つに圧縮するためのパターン。
_MULTI_UNDERSCORE: re.Pattern[str] = re.compile(r"_+")

#: ドライブレターとして許容する文字集合 (英字のみ、Windows 仕様準拠)。
_DRIVE_LETTERS: frozenset[str] = frozenset(string.ascii_letters)


def _normalize_unicode(text: str) -> str:
    """日本語等のサロゲートを NFC 正規化する。"""
    return unicodedata.normalize("NFC", text)


def _replace_separators(text: str) -> str:
    """パス区切り (``\\``, ``/``) を ``_`` に置換する。"""
    return text.replace("\\", "_").replace("/", "_")


def _strip_drive(text: str) -> str:
    """先頭の ``C:`` のような drive を ``c`` に正規化する。

    例: ``C:\\work\\foo`` → ``c_work_foo``。

    Notes:
        先頭 1 文字が英字 (Windows 仕様準拠) かつ 2 文字目が ``:`` のときのみ
        drive 扱いとする。``"1:foo"`` 等の不正入力を drive として誤認しない
        (Major-4 対応)。
    """
    if len(text) >= 2 and text[1] == ":" and text[0] in _DRIVE_LETTERS:
        return text[0].lower() + "_" + text[2:].lstrip("\\/")
    return text


def _strip_forbidden(text: str) -> str:
    """Windows ファイル名禁止文字 + 制御文字を ``_`` に置換する。"""
    return _FORBIDDEN_CHARS.sub("_", text)


def _compress_underscores(text: str) -> str:
    """連続する ``_`` を 1 つに圧縮し、先頭末尾の ``_`` を除去する。"""
    return _MULTI_UNDERSCORE.sub("_", text).strip("_")


def sanitize_to_md_filename(source_path: str) -> str:
    """``source_path`` を安全な ``.md`` ファイル名に変換する。

    Args:
        source_path: 変換元の絶対パス (UNC / ローカル両対応)。

    Returns:
        ``"<sanitized>.md"`` 形式のファイル名 (ディレクトリを含まない)。

    Raises:
        ValueError: 空文字列が渡された場合。
    """
    if not source_path:
        raise ValueError("source_path must not be empty")

    normalized = _normalize_unicode(source_path)

    # UNC 判定: ``\\server\share\...`` または ``//server/share/...``
    is_unc = normalized.startswith(("\\\\", "//"))
    if is_unc:
        # 先頭 2 文字 (``\\`` / ``//``) を ``unc_`` に置換
        stripped = normalized[2:]
        base = "unc_" + stripped
    else:
        base = _strip_drive(normalized)
        # ローカルでドライブ無しのケースには ``local_`` プレフィクスは不要
        if normalized[:1] in ("\\", "/"):
            base = "local_" + base.lstrip("\\/")
        elif (
            len(normalized) >= 2
            and normalized[1] == ":"
            and normalized[0] in _DRIVE_LETTERS
        ):
            base = "local_" + base

    # パス区切り → ``_``
    base = _replace_separators(base)
    # 元拡張子を捨てる: 最後の ``.`` 以降を削除 (拡張子が無い場合はそのまま)
    # ただし安全のため最後のセグメントの拡張子のみ削除
    last_dot = base.rfind(".")
    last_sep = base.rfind("_")
    if last_dot > last_sep and last_dot != -1:
        base = base[:last_dot]

    # 禁止文字 → ``_``
    base = _strip_forbidden(base)
    # 連続 ``_`` を 1 つに
    base = _compress_underscores(base)

    if not base:
        # 全部除去されたら ``unknown`` フォールバック
        base = "unknown"

    # 長すぎる場合は sha256 短縮 (NFR-S-14 / R-20: 機密フラグメント抑制)
    if len(base) > MAX_FILENAME_LENGTH:
        digest = hashlib.sha256(source_path.encode("utf-8", errors="replace")).hexdigest()
        prefix = base[: MAX_FILENAME_LENGTH - PATH_HASH_LENGTH - 1]
        prefix = prefix.rstrip("_")
        base = f"{prefix}_{digest[:PATH_HASH_LENGTH]}"

    return f"{base}.md"


def compute_output_path(source_path: str, raw_root: Path) -> Path:
    """``raw_root`` 配下の出力先 Path を組み立てる。

    Args:
        source_path: 変換元の絶対パス。
        raw_root: 出力ルート (例: ``state/raw/converted``)。
            型は ``Path`` を想定するが、後方互換で ``str`` も受理する。

    Returns:
        ``raw_root / <sanitized>.md``。
    """
    filename = sanitize_to_md_filename(source_path)
    # ``raw_root`` は ``Path`` を想定するが、呼出元由来の str も許容するため
    # ``Path()`` で正規化する (Minor-4 対応: 重複ラップではなく型ガードとして残す)。
    return Path(raw_root) / filename
