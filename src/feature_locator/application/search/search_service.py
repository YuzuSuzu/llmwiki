"""機能検索ファサード (T12 Phase 6 / FR-08)。

設計判断:
    本サービスは Query API ハンドラから呼ばれるため ``application`` 層に置く。
    ``db.raw`` を直接 import しない (import-linter 契約)。
    内部では既存 ``similarity.db_gateways.SqlAlchemySimilarityGateway``
    のみを使い、feature_id / canonical_name / file_count 等を返す。

MVP 制限:
    - FTS5 を使った高度なランキングは T17 で実装予定。
    - 現在は ``canonical_name`` 部分一致 (case-insensitive) + ACL フィルタ。
    - score は単純に「マッチ長 / 名前長」を用いる (将来 BM25 に差し替え可)。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.engine import Engine

from feature_locator.db.connection import create_app_engine, get_default_db_path

logger = logging.getLogger(__name__)

#: 1 機能あたりに紐づくファイル件数の上限 (重い JOIN を避ける)。
PER_FEATURE_FILE_LIMIT: int = 200


@dataclass(frozen=True)
class FeatureHit:
    """検索結果 1 件 (application 層 DTO)。"""

    feature_id: int
    canonical_name: str
    score: float
    file_count: int
    project_labels: tuple[str, ...] = field(default_factory=tuple)
    snippet: str | None = None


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
        self._engine = engine

    def _resolve_engine(self) -> Engine:
        """共有 engine が無い場合のみ ``create_app_engine`` を呼ぶ (T24-M)。"""
        return self._engine if self._engine is not None else create_app_engine(self._db_path)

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
        if not query:
            return []
        engine = self._resolve_engine()
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)
        all_features = gw.list_feature_names()
        scored: list[tuple[float, int, str]] = []
        for fid, name in all_features:
            sc = _score(name, query)
            if sc <= 0.0:
                continue
            scored.append((sc, fid, name))
        scored.sort(key=lambda t: (-t[0], t[1]))

        # offset + limit 適用 (in-memory)
        page = scored[offset : offset + limit]
        hits: list[FeatureHit] = []
        for sc, fid, name in page:
            files = gw.fetch_files_for_feature(fid)
            allowed = [
                f
                for f in files
                if visible_file_ids is None or f.file_id in visible_file_ids
            ]
            if not allowed and visible_file_ids is not None:
                # ACL で全て弾かれたら結果から除外
                continue
            labels = tuple(
                sorted({f.folder_label for f in allowed if f.folder_label})
            )
            hits.append(
                FeatureHit(
                    feature_id=int(fid),
                    canonical_name=name,
                    score=float(sc),
                    file_count=min(len(allowed), PER_FEATURE_FILE_LIMIT),
                    project_labels=labels,
                    snippet=None,
                )
            )
        return hits

    def total_matching(
        self, query: str, *, visible_file_ids: set[int] | None
    ) -> int:
        """総一致件数 (cursor pagination の表示用、ACL 反映)。"""
        if not query:
            return 0
        engine = self._resolve_engine()
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)
        total = 0
        for fid, name in gw.list_feature_names():
            if _score(name, query) <= 0.0:
                continue
            if visible_file_ids is None:
                total += 1
            else:
                files = gw.fetch_files_for_feature(fid)
                if any(f.file_id in visible_file_ids for f in files):
                    total += 1
        return total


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
    "PER_FEATURE_FILE_LIMIT",
    "FeatureHit",
    "SearchService",
    "search_service_from_db_path",
    "search_service_from_engine",
]
