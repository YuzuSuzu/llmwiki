"""辞書候補語の AI 自動発見ジョブ (FR-35、要件 v1.0)。

スキャン後の集計フェーズで `other` カテゴリ多発フォルダから候補語を抽出し、
Codex CLI (external モード) または Azure OpenAI (embedded モード) に
分類提案を依頼する。提案結果は管理画面に蓄積、管理者が承認/拒否すると
``state/dict/business.dpapi`` 業務固有層に追加される (step-up MFA 必須)。

NFR-S-11 / NFR-S-20: LLM 送信内容は機密化 (フォルダ名・候補語のみ、本文スニペット不可)。
NFR-O-05 (1): 本番昇格時にも本ジョブを実行する。

⚠️ Phase 3 (T09) / Phase 9b (T15) で本実装。本ファイルは要件 v1.0 に対応する
   スケルトン (TypedDict / dataclass / Protocol のみ) で、関数本体は
   ``NotImplementedError`` を送出する。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CandidateExtractRequest:
    """候補抽出リクエスト。

    Attributes:
        folder_paths: ``other`` 多発フォルダのパス集合。
        threshold_other_ratio: ``other`` 比率がこの値以上のフォルダを対象とする。
        max_candidates: 1 回のジョブで抽出する最大候補語数。
    """

    folder_paths: tuple[str, ...]
    threshold_other_ratio: float = 0.3
    max_candidates: int = 50


@dataclass(frozen=True)
class DictionaryCandidate:
    """LLM から得た辞書候補語 1 件。

    Attributes:
        term: 候補語 (例: "発注書面", "顧客マスタ")。
        proposed_category: 提案カテゴリ (requirements/design/implementation/test/other)。
        confidence: LLM 信頼度 (0.0〜1.0)。
        rationale: LLM の提案理由 (最大 200 文字、機密語を含めない)。
        source_folders: 候補語が観測されたフォルダパス (機密語を含まない範囲)。
    """

    term: str
    proposed_category: str
    confidence: float
    rationale: str
    source_folders: tuple[str, ...]


@dataclass(frozen=True)
class ApprovalDecision:
    """管理者の承認/拒否決定。

    Attributes:
        candidate_id: candidate のシステム ID (audit_log と紐付け)。
        approved: True なら承認、False なら拒否。
        admin_user_id: 決定した管理者の user_id (audit_log 用)。
        decided_at: 決定時刻。
        step_up_session_token: step-up MFA 通過済トークン (FR-34、必須)。
    """

    candidate_id: int
    approved: bool
    admin_user_id: int
    decided_at: datetime
    step_up_session_token: str


class CandidateExtractor(Protocol):
    """``other`` カテゴリ多発フォルダから候補語を抽出する責務。

    Phase 3 (T09) で実装。FTS5 と feature_mentions を参照し、ファイル名・
    パスから頻出パターンを集計する (本文スニペットは送らない、NFR-S-20)。
    """

    def extract(self, request: CandidateExtractRequest) -> tuple[DictionaryCandidate, ...]:
        """候補語を抽出する。本文スニペットを LLM に送ってはならない。"""
        ...


class LLMProposer(Protocol):
    """候補語の分類カテゴリを LLM に提案させる責務。

    embedded モード: ``infrastructure.llm.AzureOpenAIAdapter`` を利用。
    external モード: Codex CLI 経由で ``tools/dict_discovery.py`` (将来) を呼出。
    """

    def propose(
        self, candidates: tuple[DictionaryCandidate, ...]
    ) -> tuple[DictionaryCandidate, ...]:
        """候補に proposed_category と confidence を付与して返す。"""
        ...


class ApprovalRepository(Protocol):
    """承認/拒否の永続化責務 (audit_log + dict バージョニング連動)。

    Phase 9b (T15) / Phase 9c (T16) で実装。承認時:
    1. ``state/dict/business.dpapi`` に語を追加 (DPAPI 暗号化)。
    2. ``classifier.dictionary_version`` をインクリメント。
    3. ``feature_mentions`` の再分類ジョブをトリガ (rebuild_on_version_change)。
    4. ``audit_log`` に hash chain で記録 (action='dict_business_edit')。
    """

    def save_candidates(self, candidates: tuple[DictionaryCandidate, ...]) -> tuple[int, ...]:
        """候補語を蓄積し candidate_id を返す。"""
        ...

    def apply_decision(self, decision: ApprovalDecision) -> None:
        """承認/拒否を反映し、承認時は辞書追加 + 再分類トリガ。

        Raises:
            PermissionError: step_up_session_token が無効。
        """
        ...


def run_discovery_job(
    extractor: CandidateExtractor,
    proposer: LLMProposer,
    repo: ApprovalRepository,
    request: CandidateExtractRequest,
) -> int:
    """AI 自動発見ジョブ本体。

    Phase 1: ``other`` 多発フォルダから候補抽出 → LLM 提案 → 蓄積。
    Phase 2 (管理者操作): UI から ``apply_decision`` を呼出。

    Returns:
        蓄積された候補語数。
    """
    logger.info("dict_discovery: starting with %d folders", len(request.folder_paths))
    raise NotImplementedError(
        "Phase 3 (T09) で extractor、Phase 9b (T15) で proposer + repo を実装する。"
        " 要件: FR-35 / NFR-S-11 / NFR-S-20 / NFR-O-05。"
    )
