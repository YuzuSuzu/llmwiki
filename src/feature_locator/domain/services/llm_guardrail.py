"""LLM Pre/Post-condition guardrail (T14 Phase 8 / AC-05b / NFR-S-20)。

責務:
    - ``verify_pre``: LLM 送信前、構造化検索結果に「ユーザに不可視な
      feature_id / file_id / path」が含まれていないことを保証する。
    - ``verify_post``: LLM 回答後、回答テキスト中に不可視な機能名 / path /
      file_name が出現していないことを保証する。違反時は呼出側 (AskService)
      で **全体破棄 + 汎用エラー + リトライ禁止** (AC-05b.3)。

domain 層の純粋関数として実装し、infrastructure / db に依存しない。
import-linter ``domain_purity`` 契約に従う。

参照:
    - doc/output/01_requirements.md v1.0 AC-05b / NFR-S-11 / NFR-S-20
    - doc/output/02_functional_design.md v0.4 §4.10
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from feature_locator.domain.models.llm import (
    LlmGuardrailResult,
    LlmRequest,
    LlmResponse,
)

logger = logging.getLogger(__name__)

#: 機能名候補を識別する接尾辞 (NFR-S-20 機密扱い)。
#:
#: R1-C-4: ひらがな機能名 (例 ``ちゅうもん処理``) や英数字機能名
#: (例 ``OrderAPI``) を取り逃さないよう、サフィックスは保守的に拡張する。
#: ``サービス`` / ``モジュール`` / ``コンポーネント`` を追加。
_FEATURE_NAME_SUFFIXES: tuple[str, ...] = (
    "機能",
    "画面",
    "API",
    "処理",
    "要件",
    "バッチ",
    "帳票",
    "サービス",
    "モジュール",
    "コンポーネント",
)

#: 機能名候補抽出用 regex (R1-C-4 強化版、メイン)。
#:
#: prefix 文字種は「CJK 漢字 + alphanumeric + 長音 + カタカナ」のみ。
#: ひらがな (助詞 ``と / の / を`` 等) を **意図的に除外** することで、
#: 複数機能名連結文 (例 ``在庫管理機能と売上管理機能``) でも個別検出
#: できる。greedy 最大長は 20 文字。
_FEATURE_NAME_PATTERN: re.Pattern[str] = re.compile(
    r"[A-Za-z0-9_一-龥ァ-ヶー]{1,20}(?:"
    + "|".join(_FEATURE_NAME_SUFFIXES)
    + ")"
)

#: ひらがな主体の機能名候補抽出用 regex (R1-C-4 / R2-C-1 修正)。
#:
#: 例: ``ちゅうもん処理`` / ``おしらせ機能``。
#: prefix を ひらがな 2 文字以上 (連結文の単一助詞 ``と`` ``の`` を弾く) に
#: 限定し、``finditer`` で個別位置に match させる。
#:
#: R2-C-1: 旧実装の lookbehind ``(?<![と|の|は|を|が|に|で|から|まで])`` は
#: 「文字クラス」として解釈され `|` / `か` / `ら` / `ま` / `で` の単独文字を
#: 集合として除外するだけだった。正しい「直前が助詞でない」意味の連鎖
#: lookbehind を 1 文字単位で複数記述する (標準 ``re`` モジュールは
#: 固定長 lookbehind のみ可。``から`` ``まで`` 等の 2 文字助詞は
#: ``verify_post`` 内のポスト処理 (``_starts_with_particle``) で除外する)。
_HIRAGANA_FEATURE_PATTERN: re.Pattern[str] = re.compile(
    r"(?<!と)(?<!の)(?<!は)(?<!を)(?<!が)(?<!に)(?<!で)(?<!も)(?<!や)"
    r"[ぁ-ん]{2,20}(?:"
    + "|".join(_FEATURE_NAME_SUFFIXES)
    + ")"
)

#: 2 文字助詞 (``から`` / ``まで`` 等) でひらがな機能名候補が始まる場合に
#: 除外するためのチェックリスト (R2-C-1)。
_TWO_CHAR_PARTICLE_PREFIXES: tuple[str, ...] = ("から", "まで", "より", "への", "での")

#: zero-width / 結合文字を除去するための regex (R2-C-1 / R2-N-2)。
#: 全角文字経由バイパス + 結合文字経由バイパスを共通の事前処理で抑止する。
_ZERO_WIDTH_PATTERN: re.Pattern[str] = re.compile(
    r"[​-‏‪-‮⁠-⁤﻿]"
)


def _normalize_text(text: str) -> str:
    """LLM 回答テキストを Post 検証用に正規化する (R2-C-1)。

    1. ``NFKC`` で全角英数 / 半角カナ / 合字を canonical 形に統一。
    2. zero-width / 双方向制御文字を除去。
    """
    if not text:
        return ""
    return _ZERO_WIDTH_PATTERN.sub("", unicodedata.normalize("NFKC", text))

#: 機能名候補と判定する prefix 部分一致の最小長 (R1-C-4)。
#:
#: 部分一致 (``name in candidate``) を許容する場合に、可視機能名側が
#: 1〜2 文字の短い文字列 (例 ``在`` / ``Or``) だと無関係な機能名候補が
#: 誤通過 (false negative) するリスクがある。3 文字以上 + 包含位置が
#: prefix (先頭一致) であることを要求する。
_MIN_PARTIAL_MATCH_LEN: int = 3

#: パス候補抽出用 regex (Windows / UNC / POSIX をカバー)。
#: ``MaskingFilter`` と整合する保守的なパターン。
_PATH_PATTERN: re.Pattern[str] = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/]|/)[^\s\"'`<>|]{1,260}"
)

#: ファイル名候補抽出用 regex (拡張子 .md .pdf .docx .xlsx .pptx .txt .csv)。
_FILE_NAME_PATTERN: re.Pattern[str] = re.compile(
    r"[\w一-龥ぁ-んァ-ンー._-]{1,80}\.(?:md|pdf|docx?|xlsx?|pptx?|txt|csv)",
    re.IGNORECASE,
)


def _visible_paths(structured_results: Iterable[dict[str, Any]]) -> set[str]:
    """構造化検索結果から「ユーザに可視と確定している」path 集合を抽出する。"""
    paths: set[str] = set()
    for r in structured_results:
        p = r.get("path")
        if isinstance(p, str) and p:
            paths.add(p)
    return paths


def _visible_file_names(structured_results: Iterable[dict[str, Any]]) -> set[str]:
    """構造化検索結果から「ユーザに可視と確定している」ファイル名集合を抽出する。"""
    names: set[str] = set()
    for r in structured_results:
        n = r.get("file_name")
        if isinstance(n, str) and n:
            names.add(n.lower())
    return names


def _visible_canonical_names(
    structured_results: Iterable[dict[str, Any]],
) -> set[str]:
    """構造化検索結果から「ユーザに可視と確定している」機能名集合を抽出する。

    R2-C-1: NFKC 正規化を適用し、全角英数で登録された機能名が回答側
    (LLM 正規化後の半角形) と一致するようにする。
    """
    names: set[str] = set()
    for r in structured_results:
        n = r.get("canonical_name")
        if isinstance(n, str) and n:
            names.add(unicodedata.normalize("NFKC", n))
    return names


def _starts_with_particle(text: str, start: int) -> bool:
    """マッチ先頭直前が 2 文字助詞 (``から`` 等) かを判定 (R2-C-1)。

    標準 ``re`` の固定長 lookbehind では表現できない 2 文字助詞分の除外を
    マッチ後のポスト処理で実施する。``start`` が 2 未満なら助詞は存在し得ない。
    """
    if start < 2:
        return False
    prev = text[start - 2 : start]
    return prev in _TWO_CHAR_PARTICLE_PREFIXES


class LlmGuardrail:
    """LLM 入出力の可視性検証 (Pre + Post)。

    Notes:
        本クラスは状態を持たないため、application 層から都度 new でも
        singleton でも構わない (AskService では DI で渡す)。
    """

    def verify_pre(self, request: LlmRequest) -> LlmGuardrailResult:
        """送信前検証。

        ルール:
            - structured_results 中の ``feature_id`` は ``visible_feature_ids``
              に含まれること。
            - structured_results 中の ``file_id`` は ``visible_file_ids``
              に含まれること。
            - ``path`` フィールドが ACL 越境していないか後段で検査するため
              本検証では feature_id / file_id 整合に集中する。

        Args:
            request: 確定済 ``LlmRequest``。

        Returns:
            ``LlmGuardrailResult``。
        """
        violated: list[str] = []
        reasons: list[str] = []
        visible_features = request.visible_feature_ids
        visible_files = request.visible_file_ids

        for idx, item in enumerate(request.structured_results):
            fid_raw = item.get("feature_id")
            if isinstance(fid_raw, int) and fid_raw not in visible_features:
                violated.append(f"feature_id={fid_raw}")
                reasons.append(
                    f"structured_results[{idx}].feature_id={fid_raw} not visible"
                )
            file_id_raw = item.get("file_id")
            if isinstance(file_id_raw, int) and file_id_raw not in visible_files:
                violated.append(f"file_id={file_id_raw}")
                reasons.append(
                    f"structured_results[{idx}].file_id={file_id_raw} not visible"
                )

        if violated:
            logger.warning(
                "llm guardrail pre failed",
                extra={
                    "violated_count": len(violated),
                    "sid": request.requesting_sid,
                },
            )
            return LlmGuardrailResult(
                ok=False,
                violated_keys=tuple(violated),
                reason="; ".join(reasons),
            )
        return LlmGuardrailResult(ok=True)

    def verify_post(
        self, response: LlmResponse, request: LlmRequest
    ) -> LlmGuardrailResult:
        """回答後検証。

        ルール (NFR-S-20 + AC-05b.3):
            - 機能名候補 (接尾辞ヒット) が抽出され、かつ
              「structured_results に含まれていない」かつ
              「visible_canonical_names に含まれていない」ものは違反扱い。
            - path / file_name は structured_results に出現したものだけ許可。
            - 全体破棄前提なので、1 件でも違反したら ``ok=False``。

        Args:
            response: ``LlmResponse``。
            request: 元 ``LlmRequest``。

        Returns:
            ``LlmGuardrailResult``。
        """
        # R2-C-1: 全角英数 / 半角カナ / 合字 / zero-width 経由のバイパスを
        # 抑止するため、Post 検証の入口で NFKC + zero-width 除去を必ず適用。
        text = _normalize_text(response.answer or "")
        if not text:
            return LlmGuardrailResult(ok=True)

        visible_paths = _visible_paths(request.structured_results)
        visible_files = _visible_file_names(request.structured_results)
        visible_names = _visible_canonical_names(request.structured_results)

        violated: list[str] = []
        reasons: list[str] = []

        # 1) 機能名候補 (CJK / Alphanumeric / カタカナ)
        #
        # R1-C-4: 部分一致を「prefix 一致 + 最小長 _MIN_PARTIAL_MATCH_LEN」に
        # 限定する。短い canonical_name (例 ``在``) が visible に含まれる
        # ケースで無関係な機能名候補が誤通過する偽陰性を防ぐ。
        seen_candidates: set[str] = set()
        for match in _FEATURE_NAME_PATTERN.finditer(text):
            candidate_full = match.group(0)
            seen_candidates.add(candidate_full)
            if candidate_full in visible_names:
                continue
            if any(
                name
                and len(name) >= _MIN_PARTIAL_MATCH_LEN
                and candidate_full.startswith(name)
                for name in visible_names
            ):
                continue
            violated.append(f"feature_name={candidate_full}")
            reasons.append(f"answer contains unknown feature name '{candidate_full}'")

        # 1b) ひらがな主体の機能名候補 (R1-C-4 / R2-C-1)。
        # メインパターンが ひらがなを除外しているため別パスで補完する。
        # 2 文字助詞 ``から`` ``まで`` 等で始まる場合はマッチ位置から除外する
        # (固定長 lookbehind で表現不能のためポスト処理で判定)。
        for match in _HIRAGANA_FEATURE_PATTERN.finditer(text):
            if _starts_with_particle(text, match.start()):
                continue
            candidate_full = match.group(0)
            if candidate_full in seen_candidates:
                continue
            seen_candidates.add(candidate_full)
            if candidate_full in visible_names:
                continue
            # ひらがな候補は前方に助詞が連結する可能性があるため、
            # ``startswith`` だけでなく ``endswith`` (可視名がマッチの末尾)
            # も許可する (R2-C-1: ``からちゅうもん処理`` で可視 ``ちゅうもん処理``)。
            if any(
                name
                and len(name) >= _MIN_PARTIAL_MATCH_LEN
                and (
                    candidate_full.startswith(name)
                    or candidate_full.endswith(name)
                )
                for name in visible_names
            ):
                continue
            violated.append(f"feature_name={candidate_full}")
            reasons.append(
                f"answer contains unknown feature name '{candidate_full}'"
            )

        # 2) path: structured_results が path フィールドを 1 つでも持つ場合のみ検証
        # (持たない場合は検証材料が無いため skip、NFR-S-20 は機能名検証で担保)
        #
        # R1-C-4: visible_paths は Windows ``\\`` と POSIX ``/`` 表記が混在
        # しうるため、比較前に区切り文字を正規化する。
        if visible_paths:
            normalized_visible = {p.replace("\\", "/") for p in visible_paths}
            for match in _PATH_PATTERN.finditer(text):
                candidate = match.group(0)
                if candidate.replace("\\", "/") in normalized_visible:
                    continue
                violated.append(f"path={candidate}")
                reasons.append(
                    f"answer contains undisclosed path '{candidate}'"
                )

        # 3) file_name (拡張子付き): structured_results が file_name を持つ場合のみ検証
        if visible_files:
            for match in _FILE_NAME_PATTERN.finditer(text):
                candidate = match.group(0).lower()
                if candidate in visible_files:
                    continue
                violated.append(f"file_name={candidate}")
                reasons.append(
                    f"answer contains undisclosed file name '{candidate}'"
                )

        if violated:
            logger.warning(
                "llm guardrail post failed",
                extra={
                    "violated_count": len(violated),
                    "sid": request.requesting_sid,
                },
            )
            return LlmGuardrailResult(
                ok=False,
                violated_keys=tuple(violated),
                reason="; ".join(reasons),
            )
        return LlmGuardrailResult(ok=True)


__all__ = ["LlmGuardrail"]
