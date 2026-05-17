"""SimilarityService オーケストレーション (T10 Phase 4)。

提供サービス:
    - ``SimilarityService.run_once``: file_groups / feature_cooccurrence
      / feature_similarity を 1 サイクル分事前計算する。

動作概要:
    1. ``file_groups`` 事前計算 (FR-27):
       同フォルダ内ファイルに対し ``BkTreeIndex`` で編集距離 ≤ 3 かつ
       先頭 2 文字一致のクラスタを作り、各クラスタの代表ファイルを
       ``0.6*recency + 0.4*naming`` で選定する。
    2. ``feature_cooccurrence`` 事前計算 (FR-29):
       ``feature_mentions`` を JOIN して (left<right) ペアごとに
       same_file_count / same_folder_count を集計し、
       ``0.6*same_file + 0.4*same_folder`` を 0..1 に正規化する。
    3. ``feature_similarity`` 事前計算 (FR-06):
       共起スコア + 文字列類似 (BkTreeIndex) を組み合わせ、
       ``feature_similarity`` テーブルに UPSERT する。

import-linter 整合:
    本ファイルは ``feature_locator.application`` 配下のため、``db.raw``
    を直接 import しない。``feature_locator.similarity.db_gateways``
    経由でアクセスする (auth / acl / extraction と同型)。

NFR-R-01: 1 グループ / 1 ペア失敗で全体停止しない。
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sqlalchemy.engine import Engine

if TYPE_CHECKING:
    from feature_locator.similarity.db_gateways import (
        FileForGroup,
        SqlAlchemySimilarityGateway,
    )

from feature_locator.config import Config, load_config
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.similarity import (
    DEFAULT_EDIT_DISTANCE_THRESHOLD,
)
from feature_locator.domain.ports.edit_distance import EditDistanceIndex
from feature_locator.infrastructure.similarity.bk_tree import BkTreeIndex
from feature_locator.infrastructure.similarity.naming_score import NamingScorer

logger = logging.getLogger(__name__)

#: 既定の汎用辞書パス (NamingScorer 用)。
DEFAULT_DICT_PATH: Final[str] = "config/dict/general.yaml"

#: 編集距離閾値 (FD §4.2)。
EDIT_DISTANCE_THRESHOLD: Final[int] = DEFAULT_EDIT_DISTANCE_THRESHOLD

#: 先頭一致を要求する文字数 (誤クラスタ抑制)。
PREFIX_MATCH_LENGTH: Final[int] = 2

#: 代表ファイル選定の重み。
REPRESENTATIVE_WEIGHT_RECENCY: Final[float] = 0.6
REPRESENTATIVE_WEIGHT_NAMING: Final[float] = 0.4

#: 共起スコアの重み (same_file を強めに評価)。
COOCCURRENCE_WEIGHT_SAME_FILE: Final[float] = 0.6
COOCCURRENCE_WEIGHT_SAME_FOLDER: Final[float] = 0.4

#: 類似 features を絞る既定上限。
DEFAULT_SIMILAR_LIMIT: Final[int] = 10

#: 影響範囲調査での共起取得上限。
DEFAULT_IMPACT_LIMIT: Final[int] = 20

#: feature_similarity の最小スコア (これ未満は保存しない)。
SIMILARITY_MIN_SCORE: Final[float] = 0.01


@dataclass
class SimilarityReport:
    """``SimilarityService.run_once`` の集計レポート。"""

    run_id: str
    groups_created: int = 0
    cooccurrence_pairs: int = 0
    similarity_pairs: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        """人間向けサマリ文字列。"""
        return (
            f"SimilarityReport(run_id={self.run_id} "
            f"groups={self.groups_created} cooc={self.cooccurrence_pairs} "
            f"sim={self.similarity_pairs} errors={len(self.errors)})"
        )


def _make_run_id() -> str:
    """run_id を生成する。"""
    return f"sim-{uuid.uuid4().hex[:12]}"


def _parse_modified_at(value: str | None) -> datetime | None:
    """ISO8601 文字列を ``datetime`` に変換する (失敗時 None)。"""
    if not value:
        return None
    try:
        # SQLite CURRENT_TIMESTAMP は ``YYYY-MM-DD HH:MM:SS`` 形式
        return datetime.fromisoformat(value.replace(" ", "T"))
    except ValueError:
        return None


def _recency_score(
    target: datetime | None, newest: datetime | None, oldest: datetime | None
) -> float:
    """``target`` の最終更新を 0..1 のスコアにする。

    Args:
        target: 評価対象。
        newest: グループ内最新の datetime。
        oldest: グループ内最古の datetime。

    Returns:
        最新 = 1.0、最古 = 0.0 の線形補間。情報不足は 0.5。
    """
    if target is None or newest is None or oldest is None:
        return 0.5
    if newest <= oldest:
        return 1.0
    total = (newest - oldest).total_seconds()
    if total <= 0:
        return 1.0
    pos = (target - oldest).total_seconds() / total
    return max(0.0, min(1.0, pos))


class SimilarityService:
    """1 サイクルの類似計算ユースケース調整役。"""

    def __init__(
        self,
        config: Config,
        *,
        db_path: str | None = None,
        edit_distance_index: EditDistanceIndex | None = None,
        naming_scorer: NamingScorer | None = None,
        dict_path: Path | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            config: ロード済 ``Config``。
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定。
            edit_distance_index: 注入する ``EditDistanceIndex`` (テスト用)。
            naming_scorer: 注入する ``NamingScorer`` (テスト用)。
            dict_path: 辞書 YAML 上書き。``None`` なら DEFAULT_DICT_PATH。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` なら従来動作。
        """
        self._config = config
        self._db_path = db_path or get_default_db_path()
        self._dict_path = Path(dict_path) if dict_path else Path(DEFAULT_DICT_PATH)
        self._edit_index: EditDistanceIndex = (
            edit_distance_index if edit_distance_index is not None else BkTreeIndex()
        )
        self._naming = (
            naming_scorer
            if naming_scorer is not None
            else NamingScorer.from_dict_path(self._dict_path)
        )
        self._engine = engine

    @classmethod
    def from_config_path(
        cls, config_path: Path, *, db_path: str | None = None
    ) -> SimilarityService:
        """YAML パスから ``SimilarityService`` を生成する。"""
        cfg = load_config(Path(config_path))
        return cls(cfg, db_path=db_path)

    @classmethod
    def from_engine(
        cls,
        config: Config,
        engine: Engine,
        *,
        db_path: str | None = None,
        edit_distance_index: EditDistanceIndex | None = None,
        naming_scorer: NamingScorer | None = None,
        dict_path: Path | None = None,
    ) -> SimilarityService:
        """共有 ``Engine`` から ``SimilarityService`` を生成する (T24-M)。"""
        return cls(
            config,
            db_path=db_path,
            edit_distance_index=edit_distance_index,
            naming_scorer=naming_scorer,
            dict_path=dict_path,
            engine=engine,
        )

    def run_once(self) -> SimilarityReport:
        """1 サイクル分の事前計算を実行する。

        Returns:
            ``SimilarityReport``。
        """
        run_id = _make_run_id()
        report = SimilarityReport(run_id=run_id)

        # T24-M: 共有 engine 優先
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)
        from feature_locator.similarity.db_gateways import (
            SqlAlchemySimilarityGateway,
        )

        gw = SqlAlchemySimilarityGateway(engine)

        # Phase 1: file_groups
        try:
            report.groups_created = self._compute_file_groups(gw, run_id=run_id)
        except Exception as exc:  # NFR-R-01
            logger.exception("similarity: file_groups failure", extra={"run_id": run_id})
            report.errors.append(
                {"phase": "file_groups", "error": f"{type(exc).__name__}"}
            )

        # Phase 2: feature_cooccurrence
        try:
            report.cooccurrence_pairs = self._compute_cooccurrence(gw, run_id=run_id)
        except Exception as exc:  # NFR-R-01
            logger.exception(
                "similarity: cooccurrence failure", extra={"run_id": run_id}
            )
            report.errors.append(
                {"phase": "cooccurrence", "error": f"{type(exc).__name__}"}
            )

        # Phase 3: feature_similarity
        try:
            report.similarity_pairs = self._compute_similarity(gw, run_id=run_id)
        except Exception as exc:  # NFR-R-01
            logger.exception(
                "similarity: similarity failure", extra={"run_id": run_id}
            )
            report.errors.append(
                {"phase": "similarity", "error": f"{type(exc).__name__}"}
            )

        logger.info(
            "similarity: done",
            extra={"run_id": run_id, "report": report.summary()},
        )
        return report

    # ------------------------------------------------------------------
    # Phase 1: file_groups (FR-27)
    # ------------------------------------------------------------------
    def _compute_file_groups(
        self, gw: SqlAlchemySimilarityGateway, *, run_id: str
    ) -> int:
        """``file_groups`` を事前計算し、永続化件数を返す。"""
        files = gw.fetch_files_for_grouping()
        if not files:
            logger.info(
                "similarity: no files to group", extra={"run_id": run_id}
            )
            return 0

        # 既存割り当てをクリア (冪等性)
        gw.clear_file_group_assignments()

        # フォルダ単位で BK-tree を組み、クラスタリング。
        groups_persisted = 0
        by_folder: dict[int, list[FileForGroup]] = defaultdict(list)
        folder_paths: dict[int, str] = {}
        for f in files:
            by_folder[f.folder_id].append(f)
            folder_paths.setdefault(f.folder_id, f.folder_path)

        for folder_id, members in by_folder.items():
            if len(members) < 2:
                continue
            try:
                groups_persisted += self._cluster_folder(
                    gw,
                    folder_id=folder_id,
                    folder_path=folder_paths.get(folder_id, ""),
                    members=members,
                    run_id=run_id,
                )
            except Exception as exc:  # NFR-R-01 単一フォルダ失敗で停止しない
                logger.exception(
                    "similarity: folder cluster failure",
                    extra={"run_id": run_id, "folder_id": folder_id},
                )
                # 例外は上位で集計 (report.errors) するが、ここでは続行のみ。
                _ = exc
                continue

        return groups_persisted

    def _cluster_folder(
        self,
        gw: SqlAlchemySimilarityGateway,
        *,
        folder_id: int,
        folder_path: str,
        members: list[FileForGroup],
        run_id: str,
    ) -> int:
        """1 フォルダ内ファイルをクラスタリングし、永続化する。"""
        # BK-tree 構築は file_name (拡張子込み) ベース
        names = [m.file_name for m in members]
        index: EditDistanceIndex = BkTreeIndex()
        index.build(names)

        by_name: dict[str, list[FileForGroup]] = defaultdict(list)
        for m in members:
            by_name[m.file_name].append(m)

        visited: set[str] = set()
        clusters: list[list[FileForGroup]] = []
        for m in members:
            if m.file_name in visited:
                continue
            # クラスタ生成: 自分 + 距離 <= 3 かつ先頭 2 文字一致
            candidates = index.query(m.file_name, max_distance=EDIT_DISTANCE_THRESHOLD)
            cluster_names: list[str] = []
            for name, _d in candidates:
                if name in visited:
                    continue
                if name[:PREFIX_MATCH_LENGTH] != m.file_name[:PREFIX_MATCH_LENGTH]:
                    continue
                cluster_names.append(name)
            if not cluster_names:
                continue
            for name in cluster_names:
                visited.add(name)
            # 単独 (= len(cluster_names) == 1 で同名複数なし) は file_group を作らない
            cluster_files = [
                file_record
                for name in cluster_names
                for file_record in by_name[name]
            ]
            if len(cluster_files) < 2:
                # 同名複数 (duplicate) もグループ化対象とするが、
                # 1 ファイルしかない場合はスキップする。
                continue
            clusters.append(cluster_files)

        if not clusters:
            return 0

        persisted = 0
        for idx, cluster in enumerate(clusters):
            rep_id = self._select_representative(cluster)
            group_key = self._make_group_key(
                folder_path=folder_path, folder_id=folder_id, index=idx, cluster=cluster
            )
            try:
                gw.persist_file_group(
                    group_key=group_key,
                    edit_distance_threshold=EDIT_DISTANCE_THRESHOLD,
                    member_file_ids=[c.file_id for c in cluster],
                    representative_file_id=rep_id,
                )
            except Exception:
                logger.exception(
                    "similarity: persist_file_group failed",
                    extra={
                        "run_id": run_id,
                        "folder_id": folder_id,
                        "group_key": group_key,
                    },
                )
                continue
            persisted += 1
        return persisted

    def _select_representative(self, cluster: list[FileForGroup]) -> int | None:
        """``0.6*recency + 0.4*naming`` で代表ファイル ID を返す。"""
        if not cluster:
            return None
        modified = [
            (_parse_modified_at(c.modified_at), c) for c in cluster
        ]
        valid_dts = [dt for dt, _ in modified if dt is not None]
        newest = max(valid_dts) if valid_dts else None
        oldest = min(valid_dts) if valid_dts else None

        best_id: int | None = None
        best_score = -1.0
        for dt, c in modified:
            recency = _recency_score(dt, newest, oldest)
            naming = self._naming.score_name(c.file_name)
            total = (
                REPRESENTATIVE_WEIGHT_RECENCY * recency
                + REPRESENTATIVE_WEIGHT_NAMING * naming
            )
            # tie-break: 同点なら file_id が小さい方
            if total > best_score or (
                abs(total - best_score) < 1e-9
                and best_id is not None
                and c.file_id < best_id
            ):
                best_score = total
                best_id = c.file_id
        return best_id

    @staticmethod
    def _make_group_key(
        *, folder_path: str, folder_id: int, index: int, cluster: list[FileForGroup]
    ) -> str:
        """ユニークな ``group_key`` を生成する。"""
        sample_name = cluster[0].file_name[:PREFIX_MATCH_LENGTH] if cluster else "_"
        # folder_id + index を組み合わせて UNIQUE を保証
        return f"fg::{folder_id}::{sample_name}::{index}"

    # ------------------------------------------------------------------
    # Phase 2: feature_cooccurrence (FR-29)
    # ------------------------------------------------------------------
    def _compute_cooccurrence(
        self, gw: SqlAlchemySimilarityGateway, *, run_id: str
    ) -> int:
        """``feature_cooccurrence`` を再計算する。"""
        mentions = gw.fetch_mentions_for_cooccurrence()
        if not mentions:
            logger.info(
                "similarity: no mentions for cooccurrence",
                extra={"run_id": run_id},
            )
            return 0

        # feature_id → file_id 集合 / folder_path 集合
        feature_files: dict[int, set[int]] = defaultdict(set)
        feature_folders: dict[int, set[str]] = defaultdict(set)
        for m in mentions:
            if m.feature_id is None:
                continue
            feature_files[m.feature_id].add(m.file_id)
            feature_folders[m.feature_id].add(m.folder_path)

        feature_ids = sorted(feature_files.keys())
        if len(feature_ids) < 2:
            return 0

        max_files = max(len(s) for s in feature_files.values()) or 1
        max_folders = max(len(s) for s in feature_folders.values()) or 1

        entries = []
        from feature_locator.similarity.db_gateways import CooccurrenceUpsert

        for i, fa in enumerate(feature_ids):
            files_a = feature_files[fa]
            folders_a = feature_folders[fa]
            for fb in feature_ids[i + 1 :]:
                files_b = feature_files[fb]
                folders_b = feature_folders[fb]
                same_file = len(files_a & files_b)
                same_folder = len(folders_a & folders_b)
                if same_file == 0 and same_folder == 0:
                    continue
                score = (
                    COOCCURRENCE_WEIGHT_SAME_FILE * (same_file / max_files)
                    + COOCCURRENCE_WEIGHT_SAME_FOLDER * (same_folder / max_folders)
                )
                entries.append(
                    CooccurrenceUpsert(
                        feature_left=int(fa),
                        feature_right=int(fb),
                        same_file_count=int(same_file),
                        same_folder_count=int(same_folder),
                        score=float(min(1.0, max(0.0, score))),
                    )
                )

        if not entries:
            return 0
        gw.bulk_upsert_cooccurrence(entries)
        return len(entries)

    # ------------------------------------------------------------------
    # Phase 3: feature_similarity (FR-06)
    # ------------------------------------------------------------------
    def _compute_similarity(
        self, gw: SqlAlchemySimilarityGateway, *, run_id: str
    ) -> int:
        """共起 + 文字列距離から ``feature_similarity`` を再計算する。"""
        feature_pairs = gw.list_feature_names()
        if len(feature_pairs) < 2:
            return 0

        # 文字列類似は BK-tree で全 features を組む
        index: EditDistanceIndex = BkTreeIndex()
        names = [name for _fid, name in feature_pairs]
        index.build(names)
        name_to_id = {name: fid for fid, name in feature_pairs}

        from feature_locator.similarity.db_gateways import SimilarityUpsert

        entries: list[SimilarityUpsert] = []
        for fid, name in feature_pairs:
            # 共起ペアを取得し、reason=co_occurrence で登録
            try:
                cooc = gw.get_cooccurrence_for_feature(fid, limit=DEFAULT_SIMILAR_LIMIT)
            except Exception:
                logger.exception(
                    "similarity: get_cooccurrence_for_feature failed",
                    extra={"run_id": run_id, "feature_id": fid},
                )
                cooc = []
            for pair in cooc:
                other = (
                    pair.feature_right
                    if pair.feature_left == fid
                    else pair.feature_left
                )
                if other == fid:
                    continue
                if pair.score < SIMILARITY_MIN_SCORE:
                    continue
                entries.append(
                    SimilarityUpsert(
                        feature_id=int(fid),
                        similar_feature_id=int(other),
                        score=float(pair.score),
                        reason="co_occurrence",
                        computed_by="co_occurrence",
                    )
                )

            # 文字列類似: 編集距離 <= 2 の機能名を score = 1 - d/max_len で出す
            try:
                matches = index.query(name, max_distance=2)
            except Exception:
                logger.exception(
                    "similarity: edit_distance query failed",
                    extra={"run_id": run_id, "feature_id": fid},
                )
                matches = []
            for matched, distance in matches:
                if matched == name:
                    continue
                other_id = name_to_id.get(matched)
                if other_id is None or other_id == fid:
                    continue
                denom = max(len(name), len(matched), 1)
                score = max(0.0, 1.0 - (distance / denom))
                if score < SIMILARITY_MIN_SCORE:
                    continue
                entries.append(
                    SimilarityUpsert(
                        feature_id=int(fid),
                        similar_feature_id=int(other_id),
                        score=float(score),
                        reason="edit_distance",
                        computed_by="edit_distance",
                    )
                )

        if not entries:
            return 0
        # (feature_id, similar_feature_id) UNIQUE なので、後勝ち UPSERT で OK。
        gw.bulk_upsert_similarity(entries)
        return len(entries)


__all__ = [
    "COOCCURRENCE_WEIGHT_SAME_FILE",
    "COOCCURRENCE_WEIGHT_SAME_FOLDER",
    "DEFAULT_IMPACT_LIMIT",
    "DEFAULT_SIMILAR_LIMIT",
    "EDIT_DISTANCE_THRESHOLD",
    "PREFIX_MATCH_LENGTH",
    "REPRESENTATIVE_WEIGHT_NAMING",
    "REPRESENTATIVE_WEIGHT_RECENCY",
    "SimilarityReport",
    "SimilarityService",
]
