"""ImpactAnalysisService (T10 Phase 4 / FR-29)。

機能 1 件について「影響を受けるファイル群」を 5 カテゴリ別に集計する。
NFR-S-10 (類似計算前 ACL フィルタ) を満たすため、``requesting_sid`` が
指定された場合は ``AclQueryService.get_visible_file_ids`` で
visible 集合に絞り込む。

import-linter 整合:
    本ファイルは ``feature_locator.application`` 配下のため、``db.raw``
    を直接 import しない。``feature_locator.similarity.db_gateways``
    経由でアクセスする。
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sqlalchemy.engine import Engine

if TYPE_CHECKING:
    from feature_locator.similarity.db_gateways import SqlAlchemySimilarityGateway

from feature_locator.application.similarity_service import (
    DEFAULT_IMPACT_LIMIT,
    DEFAULT_SIMILAR_LIMIT,
)
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.feature import FileCategory
from feature_locator.domain.models.similarity import (
    CooccurrencePair,
    FileRef,
    ImpactReport,
)

logger = logging.getLogger(__name__)

#: ファイル整列用 default score (recency 不明時)。
DEFAULT_FILE_SCORE: Final[float] = 0.5


def _parse_modified_at(value: str | None) -> datetime | None:
    """ISO8601 文字列を datetime に変換する (失敗 None)。"""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace(" ", "T"))
    except ValueError:
        return None


def _category_from_str(raw: str | None) -> FileCategory:
    """``files.classifier_category`` 文字列を Enum 化する (不明は OTHER)。"""
    if not raw:
        return FileCategory.OTHER
    try:
        return FileCategory(raw)
    except ValueError:
        return FileCategory.OTHER


@dataclass(frozen=True)
class _AclFilter:
    """ACL フィルタリングの最小インタフェース (NFR-S-10)。

    visible_file_ids が ``None`` の場合は全件可視 (フィルタ無効) として扱う。
    """

    visible_file_ids: set[int] | None

    @classmethod
    def disabled(cls) -> _AclFilter:
        """フィルタ無効 (admin 等)。"""
        return cls(visible_file_ids=None)

    def allows(self, file_id: int) -> bool:
        """指定 file_id が可視か。"""
        if self.visible_file_ids is None:
            return True
        return int(file_id) in self.visible_file_ids


class ImpactAnalysisService:
    """``analyze(feature_id)`` で ``ImpactReport`` を返す。

    依存:
        - ``SqlAlchemySimilarityGateway`` (DB 委譲)。
        - 任意で ``AclQueryService`` (NFR-S-10 visibility filter)。
    """

    def __init__(
        self,
        *,
        db_path: str | None = None,
        acl_query_service: object | None = None,
        impact_limit: int = DEFAULT_IMPACT_LIMIT,
        similar_limit: int = DEFAULT_SIMILAR_LIMIT,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            db_path: DB パス上書き。
            acl_query_service: ``check_*`` を備えた ``AclQueryService`` 互換。
                ``None`` ならフィルタ無効 (admin / テスト)。
            impact_limit: 共起 features 上限。
            similar_limit: 類似 features 上限 (将来用)。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` なら
                各メソッド内で都度生成 (従来動作)。AppContainer / CLI から
                共有 engine を注入することで毎リクエスト生成を解消する。
        """
        self._db_path = db_path or get_default_db_path()
        self._acl = acl_query_service
        self._impact_limit = int(impact_limit)
        self._similar_limit = int(similar_limit)
        self._engine = engine

    def _resolve_engine(self) -> Engine:
        """共有 engine が無い場合のみ ``create_app_engine`` を呼ぶ (T24-M)。"""
        return self._engine if self._engine is not None else create_app_engine(self._db_path)

    # ------------------------------------------------------------------
    def analyze(
        self,
        feature_ref: int | str,
        *,
        requesting_sid: str | None = None,
    ) -> ImpactReport:
        """feature_id または canonical_name を起点に影響範囲を集計する。

        Args:
            feature_ref: ``int`` (feature_id) または ``str`` (canonical_name)。
            requesting_sid: NFR-S-10 visibility filter 用 SID。
                ``None`` の場合は filter 無効 (admin / テスト)。

        Returns:
            ``ImpactReport``。

        Raises:
            LookupError: feature が見つからない。
        """
        engine = self._resolve_engine()  # T24-M: 共有 engine 優先
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)
        feature = self._resolve_feature(gw, feature_ref)
        if feature is None:
            raise LookupError(f"feature not found: {feature_ref!r}")
        feature_id, feature_name = feature

        # ACL フィルタ取得 (NFR-S-10: 類似計算「前」に絞り込む)
        acl_filter = self._build_acl_filter(requesting_sid)

        # 共起 features 取得 (上位 N)
        cooc = gw.get_cooccurrence_for_feature(
            feature_id, limit=self._impact_limit
        )

        # 関連ファイル取得 + 分類
        files = gw.fetch_files_for_feature(feature_id)
        archived_folder_ids = gw.get_archived_folder_ids()

        categorized: dict[FileCategory, list[FileRef]] = defaultdict(list)
        archived: list[FileRef] = []
        rep_file: FileRef | None = None
        rep_group_seen: set[int] = set()

        modifieds = [_parse_modified_at(f.modified_at) for f in files]
        valid_dts = [d for d in modifieds if d is not None]
        newest = max(valid_dts) if valid_dts else None
        oldest = min(valid_dts) if valid_dts else None

        for f, dt in zip(files, modifieds, strict=False):
            if not acl_filter.allows(f.file_id):
                continue
            score = self._recency_to_score(dt, newest, oldest)
            ref = FileRef(
                file_id=int(f.file_id),
                path=str(f.source_path),
                score=float(score),
                project_label=f.folder_label,
                modified_at=f.modified_at,
                archived=bool(f.folder_id in archived_folder_ids),
            )
            if ref.archived:
                archived.append(ref)
            else:
                category = _category_from_str(f.classifier_category)
                categorized[category].append(ref)
            # 代表ファイル: file_group_id が representative_file_id と一致するもの
            if (
                rep_file is None
                and f.file_group_id is not None
                and f.file_group_id not in rep_group_seen
            ):
                fg = gw.get_file_group(int(f.file_group_id))
                rep_group_seen.add(int(f.file_group_id))
                if fg is not None and fg.representative_file_id == f.file_id:
                    rep_file = ref

        # カテゴリ内で recency desc に整列
        sorted_categorized: dict[FileCategory, tuple[FileRef, ...]] = {}
        for cat, refs in categorized.items():
            sorted_categorized[cat] = tuple(
                sorted(refs, key=lambda r: (-r.score, r.file_id))
            )
        # 不在カテゴリも空で埋める (UI/JSON 表示安定)
        for cat in FileCategory:
            sorted_categorized.setdefault(cat, ())

        meta: dict[str, object] = {
            "feature_id": int(feature_id),
            "feature_name": feature_name,
            "cooccurrence_count": len(cooc),
            "files_total": sum(len(v) for v in sorted_categorized.values())
            + len(archived),
            "acl_filtered": requesting_sid is not None,
        }
        return ImpactReport(
            feature_id=int(feature_id),
            feature_name=feature_name,
            co_occurring=tuple(cooc),
            categorized=sorted_categorized,
            archived=tuple(
                sorted(archived, key=lambda r: (-r.score, r.file_id))
            ),
            representative_file=rep_file,
            meta=meta,
        )

    def get_similar_features(
        self, feature_ref: int | str
    ) -> list[dict[str, object]]:
        """``feature_similarity`` から類似 features を取得する (CLI 用)。"""
        engine = self._resolve_engine()  # T24-M: 共有 engine 優先
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)
        feature = self._resolve_feature(gw, feature_ref)
        if feature is None:
            raise LookupError(f"feature not found: {feature_ref!r}")
        feature_id, _ = feature
        similars = gw.get_similar_features(feature_id, limit=self._similar_limit)
        result: list[dict[str, object]] = []
        for s in similars:
            other = gw.get_feature_by_id(s.similar_feature_id)
            result.append(
                {
                    "feature_id": int(s.similar_feature_id),
                    "canonical_name": other[1] if other else "",
                    "score": float(s.score),
                    "reason": s.reason,
                    "computed_by": s.computed_by,
                }
            )
        return result

    def get_project_labels(
        self, feature_ref: int | str
    ) -> dict[str, object]:
        """feature → folder.label 集計 (feature-projects 用)。"""
        engine = self._resolve_engine()  # T24-M: 共有 engine 優先
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)
        feature = self._resolve_feature(gw, feature_ref)
        if feature is None:
            raise LookupError(f"feature not found: {feature_ref!r}")
        feature_id, name = feature
        labels = gw.get_project_labels_for_feature(feature_id)
        return {
            "feature_id": int(feature_id),
            "feature_name": name,
            "projects": labels,
        }

    # ------------------------------------------------------------------
    def _resolve_feature(
        self, gw: SqlAlchemySimilarityGateway, feature_ref: int | str
    ) -> tuple[int, str] | None:
        """``int`` / ``str`` どちらでも feature を解決する。"""
        if isinstance(feature_ref, int) or (
            isinstance(feature_ref, str) and feature_ref.isdigit()
        ):
            try:
                fid = int(feature_ref)
            except (TypeError, ValueError):
                return None
            return gw.get_feature_by_id(fid)
        return gw.get_feature_by_name(str(feature_ref))

    def _build_acl_filter(self, requesting_sid: str | None) -> _AclFilter:
        """ACL filter 構築 (NFR-S-10)。"""
        if requesting_sid is None or self._acl is None:
            return _AclFilter.disabled()
        try:
            visible = self._resolve_visible_sync(requesting_sid)
        except Exception as exc:
            logger.warning(
                "impact-analysis acl filter failed; treat as empty",
                extra={"error": str(exc)},
            )
            return _AclFilter(visible_file_ids=set())
        return _AclFilter(visible_file_ids=set(visible))

    def _resolve_visible_sync(self, sid: str) -> set[int]:
        """``AclQueryService.get_visible_file_ids`` (async) を同期実行する。

        FastAPI ハンドラなど既に event loop が走るスレッドから呼ばれた場合は、
        ``asyncio.run`` がネスト不可で ``RuntimeError`` を投げるため、別 thread に
        loop を立てて実行する (``concurrent.futures`` 経由)。
        本サービス自体の async 化は API 後方互換のため未実施 (Major-T10-4)。
        """
        if self._acl is None:
            return set()

        def _runner() -> set[int]:
            coroutine = self._acl.get_visible_file_ids(sid)  # type: ignore[attr-defined,union-attr]
            return asyncio.run(coroutine)

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            # event loop が存在しない (CLI 等) → 直接 asyncio.run で良い
            return _runner()
        # event loop 内 (FastAPI ハンドラ等) → 別 thread で完結させる
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(_runner)
            return future.result()

    @staticmethod
    def _recency_to_score(
        target: datetime | None,
        newest: datetime | None,
        oldest: datetime | None,
    ) -> float:
        """``target`` を 0..1 のスコアに線形変換する (newest=1.0)。"""
        if target is None or newest is None or oldest is None:
            return DEFAULT_FILE_SCORE
        if newest <= oldest:
            return 1.0
        total = (newest - oldest).total_seconds()
        if total <= 0:
            return 1.0
        pos = (target - oldest).total_seconds() / total
        return max(0.0, min(1.0, pos))


