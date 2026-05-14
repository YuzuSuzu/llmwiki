"""ファイル名命名規約スコアの算出 (T10 Phase 4)。

``_最新`` / ``_latest`` / ``_v3`` / ``_v2`` / ``_v1`` / ``_old`` の接尾辞を
拾い、代表ファイル選定 (FR-27) で使うスコアを返す。

出典:
- doc/output/08_feature_extraction_example.md v0.2 (代表ファイル選定の重み)
- doc/output/02_functional_design.md v0.4 §4.2

ランクは外部辞書 (``config/dict/general.yaml`` の ``naming_rank``) で
上書きできる。辞書に該当キーが無い場合は組み込み既定を使う。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Final

import yaml

logger = logging.getLogger(__name__)

#: 命名ランク既定 (高いほど「最新」とみなす)。
DEFAULT_NAMING_RANK: Final[dict[str, float]] = {
    "_最新": 1.0,
    "_latest": 1.0,
    "_v3": 0.8,
    "_v2": 0.6,
    "_v1": 0.4,
    "_old": 0.2,
}

#: パターンに一致しなかったファイルのスコア。
NO_MATCH_SCORE: Final[float] = 0.0

#: ``_v<n>`` 自動マッチ用パターン (n>=1)。
_VERSION_PATTERN: re.Pattern[str] = re.compile(r"_v(?P<num>\d+)$", re.IGNORECASE)


def _normalize_stem(file_name: str) -> str:
    """ファイル名から拡張子を取り除き、英字を lower-case 化した文字列を返す。

    Args:
        file_name: ``files.file_name`` (拡張子付き想定)。

    Returns:
        正規化済の stem。
    """
    stem = Path(file_name).stem
    return stem.strip().lower()


def _auto_version_score(stem: str) -> float | None:
    """``_v<n>`` 接尾辞から自動計算したスコアを返す (なければ None)。

    Args:
        stem: ``_normalize_stem`` 出力。

    Returns:
        スコアまたは None。
    """
    m = _VERSION_PATTERN.search(stem)
    if m is None:
        return None
    try:
        num = int(m.group("num"))
    except ValueError:
        return None
    if num <= 0:
        return None
    # v1 = 0.4 / v2 = 0.6 / v3 = 0.8 / v4+ = 0.9 上限
    base = 0.2 + 0.2 * num
    return min(base, 0.9)


class NamingScorer:
    """``RepresentativeSelector`` 用の命名スコア算出器。

    使い方::

        scorer = NamingScorer.from_dict_path(Path("config/dict/general.yaml"))
        scorer.score_name("仕様書_最新.docx")  # -> 1.0
    """

    def __init__(self, *, naming_rank: dict[str, float] | None = None) -> None:
        """初期化。

        Args:
            naming_rank: suffix → score のマッピング (上書き優先)。
                None なら ``DEFAULT_NAMING_RANK`` を使う。
        """
        merged: dict[str, float] = dict(DEFAULT_NAMING_RANK)
        if naming_rank:
            for k, v in naming_rank.items():
                if not isinstance(k, str) or not k:
                    continue
                try:
                    merged[k.lower()] = float(v)
                except (TypeError, ValueError):
                    logger.warning(
                        "naming_rank invalid entry",
                        extra={"key": k},
                    )
        # 長い接尾辞を優先 (例: ``_latest`` を ``_l`` に潰さない)
        self._ranks: tuple[tuple[str, float], ...] = tuple(
            sorted(merged.items(), key=lambda kv: len(kv[0]), reverse=True)
        )

    @classmethod
    def from_dict_path(cls, dict_path: Path) -> NamingScorer:
        """``general.yaml`` の ``naming_rank`` キーから生成する。

        Args:
            dict_path: 辞書 YAML パス。

        Returns:
            ``NamingScorer`` インスタンス。
        """
        if not dict_path.is_file():
            logger.info(
                "naming_rank dict not found; using defaults",
                extra={"path": str(dict_path)},
            )
            return cls()
        try:
            with dict_path.open("r", encoding="utf-8") as fp:
                raw = yaml.safe_load(fp)
        except (OSError, yaml.YAMLError) as exc:
            logger.warning(
                "naming_rank yaml load failed; using defaults",
                extra={"path": str(dict_path), "error": str(exc)},
            )
            return cls()
        if not isinstance(raw, dict):
            return cls()
        ranks = raw.get("naming_rank")
        if isinstance(ranks, dict):
            return cls(naming_rank={str(k): float(v) for k, v in ranks.items()})
        return cls()

    def score_name(self, file_name: str) -> float:
        """ファイル名 1 件のスコアを返す。

        Args:
            file_name: ``files.file_name`` 想定 (拡張子付き)。

        Returns:
            0.0〜1.0 のスコア。マッチしなければ ``NO_MATCH_SCORE``。
        """
        if not file_name:
            return NO_MATCH_SCORE
        stem = _normalize_stem(file_name)
        if not stem:
            return NO_MATCH_SCORE
        # 1. 明示辞書を最優先 (長い順)。
        for suffix, score in self._ranks:
            if stem.endswith(suffix):
                return float(score)
        # 2. ``_v<n>`` 自動推論。
        auto = _auto_version_score(stem)
        if auto is not None:
            return auto
        return NO_MATCH_SCORE


__all__ = ["DEFAULT_NAMING_RANK", "NO_MATCH_SCORE", "NamingScorer"]
