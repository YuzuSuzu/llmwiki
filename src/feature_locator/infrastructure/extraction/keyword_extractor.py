"""キーワード辞書ベースの機能名抽出 (T09 Phase 3)。

``config/dict/general.yaml`` の ``feature_suffixes``
(機能/画面/API/処理/要件/バッチ/帳票/サービス) を後方接尾辞として、
直前の名詞句を機能名候補として抽出する。

設計方針:
- 正規表現 1 本で本文をスキャンし、接尾辞ごとに前 N 文字を candidate に。
- 表記揺れ正規化:
  * 全角/半角スペース、タブ → 単一半角スペースに圧縮。
  * 連続ハイフン / 中点を 1 つにまとめる。
  * 末尾の ``の`` / 助詞は剥がす (例 "発注の機能" → "発注機能" 化はしない、
    本 MVP では candidate そのまま採用、正規化は別ジョブ責務)。
- スニペット (AC-01.4): canonical_name を中心に前後 ``EXTRACT_WINDOW_CHARS``
  程度を含む 300 文字以内。改行は半角スペースに圧縮。
- 重複排除: (canonical_name, position) で OrderedDict 風に dedup。

NFR-S-14: ロガーには path / canonical_name を直接出さず ``extra`` キー経由。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Final

import yaml

from feature_locator.domain.models.feature import ExtractedFeature

logger = logging.getLogger(__name__)

#: スニペット最大長 (AC-01.4)。
MAX_SNIPPET_CHARS: Final[int] = 300

#: 接尾辞 1 個あたり遡って取得する最大文字数 (機能名 + 直前空白)。
EXTRACT_WINDOW_CHARS: Final[int] = 10

#: 機能名の最小長 (1 文字は誤検知が多すぎる)。
MIN_FEATURE_NAME_LEN: Final[int] = 2

#: 機能名の最大長 (50 文字超は誤検知扱い)。
MAX_FEATURE_NAME_LEN: Final[int] = 50

#: スニペット片側の前後文脈 (中央寄せ用)。
SNIPPET_SIDE_CHARS: Final[int] = (MAX_SNIPPET_CHARS - 20) // 2

#: 機能名の前にあると剥がす助詞 / 接続語。
_PARTICLE_PREFIXES: Final[tuple[str, ...]] = ("の", "や", "と", "・")


def _load_feature_suffixes(dict_path: Path) -> tuple[str, ...]:
    """``general.yaml`` から ``feature_suffixes`` を読み込む。

    Args:
        dict_path: 辞書 YAML パス。

    Returns:
        接尾辞のタプル (定義順を保持、長い順にソート済)。

    Raises:
        FileNotFoundError: dict_path が無い。
        ValueError: feature_suffixes が無い / 空。
    """
    if not dict_path.is_file():
        raise FileNotFoundError(f"dictionary file not found: {dict_path}")
    with dict_path.open("r", encoding="utf-8") as fp:
        raw = yaml.safe_load(fp)
    if not isinstance(raw, dict):
        raise ValueError(f"dictionary YAML root must be a mapping: {dict_path}")
    suffixes = raw.get("feature_suffixes") or []
    if not suffixes:
        raise ValueError(f"feature_suffixes is empty in {dict_path}")
    # 長い接尾辞を優先 (例 "サービス" を "ス" に潰さない)
    return tuple(sorted({str(s) for s in suffixes if s}, key=len, reverse=True))


def _normalize_alias(raw: str) -> str:
    """機能名候補の表記揺れを正規化する。

    - 全角空白 / タブ → 単一半角スペース
    - 連続スペース / 各種ハイフン → ASCII ``-``
    - 中点系統一
    - 先頭助詞 (``の`` ``や`` ``と`` ``・``) を剥がす
    - 前後の trim
    """
    s = raw.replace("　", " ").replace("\t", " ")  # 全角空白
    s = re.sub(r"\s+", " ", s)
    # 各種ハイフン (HYPHEN, NON-BREAKING HYPHEN, FIGURE DASH, EN/EM/HORIZONTAL DASH, 長音符)
    s = re.sub("[-‐‑‒–—―ー]+", "-", s)  # noqa: RUF001
    s = re.sub("[・･]+", "・", s)  # 中点 / 半角中点 → 全角中点
    s = s.strip()
    while s and s[0] in _PARTICLE_PREFIXES:
        s = s[1:].lstrip()
    return s


def _build_snippet(body: str, hit_start: int, hit_end: int) -> str:
    """機能名を中央付近にしたスニペットを切り出す。

    Args:
        body: 本文全体。
        hit_start: 機能名先頭オフセット。
        hit_end: 機能名末尾 (含まない)。

    Returns:
        300 文字以内のスニペット (改行は半角スペース化)。
    """
    if not body:
        return ""
    center = (hit_start + hit_end) // 2
    start = max(0, center - SNIPPET_SIDE_CHARS)
    end = min(len(body), start + MAX_SNIPPET_CHARS)
    snippet = body[start:end]
    snippet = re.sub(r"\s+", " ", snippet).strip()
    return snippet[:MAX_SNIPPET_CHARS]


class KeywordFeatureExtractor:
    """接尾辞辞書ベースの ``FeatureExtractor`` 実装。

    使い方::

        ex = KeywordFeatureExtractor.from_dict_path(Path("config/dict/general.yaml"))
        for ef in ex.extract(body, file_path=Path("a.md")):
            print(ef.canonical_name)
    """

    def __init__(self, *, feature_suffixes: tuple[str, ...]) -> None:
        """Args:
            feature_suffixes: 接尾辞のタプル (長い順)。
        """
        if not feature_suffixes:
            raise ValueError("feature_suffixes must not be empty")
        self._suffixes = tuple(feature_suffixes)
        # 名詞っぽい文字: カタカナ / 漢字 / 英数字 / アンダースコア / ハイフン / 中点
        # ひらがな・記号 (助詞や句読点) は名詞境界として弾く →
        # 「本システムは発注機能」のような誤抽出を防ぐ。
        # 漢字: 一般 U+4E00-U+9FFF + CJK 拡張 A U+3400-U+4DBF
        # カタカナ: U+30A0-U+30FF + 半角カナ U+FF65-U+FF9F
        # 注: ruff RUF001 は意図的に許容 (U+30A0 はカタカナブロック先頭の正規文字)。
        prefix_class = (
            "[A-Za-z0-9_゠-ヿ一-鿿㐀-䶿･-ﾟ"  # noqa: RUF001
            r"\-"
            "・]"  # 全角中点
        )
        boundary_class = (
            "[^A-Za-z0-9_゠-ヿ一-鿿㐀-䶿･-ﾟ"  # noqa: RUF001
            r"\-"
            "・]"
        )
        suffix_alt = "|".join(re.escape(s) for s in self._suffixes)
        # 直前境界条件: 名詞っぽくない文字 (助詞・句読点・空白) or 行頭。
        self._pattern = re.compile(
            rf"(?:^|(?<={boundary_class}))"
            rf"({prefix_class}{{{MIN_FEATURE_NAME_LEN},{EXTRACT_WINDOW_CHARS}}})"
            rf"({suffix_alt})"
        )

    @classmethod
    def from_dict_path(cls, dict_path: Path) -> KeywordFeatureExtractor:
        """``general.yaml`` から生成するファクトリ。"""
        suffixes = _load_feature_suffixes(dict_path)
        return cls(feature_suffixes=suffixes)

    def extract(
        self,
        text: str,
        *,
        file_path: Path,
        sheet_name: str | None = None,
    ) -> Iterable[ExtractedFeature]:
        """本文から機能名候補を抽出する。

        Args:
            text: Markdown 化済本文。
            file_path: 抽出元 (ログ用、snippet には含めない)。
            sheet_name: Excel シート名 (未使用、API 互換性のみ)。

        Returns:
            ``ExtractedFeature`` の list (生成順 = 出現順)。重複排除済。
        """
        if not text:
            return []
        seen: set[tuple[str, int]] = set()
        results: list[ExtractedFeature] = []
        for match in self._pattern.finditer(text):
            prefix = match.group(1)
            suffix = match.group(2)
            candidate_raw = f"{prefix}{suffix}"
            canonical = _normalize_alias(candidate_raw)
            if not self._is_valid_name(canonical):
                continue
            position = match.start()
            key = (canonical, position)
            if key in seen:
                continue
            seen.add(key)
            snippet = _build_snippet(text, match.start(), match.end())
            results.append(
                ExtractedFeature(
                    canonical_name=canonical,
                    alias=candidate_raw,
                    snippet=snippet,
                    position=position,
                    source="rule",
                )
            )
        logger.debug(
            "keyword extract done",
            extra={"path_key": str(file_path), "hits": len(results)},
        )
        return results

    @staticmethod
    def _is_valid_name(name: str) -> bool:
        """長さ範囲 + 数字単独でない、を検査する。"""
        if not (MIN_FEATURE_NAME_LEN <= len(name) <= MAX_FEATURE_NAME_LEN):
            return False
        # 数字 / 記号のみは弾く (誤検知抑制)
        if name.isdigit():
            return False
        return True