def impact_service_from_db_path(
    db_path: str | Path | None = None,
    *,
    acl_query_service: object | None = None,
) -> ImpactAnalysisService:
    """DB パスから ``ImpactAnalysisService`` を生成する (CLI / テスト用)。"""
    path = str(db_path) if db_path is not None else get_default_db_path()
    return ImpactAnalysisService(
        db_path=path,
        acl_query_service=acl_query_service,
    )


def impact_service_from_engine(
    engine: Engine,
    *,
    db_path: str | Path | None = None,
    acl_query_service: object | None = None,
) -> ImpactAnalysisService:
    """共有 ``Engine`` から ``ImpactAnalysisService`` を生成する (T24-M)。

    AppContainer / orchestrator がコネクションプールを共有するための
    エントリ。``analyze`` / ``get_similar_features`` / ``get_project_labels``
    が毎呼び出しで engine を生成していた旧挙動を解消する。
    """
    path = str(db_path) if db_path is not None else get_default_db_path()
    return ImpactAnalysisService(
        db_path=path,
        acl_query_service=acl_query_service,
        engine=engine,
    )


def cooccurrence_to_json(pair: CooccurrencePair) -> dict[str, object]:
    """CooccurrencePair → JSON 表示用 dict 変換ヘルパ。"""
    return {
        "feature_left": int(pair.feature_left),
        "feature_right": int(pair.feature_right),
        "same_file_count": int(pair.same_file_count),
        "same_folder_count": int(pair.same_folder_count),
        "score": float(pair.score),
    }


