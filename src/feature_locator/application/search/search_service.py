"""機能検索ファサード (T12 Phase 6 / FR-08、T24-L で N+1 解消)。

設計判断:
    本サービスは Query API ハンドラから呼ばれるため ``application`` 層に置く。
    ``db.raw`` を直接 import しない (import-linter 契約)。
    内部では既存 ``similarity.db_gateways.SqlAlchemySimilarityGateway``
    のみを使い、feature_id / canonical_name / file_count 等を返す。

T24-L 改修ポイント (Option B 採用):
    - 旧実装は機能ごとに ``fetch_files_for_feature(fid)`` を呼ぶ N+1 で、
      features 数 N に対し N+1 SQL を発行していた。
    - search() と total_matching() で同じ scan を 2 回繰り返していた。
    - 改修後は (1) features 全件 1 SQL → (2) 候補 feature_ids を 1 SQL で
      bulk JOIN という 2 query 構成にする (chunk 分割は db_gateway 内部)。
    - 重複処理は ``_scored_candidates`` に集約し、search も total も
      この内部メソッドを共有する。

MVP 制限 (依然として残る):
    - FTS5 を使った BM25 ranking は将来 (T25 以降) で実装予定。
    - 現状は ``canonical_name`` 部分一致 (case-insensitive) + ACL フィルタ。
    - score は単純に「マッチ長 / 名前長」を用いる。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import Engine

from feature_locator.db.connection import create_app_engine, get_default_db_path

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from feature_locator.similarity.db_gateways import (
        SqlAlchemySimilarityGateway,
    )

logger = logging.getLogger(__name__)

#: 1 機能あたりに紐づくファイル件数の上限 (重い JOIN を避ける)。
PER_FEATURE_FILE_LIMIT: int = 200

#: features 件数の警告閾値。これを超えると "in-memory scan" の遅延リスクが
#: 出てくるため WARN ログを出して将来の FTS5 化を促す (NFR-P-01 の安全弁)。
FEATURE_COUNT_WARN_THRESHOLD: int = 5_000

#: total_matching 用に SQL JOIN を行う最大 candidate 数。
#: 「LIKE 一致 features 数」が極端に多い (例: 全件マッチ) ケースで
#: 1 SQL の IN 句を肥大化させないための上限。
#: ACL filter のため、JOIN対象は score 上位 K 件 + pagination 範囲に限定する。
_TOTAL_MATCHING_JOIN_CAP: int = 1_000


@dataclass(frozen=True)
class FeatureHit:
    """検索結果 1 件 (application 層 DTO)。"""

    feature_id: int
    canonical_name: str
    score: float
    file_count: int
    project_labels: tuple[str, ...] = field(default_factory=tuple)
    snippet: str | None = None


@dataclass(frozen=True)
class FileHit:
    """T24-AF: ファイル / フォルダパス検索の 1 件 (application 層 DTO)。

    Attributes:
        file_id: ``files.file_id``。
        source_path: 絶対パス or UNC パス。
        file_name: ファイル名 (パス末尾)。
        folder_label: ``folders.label`` (= プロジェクト名相当)。
        match_in: ``"path"`` / ``"name"`` / ``"folder"`` のいずれか。
            どこでヒットしたかの簡易ラベル (UI 表示用)。
    """

    file_id: int
    source_path: str
    file_name: str
    folder_label: str | None
    match_in: str


@dataclass(frozen=True)
class BodyHit:
    """T24-AR: 本文 (Word/Excel/PowerPoint) のヒット 1 件 (application 層 DTO)。

    本 DTO はファイル名やパスでなく ``files.body`` (markitdown 変換結果) の
    内容にヒットした証跡を表す。``snippet`` は FTS5 ``snippet()`` 関数が
    返すマーカ付き本文抜粋で、``<mark>`` タグでクエリ周辺をハイライトする。

    Attributes:
        file_id: ``files.file_id``。
        source_path: 元ファイルの絶対パス。
        file_name: ファイル名。
        folder_label: ``folders.label``。
        snippet: 本文抜粋 (``<mark>`` ハイライトを含む HTML 安全文字列)。
        modified_at: 更新日時 (新しい順表示用)。
    """

    file_id: int
    source_path: str
    file_name: str
    folder_label: str | None
    snippet: str
    modified_at: str | None


def _score(name: str, query: str) -> float:
    """case-insensitive な簡易スコア (matchlen / len(name))。

    Args:
        name: feature の canonical_name。
        query: 検索語。

    Returns:
        0..1 の float。完全一致 = 1.0。
    """
    if not name or not query:
        return 0.0
    name_low = name.lower()
    q_low = query.lower()
    if name_low == q_low:
        return 1.0
    if q_low in name_low:
        return min(1.0, len(q_low) / max(1, len(name_low)))
    return 0.0


@dataclass(frozen=True)
class _Candidate:
    """内部 DTO: scoring 済 1 件分。"""

    score: float
    feature_id: int
    canonical_name: str


class SearchService:
    """機能検索 (canonical_name LIKE + ACL フィルタ)。"""

    def __init__(
        self,
        *,
        db_path: str | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` の場合は
                ``search`` / ``total_matching`` 内で都度生成 (従来動作)。
                AppContainer / orchestrator から共有 engine を注入することで
                毎リクエスト生成を解消する。
        """
        self._db_path = db_path or get_default_db_path()
        # T24-M: AppContainer / orchestrator から共有 engine を注入する経路
        # (test_engine_sharing.py が `_engine` attribute を直接検証)。
        self._engine: Engine | None = engine
        # T24-L Round 2: 共有 engine が無い場合の lazy + request-level cache。
        # 1 API リクエスト中に search→total_matching が呼ばれるので
        # create_engine の繰り返しを避ける (μs 単位だが累積効果あり)。
        self._engine_cache: Engine | None = None

    def _get_engine(self) -> Engine:
        """SQLAlchemy Engine を返す (T24-L+M 統合)。

        共有 engine (T24-M) が注入されていればそれを返す。無い場合は
        T24-L の lazy 生成 + cache を行う。
        """
        if self._engine is not None:
            return self._engine
        if self._engine_cache is None:
            self._engine_cache = create_app_engine(self._db_path)
        return self._engine_cache

    def _gateway(self) -> SqlAlchemySimilarityGateway:
        """SqlAlchemySimilarityGateway を返す (engine 再利用)。"""
        # import-linter: application は db.raw に依存禁止だが similarity.db_gateways
        # は許可されている (既存設計と整合)。
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        return SqlAlchemySimilarityGateway(self._get_engine())

    # ------------------------------------------------------------------
    # 内部 helper
    # ------------------------------------------------------------------
    def _scored_candidates(self, query: str) -> list[_Candidate]:
        """``query`` にマッチする features を score 降順で返す。

        T24-L: search/total_matching が共通利用するため抽出。
        DB へのアクセスは features 全件 1 SQL のみ。
        """
        if not query:
            return []
        gw = self._gateway()
        all_features = gw.list_feature_names()
        if len(all_features) >= FEATURE_COUNT_WARN_THRESHOLD:
            # 構造化ログで早期警告 (FTS5 化を T25 以降で検討するきっかけ)。
            logger.warning(
                "search_service.features_above_threshold",
                extra={
                    "feature_count": len(all_features),
                    "threshold": FEATURE_COUNT_WARN_THRESHOLD,
                    "note": "consider FTS5 BM25 migration (T24-L follow-up)",
                },
            )

        # Python 側で in-memory scoring。features 数が数千なら μs オーダ。
        # 将来的に FTS5 化したら DB 側にこのループを移譲する。
        candidates: list[_Candidate] = []
        for fid, name in all_features:
            sc = _score(name, query)
            if sc <= 0.0:
                continue
            candidates.append(_Candidate(score=sc, feature_id=int(fid), canonical_name=name))
        # score 降順、tie-break は feature_id 昇順 (既存挙動を保持)
        candidates.sort(key=lambda c: (-c.score, c.feature_id))
        return candidates

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        *,
        limit: int,
        offset: int,
        visible_file_ids: set[int] | None,
    ) -> list[FeatureHit]:
        """``query`` で features を検索する。

        Args:
            query: 検索語。
            limit: 戻り件数上限。
            offset: cursor pagination 用 offset。
            visible_file_ids: ACL 可視 file_id (None で全件可視)。

        Returns:
            score 降順の ``FeatureHit`` リスト。
        """
        # ガード節: 空クエリ・非正限界
        if not query:
            return []
        if limit <= 0:
            return []

        candidates = self._scored_candidates(query)
        if not candidates:
            return []

        # ACL fast-path: 空 set ならどれも見えない (visible_file_ids が None でない場合のみ)。
        if visible_file_ids is not None and not visible_file_ids:
            return []

        # pagination 適用 (in-memory)。ACL filter で結果が削られる可能性があるため
        # offset+limit を超えるバッファを確保する案もあるが、現状仕様 (旧実装) は
        # 「ACL で弾かれた件は skip」だったため同じ挙動を維持する。
        page = candidates[offset : offset + limit]
        if not page:
            return []

        # T24-L コア: 候補 feature_ids を 1 SQL でまとめて files JOIN する。
        gw = self._gateway()
        feature_ids = [c.feature_id for c in page]
        files_by_feature = gw.fetch_visible_files_for_features(
            feature_ids, visible_file_ids=visible_file_ids
        )

        hits: list[FeatureHit] = []
        for cand in page:
            files = files_by_feature.get(cand.feature_id, [])
            # 旧実装互換: visible_file_ids が指定されており、その feature の
            # 可視ファイルが 0 件なら結果から除外する。
            # visible_file_ids が None (全可視) の場合は、mentions が無いなど
            # で files が空でもヒットとして返す (旧挙動)。
            if visible_file_ids is not None and not files:
                continue
            labels = tuple(
                sorted({f.folder_label for f in files if f.folder_label})
            )
            hits.append(
                FeatureHit(
                    feature_id=cand.feature_id,
                    canonical_name=cand.canonical_name,
                    score=float(cand.score),
                    file_count=min(len(files), PER_FEATURE_FILE_LIMIT),
                    project_labels=labels,
                    snippet=None,
                )
            )
        return hits

    def total_matching(
        self, query: str, *, visible_file_ids: set[int] | None
    ) -> int:
        """総一致件数 (cursor pagination の表示用、ACL 反映)。

        T24-L 改修: 重複 loop を排し、search() と同じ ``_scored_candidates`` を
        共有する。ACL 反映が必要な場合のみ追加で bulk JOIN を 1 回発行する。
        """
        if not query:
            return 0
        candidates = self._scored_candidates(query)
        if not candidates:
            return 0
        # ACL なし: candidate 件数がそのまま total
        if visible_file_ids is None:
            return len(candidates)
        if not visible_file_ids:
            return 0

        # ACL あり: 上限を設けて bulk JOIN で「可視 file を 1 件以上持つ」
        # feature を数える。pagination の表示用なので「上限 + 'N+' 表現」も
        # 将来オプションだが、現状仕様は正確な件数を返すため上限まで集計する。
        gw = self._gateway()

        # candidate が多すぎる場合は cap を設ける (NFR-P-01 安全弁)。
        # cap 超過時は cap までを集計し WARN ログを出す。
        target = candidates
        if len(target) > _TOTAL_MATCHING_JOIN_CAP:
            logger.warning(
                "search_service.total_matching_truncated",
                extra={
                    "matched_features": len(target),
                    "cap": _TOTAL_MATCHING_JOIN_CAP,
                },
            )
            target = target[:_TOTAL_MATCHING_JOIN_CAP]

        files_by_feature = gw.fetch_visible_files_for_features(
            [c.feature_id for c in target],
            visible_file_ids=visible_file_ids,
        )
        # 「files が 1 件以上」=「ACL で可視」
        return sum(1 for c in target if files_by_feature.get(c.feature_id))


    def search_files(
        self,
        query: str,
        *,
        limit: int = 50,
        visible_file_ids: set[int] | None,
    ) -> list[FileHit]:
        """T24-AF: ファイル名 / パス / フォルダラベルで部分一致検索する。

        T24-BS: 自然文クエリ (例: 「賢者がタイトルの本」) を助詞分割し、
        2 文字以上のトークンで **OR 検索** する。トークン抽出に失敗した場合は
        元クエリで従来通り検索する (フォールバック)。

        Feature 抽出を経由せず ``files`` テーブルを直接見るため、画像 /
        zip 等で本文抽出されないファイルもパス検索でヒットする。

        Args:
            query: 検索語。
            limit: 上限件数 (既定 50)。
            visible_file_ids: ACL 可視 file_id (None なら全可視)。

        Returns:
            ``FileHit`` のリスト。modified_at 降順 (新しい順)。
        """
        if not query:
            return []
        if limit <= 0:
            return []
        if visible_file_ids is not None and not visible_file_ids:
            return []

        from feature_locator.application.search.query_tokenizer import tokenize

        # T24-BS: 自然文クエリをトークン分割。
        # tokens が空のときだけ元クエリにフォールバック (記号のみクエリ等)。
        # tokens が 1 件以上なら、抽出後の名詞だけで検索する
        # (例:「賢者の本」→ tokens=['賢者'] → 元クエリ「賢者の本」では LIKE が
        # ヒットしないが、'賢者' なら 10 件 hit する)。
        tokens = tokenize(query, min_len=2)
        gw = self._gateway()

        if not tokens:
            search_terms = [query]
        else:
            search_terms = tokens

        # 各トークンで LIKE 検索を実行し、結果をマージ (file_id で重複除去)
        seen_file_ids: set[int] = set()
        merged_rows: list[Any] = []
        per_token_limit = max(limit, 20)
        for term in search_terms:
            rows = gw.search_files_by_path(
                term, limit=per_token_limit, visible_file_ids=visible_file_ids
            )
            for row in rows:
                if row.file_id in seen_file_ids:
                    continue
                seen_file_ids.add(row.file_id)
                merged_rows.append(row)
                if len(merged_rows) >= limit:
                    break
            if len(merged_rows) >= limit:
                break

        rows = merged_rows
        # T24-BS: トークン分割した場合は各トークンに対する match を判定
        terms_low = [t.lower() for t in search_terms]
        hits: list[FileHit] = []
        for row in rows:
            # match_in: どこにマッチしたか (3 軸の優先順、UI 表示用)
            # トークンのいずれかが該当軸に含まれれば match と判定
            label = (row.folder_label or "").lower()
            name_low = row.file_name.lower()
            path_low = row.source_path.lower()
            if any(t in label for t in terms_low):
                match_in = "folder"
            elif any(t in name_low for t in terms_low):
                match_in = "name"
            elif any(t in path_low for t in terms_low):
                match_in = "path"
            else:
                # 漢字等で LIKE がヒットしたが Python lower() では合わない場合
                # (LIKE は byte 比較、lower は Unicode case-fold)。安全側で path 扱い。
                match_in = "path"
            hits.append(
                FileHit(
                    file_id=row.file_id,
                    source_path=row.source_path,
                    file_name=row.file_name,
                    folder_label=row.folder_label,
                    match_in=match_in,
                )
            )
        return hits


    def search_bodies(
        self,
        query: str,
        *,
        limit: int = 30,
        visible_file_ids: set[int] | None = None,
    ) -> list[BodyHit]:
        """T24-AR: 本文 FTS5 (``body_fts``, trigram) を検索する。

        Word / Excel / PowerPoint / PDF / Markdown / TXT 等の本文に対する
        部分一致検索。日本語は 3-gram で index 済のため「先端点制御」のような
        熟語にもヒットする。

        Args:
            query: 検索語 (1〜2 文字でも動くが trigram 特性上ヒット数が膨大に
                なるため、ハンドラ側で 2 文字未満を弾くことを推奨)。
            limit: 上限件数 (既定 30)。
            visible_file_ids: ACL 可視 file_id (None なら全件可視)。

        Returns:
            ``BodyHit`` のリスト。modified_at 降順 (新しい順)。
        """
        if not query:
            return []
        if limit <= 0:
            return []
        if visible_file_ids is not None and not visible_file_ids:
            return []

        from feature_locator.application.search.query_tokenizer import (
            build_fts5_or_query,
            tokenize,
        )

        # T24-BS: 自然文クエリをトークン分割。3 文字以上のトークンのみ trigram FTS5 に
        # 渡す (3 文字未満は trigram が空ヒット返却するため)。
        tokens_3plus = tokenize(query, min_len=3)
        gw = self._gateway()

        if not tokens_3plus:
            # 元クエリで従来動作 (3 文字未満や記号のみのクエリ等)
            rows = gw.search_files_by_body(
                query, limit=limit, visible_file_ids=visible_file_ids
            )
        elif len(tokens_3plus) == 1:
            # 単一トークンならそのまま (既存挙動と同一)
            rows = gw.search_files_by_body(
                tokens_3plus[0], limit=limit, visible_file_ids=visible_file_ids
            )
        else:
            # 複数トークンは FTS5 'A OR B OR C' 構文で 1 クエリ実行
            fts_query = build_fts5_or_query(tokens_3plus)
            rows = gw.search_files_by_body(
                fts_query, limit=limit, visible_file_ids=visible_file_ids
            )
        hits: list[BodyHit] = []
        for row in rows:
            hits.append(
                BodyHit(
                    file_id=row.file_id,
                    source_path=row.source_path,
                    file_name=row.file_name,
                    folder_label=row.folder_label,
                    snippet=row.snippet,
                    modified_at=row.modified_at,
                )
            )
        return hits


def search_service_from_db_path(
    db_path: str | Path | None = None,
) -> SearchService:
    """DB パスから ``SearchService`` を生成する。"""
    path = str(db_path) if db_path is not None else get_default_db_path()
    return SearchService(db_path=path)


def search_service_from_engine(
    engine: Engine,
    *,
    db_path: str | Path | None = None,
) -> SearchService:
    """共有 ``Engine`` から ``SearchService`` を生成する (T24-M)。

    AppContainer / orchestrator がコネクションプールを共有するために
    使う。``db_path`` はログ表示用に保持される (任意)。
    """
    path = str(db_path) if db_path is not None else get_default_db_path()
    return SearchService(db_path=path, engine=engine)


__all__ = [
    "FEATURE_COUNT_WARN_THRESHOLD",
    "PER_FEATURE_FILE_LIMIT",
    "BodyHit",
    "FeatureHit",
    "FileHit",
    "SearchService",
    "search_service_from_db_path",
    "search_service_from_engine",
]
