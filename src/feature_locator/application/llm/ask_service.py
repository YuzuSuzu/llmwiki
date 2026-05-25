"""自然言語問い合わせ AskService (T14 Phase 8 / FR-11)。

責務:
    1. ACL からユーザ可視 file_id / feature_id を取得する。
    2. SearchService で構造化検索結果を ACL フィルタ済で取得する。
    3. ``LlmGuardrail.verify_pre`` で送信前検証 (AC-05b Pre)。
    4. ``LlmAdapter.generate`` で LLM 呼出 (embedded のみ)。
    5. ``LlmGuardrail.verify_post`` で応答後検証 (AC-05b Post)。
    6. 監査ログを記録 (NFR-S-13)。

import-linter 整合:
    本 service は ``application`` 層に属するため ``db.raw`` を直接
    import しない。SearchService / AclQueryService / AuditService /
    LlmAdapter を経由してアクセスする。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from feature_locator.application.acl_service import (
    AclQueryService,
    acl_services_from_db_path,
)
from feature_locator.application.audit_service import (
    AuditService,
    audit_services_from_db_path,
)
from feature_locator.application.search.search_service import (
    FeatureHit,
    SearchService,
    search_service_from_db_path,
)
from feature_locator.db.connection import get_default_db_path
from feature_locator.domain.models.llm import (
    AskReport,
    LlmGuardrailResult,
    LlmMode,
    LlmRequest,
)
from feature_locator.domain.ports.llm_adapter import LlmAdapter
from feature_locator.domain.services.llm_guardrail import LlmGuardrail
from feature_locator.domain.services.prompt_safety_checker import (
    InjectionSeverity,
    check_prompt_injection,
)

logger = logging.getLogger(__name__)

#: LLM タイムアウト既定 (秒、NFR-O-06 整合)。
LLM_TIMEOUT_SEC: int = 30

#: LLM 最大リトライ回数。Pre/Post 違反時はリトライ禁止 (AC-05b)。
LLM_MAX_RETRIES: int = 1

#: LLM に送る構造化検索結果の最大件数 (token 上限管理)。
LLM_MAX_SEARCH_CONTEXT: int = 20

#: /ask レート制限 (req/min/user、NFR-O-06)。
ASK_RATE_LIMIT_PER_MIN: int = 10

#: タイミング攻撃対策の最小応答時間 (秒、NFR-S-17 / R2-M-2)。
#:
#: タイムアウト (30秒) / Pre 違反 (数ms) / Post 違反 (数十ms) / 成功 (秒)
#: の応答時間差からサイドチャネルで状態を推定されることを抑止する。
#: ``ask`` メソッドは最小この秒数経過してから返す (環境変数
#: ``FL_ASK_MIN_LATENCY_MS`` で 0 にすればテストで無効化可能)。
ASK_MIN_LATENCY_SEC: float = 0.2

#: LLM 例外メッセージ保存時の最大長 (バイト)。R1-M-7 API キー流出防御の
#: 一環として、上流 traceback が長文の credential を含めても切り詰める。
_LLM_ERROR_MSG_MAX_LEN: int = 200


#: API キー / トークン風文字列を検出するパターン (R1-M-7)。
_API_KEY_PATTERN: re.Pattern[str] = re.compile(
    r"(?i)(api[-_ ]?key|bearer)\s*[:=]?\s*\S+"
)
_HEX_TOKEN_PATTERN: re.Pattern[str] = re.compile(r"\b[A-Fa-f0-9]{32,}\b")


def _safe_error_message(exc: BaseException) -> str:
    """例外メッセージを監査ログ向けにサニタイズする (R1-M-7)。

    - ``api-key=`` / ``Bearer ...`` / 32 桁以上の hex-like トークンを伏字化
    - 最大 ``_LLM_ERROR_MSG_MAX_LEN`` 文字に切り詰める
    """
    msg = str(exc)
    msg = _API_KEY_PATTERN.sub(r"\1=<redacted>", msg)
    msg = _HEX_TOKEN_PATTERN.sub("<redacted-hex>", msg)
    return msg[:_LLM_ERROR_MSG_MAX_LEN]


def _hit_to_dict(hit: FeatureHit) -> dict[str, Any]:
    """``FeatureHit`` を LLM 送信用 dict に変換する (機密フィールドなし)。

    R1-C-1: ``file_id`` を含める (Pre 検証で ``visible_file_ids`` と
    照合可能にする)。``FeatureHit`` 自体は ``feature_id`` 単位だが、
    SearchService は ACL 越え時に空 hit を返さないため、ここでは
    ``feature_id`` を Pre 検証で照合する。
    """
    return {
        "type": "feature",  # T24-AH: file 由来 hit と区別
        "feature_id": int(hit.feature_id),
        "canonical_name": str(hit.canonical_name),
        "file_count": int(hit.file_count),
        "project_labels": list(hit.project_labels),
        "score": float(hit.score),
    }


def _file_hit_to_dict(fh: Any) -> dict[str, Any]:
    """T24-AH: ``FileHit`` を LLM 送信用 dict に変換する。

    Feature 抽出されないファイル (漫画 .zip / .rar 等) でも path / name /
    folder_label から検索ヒットを LLM に渡せるようにする。
    """
    return {
        "type": "file",
        "file_id": int(fh.file_id),
        "source_path": str(fh.source_path),
        "file_name": str(fh.file_name),
        "folder_label": fh.folder_label,
        "match_in": str(fh.match_in),
    }


def _body_hit_to_dict(bh: Any) -> dict[str, Any]:
    """T24-AT: ``BodyHit`` を LLM 送信用 dict に変換する。

    本文 (Word/Excel/PowerPoint/Markdown/TXT) から得た snippet は
    codex への根拠資料として最重要。``<mark>`` タグは codex プロンプトでは
    ノイズになるため除去してプレーンテキスト化する。
    """
    snippet = str(bh.snippet or "")
    # FTS5 が返す <mark>...</mark> タグを除去 (本文だけ残す)。
    snippet = snippet.replace("<mark>", "").replace("</mark>", "")
    return {
        "type": "body",
        "file_id": int(bh.file_id),
        "source_path": str(bh.source_path),
        "file_name": str(bh.file_name),
        "folder_label": bh.folder_label,
        "snippet": snippet,
    }


# T24-BX: AI 応答パース用正規表現
# `1: ...` `2: ...` 形式の SUMMARY 行
_SUMMARY_LINE_RE = re.compile(r"^\s*(\d+)\s*[:：]\s*(.+?)\s*$")
# `=== SUMMARY ===` / `=== SUPPLEMENT ===` マーカー
_MARKER_SUMMARY = "=== SUMMARY ==="
_MARKER_SUPPLEMENT = "=== SUPPLEMENT ==="


def _assign_group_ids(
    structured_results: tuple[dict[str, Any], ...],
) -> tuple[tuple[dict[str, Any], ...], list[dict[str, Any]]]:
    """T24-BX-2: folder_label でグループ化し、各 hit に ``_group_id`` を付与する。

    同一フォルダ (= 同一作品/資料) のヒットを 1 グループにまとめ、AI に
    渡す要約タスクを「全 hit → グループ単位」に縮小する。例えば 20 hit
    が 6 作品に集約されれば codex への prompt 負荷が 1/3 になり、応答精度
    も上がる傾向がある。

    Args:
        structured_results: SearchService が返した hit リスト。
            各 dict は ``folder_label`` ``file_name`` ``source_path`` を持つ。

    Returns:
        (enriched, groups) のタプル。
        - enriched: 各 hit に ``_group_id`` (1-based int) を inject した tuple。
        - groups: ユニークなフォルダごとの dict のリスト。形式:
          ``{"group_id": 1, "folder_label": "...", "sample_file_name": "..."}``
    """
    folder_to_group: dict[str, int] = {}
    groups: list[dict[str, Any]] = []
    enriched: list[dict[str, Any]] = []
    for hit in structured_results:
        folder = str(hit.get("folder_label") or "(no folder)")
        if folder not in folder_to_group:
            gid = len(groups) + 1
            folder_to_group[folder] = gid
            groups.append(
                {
                    "group_id": gid,
                    "folder_label": folder,
                    "sample_file_name": str(hit.get("file_name") or ""),
                }
            )
        new_hit = dict(hit)
        new_hit["_group_id"] = folder_to_group[folder]
        enriched.append(new_hit)
    return (tuple(enriched), groups)


def _parse_hybrid_ai_response(raw: str) -> tuple[dict[int, str], str]:
    """T24-BX: AI raw 応答から SUMMARY と SUPPLEMENT をパースする。

    Args:
        raw: AI が返した文字列。`=== SUMMARY ===` と `=== SUPPLEMENT ===`
            マーカーで区切られた構造化テキストを期待する。

    Returns:
        (summaries, supplement) のタプル。
        summaries は ``{1: "要約1", 2: "要約2", ...}`` の辞書 (0 件可)。
        supplement は補足セクションの本文 (空文字列可)。

    マーカーが見つからない場合はフォールバックとして
    ``({}, raw.strip())`` を返す (アプリ側で「## Codex cli情報」
    にそのまま入れる)。
    """
    if not raw:
        return ({}, "")

    text = raw.strip()
    summaries: dict[int, str] = {}
    supplement = ""

    # マーカー位置を探す
    sum_idx = text.find(_MARKER_SUMMARY)
    sup_idx = text.find(_MARKER_SUPPLEMENT)

    if sum_idx < 0 and sup_idx < 0:
        # マーカーなし → 全文を supplement として扱う (フォールバック)
        return ({}, text)

    # SUPPLEMENT セクション抽出
    if sup_idx >= 0:
        supplement = text[sup_idx + len(_MARKER_SUPPLEMENT):].strip()
    # SUMMARY セクション抽出 (SUPPLEMENT より前まで)
    if sum_idx >= 0:
        end = sup_idx if sup_idx > sum_idx else len(text)
        summary_block = text[sum_idx + len(_MARKER_SUMMARY):end].strip()
        for line in summary_block.splitlines():
            m = _SUMMARY_LINE_RE.match(line)
            if m:
                idx = int(m.group(1))
                summaries[idx] = m.group(2).strip()
    return (summaries, supplement)


def _compose_hybrid_answer(
    structured_results: tuple[dict[str, Any], ...],
    raw_ai_answer: str,
) -> str:
    """T24-BX: アプリ側で「## DB内情報」「## Codex cli情報」を組み立てる。

    AI が DB hit のファイル名・パスを勝手に列挙 / 捏造するのを構造的に
    防ぐため、ファイル名・パスは DB の正規データ (``structured_results``)
    から直接組み立て、AI 応答 (要約 + 補足) のみを差し込む。

    T24-BX-2: 各 hit に ``_group_id`` が付与されていれば、AI 応答の summary
    key は group_id とみなして hit 単位に展開する (同一作品の複数巻に同じ
    要約を付与する)。``_group_id`` が無い hit は従来通り行番号で照合。

    Args:
        structured_results: SearchService が返した hit リスト。
            各 dict は ``file_name`` / ``source_path`` / ``snippet`` を持つ。
            T24-BX-2 で ``_group_id`` (int) が optional に追加される。
        raw_ai_answer: ``_parse_hybrid_ai_response`` に渡す AI raw 応答。

    Returns:
        最終回答テキスト (markdown)。
        - ``## DB内情報`` セクション: DB hit の file_name / path / AI 要約
        - ``## Codex cli情報`` セクション: AI 補足
    """
    summaries, supplement = _parse_hybrid_ai_response(raw_ai_answer)

    lines: list[str] = ["## DB内情報", ""]
    if not structured_results:
        lines.append("登録資料 (target_roots) に該当するヒットはありませんでした。")
    else:
        for idx, result in enumerate(structured_results, start=1):
            file_name = str(result.get("file_name") or "(no name)")
            source_path = str(result.get("source_path") or "(no path)")
            # T24-BX-2: _group_id 経由で summary を引く。未設定なら hit 番号で。
            group_id = result.get("_group_id")
            summary_key = int(group_id) if isinstance(group_id, int) else idx
            summary = summaries.get(summary_key, "").strip()
            lines.append(f"{idx}. {file_name}")
            lines.append(f"   パス: {source_path}")
            if summary:
                lines.append(f"   要約: {summary}")
            lines.append("")

    lines.extend(["## Codex cli情報", ""])
    if supplement:
        lines.append(supplement)
    else:
        lines.append("(AI からの補足はありません)")
    return "\n".join(lines).rstrip() + "\n"


@dataclass(frozen=True)
class AskServiceConfig:
    """AskService の挙動設定 (定数を上書きする際に利用)。"""

    timeout_sec: int = LLM_TIMEOUT_SEC
    max_retries: int = LLM_MAX_RETRIES
    max_search_context: int = LLM_MAX_SEARCH_CONTEXT
    # R2-M-2: タイミング攻撃対策の最小応答時間 (秒)。0 で無効化。
    min_latency_sec: float = ASK_MIN_LATENCY_SEC


class AskService:
    """LLM ask ユースケース (FR-11 / AC-05b)。"""

    def __init__(
        self,
        *,
        llm_adapter: LlmAdapter,
        guardrail: LlmGuardrail,
        search_service: SearchService,
        acl_query_service: AclQueryService | None,
        audit_service: AuditService | None,
        config: AskServiceConfig | None = None,
        acl_enforce: bool = True,
        external_send_disabled: bool = False,
    ) -> None:
        """初期化。

        Args:
            acl_enforce: T24-AH。``False`` (= ``config.auth.acl_enforce=False``
                由来) のとき Pre/Post guardrail を skip する。ACL 未同期で
                ``visible_file_ids`` が空 set のときに全 hit が violated と
                判定される問題を回避するための緩和モード。production では
                ``True`` を維持すること (ACL バイパス防止)。
            external_send_disabled: T24-BW-1。``True`` で LLM 呼出を完全に
                スキップし ``status='not_available' / reason='kill_switch'``
                を返す。インシデント対応用の runtime kill-switch
                (config.safety.external_send_disabled or
                FL_LLM_EXTERNAL_SEND_DISABLED env)。
        """
        self._llm = llm_adapter
        self._guardrail = guardrail
        self._search = search_service
        self._acl = acl_query_service
        self._audit = audit_service
        self._config = config or AskServiceConfig()
        self._acl_enforce = bool(acl_enforce)
        self._external_send_disabled = bool(external_send_disabled)

    @property
    def mode(self) -> LlmMode:
        """採用 LLM モード。"""
        return self._llm.mode

    async def ask(
        self,
        question: str,
        *,
        requesting_sid: str,
        user_id: int | None = None,
    ) -> AskReport:
        """質問に対する LLM 回答を返す (mode に応じて挙動切替)。

        R2-M-2: タイムアウト / Pre 違反 / Post 違反 / 成功 の応答時間差で
        サイドチャネル推定されないよう、``min_latency_sec`` 未満で完了
        した場合は不足分 ``asyncio.sleep`` してから返す (NFR-S-17 強化)。

        Args:
            question: 自然言語の質問文 (非空)。
            requesting_sid: 依頼ユーザ SID。
            user_id: 監査ログ用 user_id。

        Returns:
            ``AskReport``。
        """
        started = time.monotonic()
        try:
            report = await self._ask_inner(
                question, requesting_sid=requesting_sid, user_id=user_id
            )
        finally:
            elapsed = time.monotonic() - started
            remaining = self._config.min_latency_sec - elapsed
            if remaining > 0:
                await asyncio.sleep(remaining)
        return report

    async def _ask_inner(
        self,
        question: str,
        *,
        requesting_sid: str,
        user_id: int | None = None,
    ) -> AskReport:
        """``ask`` の本体 (タイミング padding 抜き)。"""
        if not question or not question.strip():
            return AskReport(
                status="error", reason="question is required"
            )

        # T24-BW-1: kill-switch (safety.external_send_disabled)
        # config or env で外部送信を runtime ブロック。インシデント時の
        # 即時停止用。AC-05a / NFR-S-02 強化。
        if self._external_send_disabled:
            logger.warning(
                "ask: external_send_disabled (kill-switch active)",
                extra={"sid": requesting_sid[:8] + "..." if requesting_sid else "(empty)"},
            )
            self._record_audit(
                user_id=user_id,
                allowed=False,
                action_status="kill_switch",
                query=question,
                meta={
                    "reason": "external_send_disabled",
                    "block_reason": "kill_switch",  # T24-BW-7 整合
                },
            )
            return AskReport(
                status="not_available",
                reason="LLM external send is disabled (safety kill-switch)",
            )

        # T24-BW-2: PromptSafetyChecker (injection 検出)
        # critical pattern (system override / role hijack 等) は即 block。
        # warning pattern (base64 / data exfil 兆候) は audit にログのみ。
        injection_result = check_prompt_injection(question)
        if injection_result.severity is InjectionSeverity.CRITICAL:
            logger.warning(
                "ask: prompt injection (critical) blocked",
                extra={
                    "sid": requesting_sid[:8] + "..." if requesting_sid else "(empty)",
                    "patterns": list(injection_result.matched_patterns),
                },
            )
            self._record_audit(
                user_id=user_id,
                allowed=False,
                action_status="injection_blocked",
                query=question,
                meta={
                    "block_reason": "prompt_injection",
                    "patterns": list(injection_result.matched_patterns),
                    # sanitized_excerpt はデバッグ用に最大 3 件まで
                    "excerpt": list(injection_result.sanitized_excerpt),
                },
            )
            return AskReport(
                status="validation_failed",
                reason="question rejected by safety policy",
            )
        elif injection_result.severity is InjectionSeverity.WARNING:
            logger.info(
                "ask: prompt injection (warning) detected",
                extra={
                    "sid": requesting_sid[:8] + "..." if requesting_sid else "(empty)",
                    "patterns": list(injection_result.matched_patterns),
                },
            )
            # warning は処理続行 (検出統計を audit_log で蓄積するため
            # ok 監査記録時に warning_patterns フィールドを meta に挿入)

        # external モードはサーバ側 LLM 呼出を禁止 (AC-05a)
        if self._llm.mode == LlmMode.EXTERNAL:
            self._record_audit(
                user_id=user_id,
                allowed=False,
                action_status="not_available",
                query=question,
                meta={"reason": "external_mode"},
            )
            return AskReport(
                status="not_available",
                reason="external mode: use Codex CLI via tools/ask.py",
            )
        if self._llm.mode == LlmMode.NONE:
            return AskReport(
                status="not_available", reason="LLM is disabled (mode=none)"
            )

        # 1) ACL 解決 + 2) Search (features + files 両方)
        visible_files = await self._resolve_visible_file_ids(requesting_sid)
        hits = await asyncio.to_thread(
            self._search.search,
            question,
            limit=self._config.max_search_context,
            offset=0,
            visible_file_ids=visible_files,
        )
        # T24-AH: ファイル名/パス検索 も併用し、features 化されないファイル
        # (漫画 zip/rar 等) もタイトル一覧として LLM に提示する。
        file_hits: list[Any] = []
        try:
            file_hits = await asyncio.to_thread(
                self._search.search_files,
                question,
                limit=self._config.max_search_context,
                visible_file_ids=visible_files,
            )
        except (LookupError, ValueError, AttributeError) as exc:
            # search_files 未対応 / 失敗時は features のみで継続 (fail-soft)
            logger.info(
                "ask: search_files unavailable, proceeding with features only",
                extra={"error": _safe_error_message(exc)},
            )

        # T24-AT: 本文 FTS5 (body_fts trigram) で Word/Excel/PowerPoint の
        # 中身も検索し、snippet を LLM の根拠資料に含める。
        # これにより「ファイル名は『切削』だが中身に『先端点制御』が含まれる」
        # ようなケースで codex が正しい根拠で回答できる。
        body_hits: list[Any] = []
        if len(question.strip()) >= 3:
            try:
                body_hits = await asyncio.to_thread(
                    self._search.search_bodies,
                    question,
                    limit=self._config.max_search_context,
                    visible_file_ids=visible_files,
                )
            except (LookupError, ValueError, AttributeError) as exc:
                logger.info(
                    "ask: search_bodies unavailable, proceeding without body hits",
                    extra={"error": _safe_error_message(exc)},
                )

        structured = (
            tuple(_hit_to_dict(h) for h in hits)
            + tuple(_file_hit_to_dict(fh) for fh in file_hits)
            + tuple(_body_hit_to_dict(bh) for bh in body_hits)
        )

        # T24-BV: DB hit 0 件でも LLM フォールバック (AI 一般知識回答) を行う。
        # T24-BR (DB 0 件で LLM スキップ) は撤回。
        # codex_cli_adapter._build_prompt 側で「DB 状況」「一般知識として」の H2 セクションを
        # 必ず出力するよう指示する。
        if not structured:
            logger.info(
                "ask: 0 DB hits, falling back to LLM general knowledge",
                extra={
                    "sid": requesting_sid,
                    "question_len": len(question.strip()),
                },
            )
        # R1-C-1: visible_feature_ids は ACL の独立クエリから取得する。
        # ``structured_results`` 由来だとトートロジー (常に ok) になるため。
        visible_features_set = await self._resolve_visible_feature_ids(
            requesting_sid
        )
        visible_feature_ids: frozenset[int] = (
            frozenset(visible_features_set)
            if visible_features_set is not None
            else frozenset()
        )
        visible_file_ids: frozenset[int] = (
            frozenset(visible_files) if visible_files is not None else frozenset()
        )

        # T24-BX-2: hit を folder_label でグループ化し、AI には作品単位の
        # 代表 1 件のみ渡す (20 hit → 6 作品 など)。これで codex prompt 負荷
        # が大幅減り SUMMARY マーカー遵守率が上がる。compose 側では enriched
        # (_group_id 付き全件) を使い、各 hit に対応する作品要約を展開する。
        # T24-BX DR #1 反映: groups は現状未使用なので `_` で受ける
        # (将来 prompt に明示的な group meta を渡す時は groups を活用する)。
        enriched, _groups = _assign_group_ids(structured)
        # AI 渡しは作品代表 1 件のみ。LlmRequest.structured_results に
        # 「グループ代表 hit (folder_label でユニーク)」を入れる。
        folder_seen: set[str] = set()
        grouped_for_llm: list[dict[str, Any]] = []
        for hit in enriched:
            folder = str(hit.get("folder_label") or "(no folder)")
            if folder in folder_seen:
                continue
            folder_seen.add(folder)
            # _group_id は内部メタ。AI 側 prompt の番号と一致させるため残す。
            grouped_for_llm.append(hit)

        # 3) LlmRequest 組立 → Pre verify
        request = LlmRequest(
            question=question.strip(),
            requesting_sid=requesting_sid,
            visible_feature_ids=visible_feature_ids,
            visible_file_ids=visible_file_ids,
            structured_results=tuple(grouped_for_llm),
        )
        # T24-AH: acl_enforce=False 時は guardrail をバイパス
        # (ACL 未同期で visible が空 set のとき全 hit が violated になる回避)。
        if self._acl_enforce:
            pre = self._guardrail.verify_pre(request)
            if not pre.ok:
                logger.warning(
                    "llm pre-guard failed",
                    extra={
                        "sid": requesting_sid,
                        "violated": len(pre.violated_keys),
                    },
                )
                # T24-BW-7: block_reason='pre_acl' で階層化
                self._record_audit(
                    user_id=user_id,
                    allowed=False,
                    action_status="pre_failed",
                    query=question,
                    meta={**_guardrail_meta(pre), "block_reason": "pre_acl"},
                )
                return AskReport(
                    status="validation_failed",
                    guardrail=pre,
                    # R1-M-4: validation_failed 時の sources は外部出力に
                    # 使用しない (canonical_name 等が含まれるため、誤用防止)。
                    sources=(),
                )
        else:
            logger.warning(
                "llm pre-guard skipped (acl_enforce=False)",
                extra={"sid": requesting_sid},
            )

        # 4) LLM 呼出 (失敗時は AC-05b: リトライ禁止)
        try:
            response = await asyncio.to_thread(
                self._llm.generate,
                request,
                timeout_sec=self._config.timeout_sec,
            )
        except TimeoutError as exc:
            logger.warning("llm timeout", extra={"sid": requesting_sid})
            # T24-BW-7: block_reason='timeout'
            self._record_audit(
                user_id=user_id,
                allowed=False,
                action_status="timeout",
                query=question,
                meta={
                    "error": _safe_error_message(exc),
                    "block_reason": "timeout",
                },
            )
            return AskReport(status="error", reason="llm_timeout", sources=structured)
        except RuntimeError as exc:
            sanitized = _safe_error_message(exc)
            logger.warning(
                "llm runtime error",
                extra={"sid": requesting_sid, "error": sanitized},
            )
            # T24-BW-7: block_reason='error'
            self._record_audit(
                user_id=user_id,
                allowed=False,
                action_status="error",
                query=question,
                meta={"error": sanitized, "block_reason": "error"},
            )
            return AskReport(status="error", reason="llm_error", sources=structured)

        # 5) Post verify (T24-AH: acl_enforce=False 時は bypass)
        if self._acl_enforce:
            post = self._guardrail.verify_post(response, request)
            if not post.ok:
                # AC-05b.3: 全体破棄 + 汎用エラー + リトライ禁止
                logger.warning(
                    "llm post-guard failed; discarding response",
                    extra={
                        "sid": requesting_sid,
                        "violated": len(post.violated_keys),
                    },
                )
                # T24-BW-7: block_reason='post_acl'
                self._record_audit(
                    user_id=user_id,
                    allowed=False,
                    action_status="post_failed",
                    query=question,
                    meta={**_guardrail_meta(post), "block_reason": "post_acl"},
                )
                return AskReport(
                    status="validation_failed",
                    guardrail=post,
                    # R1-M-4: validation_failed 時の sources は外部出力に
                    # 使用しない (canonical_name 等が含まれるため、誤用防止)。
                    sources=(),
                )
        else:
            logger.warning(
                "llm post-guard skipped (acl_enforce=False)",
                extra={"sid": requesting_sid},
            )

        # T24-BX: Hybrid Composition
        # ファイル名・パスを AI に書かせず、アプリで DB の正規データから
        # 「## DB内情報」を組み立てる。AI 応答は SUMMARY (要約) と
        # SUPPLEMENT (補足) のみを抽出して挿入する。
        # T24-BX-2: enriched (全 hit + _group_id) を渡して、AI が返した
        # 作品単位の要約 (group_id ベース) を全 hit に展開して表示する。
        composed_answer = _compose_hybrid_answer(enriched, response.answer)
        response = replace(response, answer=composed_answer)

        # 6) ok 監査記録 (★ T24-BV DR #1: hit_count + fallback フィールド追加)
        self._record_audit(
            user_id=user_id,
            allowed=True,
            action_status="ok",
            query=question,
            meta={
                "model": response.model,
                "latency_ms": int(response.latency_ms),
                "tokens": int(response.token_count),
                "sources": len(structured),
                "hit_count": len(structured),
                "fallback": not structured,
            },
        )
        return AskReport(
            status="ok",
            response=response,
            # T24-BX DR #3 反映: _group_id を含む enriched ではなく元の structured
            # を返す (内部メタ漏洩防止 + audit/UI 表示の純粋データ維持)。
            sources=structured,
        )

    async def _resolve_visible_file_ids(
        self, sid: str
    ) -> set[int] | None:
        """ACL から可視 file_id を取得する。

        T24-BV: ``acl_enforce=False`` のとき ACL バイパスして全件可視 (``None``) を返す。
        PoC / admin 単独運用で acl_cache 未同期のまま /ask が呼ばれると、
        空 set → search_files が 0 件 → fallback も走らない問題を防ぐ。
        production (acl_enforce=True) では従来通り fail-closed (空 set)。
        """
        if not self._acl_enforce:
            # ★ T24-BV DR #2: bypass を可視化 (WARN ログで監査担当が発見可能に)
            logger.warning(
                "acl bypass: acl_enforce=False, returning None (full visibility)",
                extra={"sid": sid[:8] + "..." if sid else "(empty)"},
            )
            return None
        if not sid:
            return None
        if self._acl is None:
            return None
        try:
            return await self._acl.get_visible_file_ids(sid)
        except (RuntimeError, ValueError) as exc:
            logger.warning(
                "acl resolve failed in ask",
                extra={"sid": sid, "error": str(exc)[:120]},
            )
            return set()  # Fail Closed: 何も見せない

    async def _resolve_visible_feature_ids(
        self, sid: str
    ) -> set[int] | None:
        """ACL から可視 feature_id を取得する (R1-C-1 LLM Pre 検証用)。

        ``AclQueryService.get_visible_feature_ids`` が未実装な ACL バックエンド
        (例: 単純な Fake) には対応しないため、``AttributeError`` 時は
        ``None`` を返し Pre 検証を「visible_feature_ids 空集合」として動作させる。
        """
        if not sid or self._acl is None:
            return None
        resolver = getattr(self._acl, "get_visible_feature_ids", None)
        if resolver is None:
            return None
        try:
            result = await resolver(sid)
        except (RuntimeError, ValueError) as exc:
            logger.warning(
                "acl visible feature resolve failed in ask",
                extra={"sid": sid, "error": str(exc)[:120]},
            )
            return set()  # Fail Closed
        if result is None:
            return None
        return {int(fid) for fid in result}

    def _record_audit(
        self,
        *,
        user_id: int | None,
        allowed: bool,
        action_status: str,
        query: str,
        meta: dict[str, Any] | None,
    ) -> None:
        """監査ログを 1 件記録する (失敗は warn のみ)。"""
        if self._audit is None:
            return
        merged: dict[str, Any] = {"phase": "ask", "status": action_status}
        if meta:
            merged.update(meta)
        try:
            self._audit.record_event(
                action="ask",
                user_id=user_id,
                resource_type="llm",
                resource_id=None,
                allowed=bool(allowed),
                query=query,
                metadata=merged,
            )
        except (RuntimeError, ValueError):
            logger.warning(
                "audit record_event failed (ask)",
                extra={"status": action_status},
                exc_info=True,
            )


def _redact_violated_key(key: str) -> str:
    """違反キーから機能名平文を取り除き hash 化する (R2-C-2 / NFR-S-20)。

    - ``feature_name=...`` は SHA-256 先頭 8 桁の hash に置換する。
    - ``path=...`` / ``file_name=...`` も同様に hash 化 (絶対パスや
      実ファイル名も機密扱いに準じる)。
    - ``feature_id=`` / ``file_id=`` は整数 ID なので平文保持で構わない
      (機能 ID は監査ログ閲覧者にとって相互参照可能な内部キーだが、
      機能名そのものではない)。

    Args:
        key: ``LlmGuardrailResult.violated_keys`` の 1 要素。

    Returns:
        ハッシュ済キー文字列。
    """
    for prefix in ("feature_name=", "path=", "file_name="):
        if key.startswith(prefix):
            value = key[len(prefix):]
            digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
            return f"{prefix}<sha256:{digest}>"
    return key


def _guardrail_meta(result: LlmGuardrailResult) -> dict[str, Any]:
    """``LlmGuardrailResult`` → 監査メタ dict。

    Notes:
        R2-C-2: 違反キー中の機能名・パス・ファイル名は平文ではなく
        SHA-256 truncated hash で保存する。``violated_sample`` から
        機能名を逆引きされるリスクを排除しつつ、サンプル数と種別
        (feature_name / path / file_name / feature_id / file_id) は
        運用上の指標として残す。
        ``reason`` は集約済みのため別途長さ制限のみ適用。
    """
    return {
        "violated_count": len(result.violated_keys),
        "violated_sample": [
            _redact_violated_key(k) for k in result.violated_keys[:5]
        ],
        "reason_len": len(result.reason) if result.reason else 0,
    }


# ---------------------------------------------------------------------------
# DI factory
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AskServices:
    """AskService の DI セット (auth/acl/audit と同型)。"""

    ask_service: AskService
    llm_adapter: LlmAdapter
    guardrail: LlmGuardrail
    config: AskServiceConfig


def build_ask_services(
    *,
    llm_adapter: LlmAdapter,
    search_service: SearchService,
    acl_query_service: AclQueryService | None,
    audit_service: AuditService | None,
    config: AskServiceConfig | None = None,
    guardrail: LlmGuardrail | None = None,
    acl_enforce: bool = True,
    external_send_disabled: bool = False,
) -> AskServices:
    """``LlmAdapter`` を渡して ``AskServices`` を組み立てる。

    T24-BW-1: ``external_send_disabled`` を AskService に伝播。
    """
    cfg = config or AskServiceConfig()
    gr = guardrail or LlmGuardrail()
    service = AskService(
        llm_adapter=llm_adapter,
        guardrail=gr,
        search_service=search_service,
        acl_query_service=acl_query_service,
        audit_service=audit_service,
        config=cfg,
        acl_enforce=acl_enforce,
        external_send_disabled=external_send_disabled,
    )
    return AskServices(
        ask_service=service,
        llm_adapter=llm_adapter,
        guardrail=gr,
        config=cfg,
    )


def ask_services_from_db_path(
    db_path: str | Path | None = None,
    *,
    llm_adapter: LlmAdapter,
    config: AskServiceConfig | None = None,
) -> AskServices:
    """DB パスから ``AskServices`` を構築する (CLI / 統合テスト用)。

    Args:
        db_path: DB パス (None で既定)。
        llm_adapter: 注入する LlmAdapter (external/embedded 切替用)。
        config: 上書き設定 (任意)。
    """
    path = str(db_path) if db_path is not None else get_default_db_path()
    search = search_service_from_db_path(path)
    acl = acl_services_from_db_path(path).query_service
    audit = audit_services_from_db_path(path).audit_service
    return build_ask_services(
        llm_adapter=llm_adapter,
        search_service=search,
        acl_query_service=acl,
        audit_service=audit,
        config=config,
    )


__all__ = [
    "ASK_RATE_LIMIT_PER_MIN",
    "LLM_MAX_RETRIES",
    "LLM_MAX_SEARCH_CONTEXT",
    "LLM_TIMEOUT_SEC",
    "AskService",
    "AskServiceConfig",
    "AskServices",
    "ask_services_from_db_path",
    "build_ask_services",
]