def file_ref_to_json(ref: FileRef) -> dict[str, object]:
    """FileRef → JSON 表示用 dict 変換ヘルパ。"""
    return {
        "file_id": int(ref.file_id),
        "path": ref.path,
        "score": float(ref.score),
        "project_label": ref.project_label,
        "modified_at": ref.modified_at,
        "archived": bool(ref.archived),
    }


def impact_report_to_json(report: ImpactReport) -> dict[str, object]:
    """``ImpactReport`` を CLI JSON 表示用 dict に変換する。"""
    return {
        "feature_id": int(report.feature_id),
        "feature_name": report.feature_name,
        "co_occurring": [cooccurrence_to_json(p) for p in report.co_occurring],
        "categorized": {
            cat.value: [file_ref_to_json(r) for r in refs]
            for cat, refs in report.categorized.items()
        },
        "archived": [file_ref_to_json(r) for r in report.archived],
        "representative_file": (
            file_ref_to_json(report.representative_file)
            if report.representative_file is not None
            else None
        ),
        "meta": report.meta,
    }


__all__ = [
    "DEFAULT_FILE_SCORE",
    "ImpactAnalysisService",
    "cooccurrence_to_json",
    "file_ref_to_json",
    "impact_report_to_json",
    "impact_service_from_db_path",
    "impact_service_from_engine",
]
