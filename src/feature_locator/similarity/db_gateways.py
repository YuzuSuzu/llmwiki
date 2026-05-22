"""Similarity gateway 具象 (T10 Phase 4)。

``auth.db_gateways`` / ``acl.db_gateways`` / ``extraction.db_gateways`` と同型。
``application`` 層から ``db.raw`` を直接 import しないための薄い委譲層。

提供責務:
- ``feature_cooccurrence`` の UPSERT / 取得。
- ``file_groups`` の UPSERT / 代表登録 / メンバ更新。
- ``feature_similarity`` の UPSERT / 取得。
- ``feature_mentions`` の集計 (共起計算用)。
- ``files`` / ``folders`` の射影 (代表ファイル選定 + project-projects 集計用)。

トランザクション境界は ``db.raw`` 側の各関数が自前で持つ
(``acl.db_gateways`` と同じ設計)。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.db.raw import (
    feature_cooccurrence_repo,
    feature_similarity_repo,
    file_groups_repo,
)
from feature_locator.db.raw.feature_cooccurrence_repo import CooccurrenceUpsert
from feature_locator.db.raw.feature_similarity_repo import SimilarityUpsert
from feature_locator.db.raw.file_groups_repo import (
    FileForGroup,
    FileGroupRow,
)
from feature_locator.domain.models.similarity import (
    CooccurrencePair,
    FileGroup,
    SimilarFeature,
)

# Re-export raw DTOs so application 層が ``db.raw`` を import せずに使える。
__all__ = [
    "BodyHitRow",
    "CooccurrenceUpsert",
    "FeatureMentionRow",
    "FileForGroup",
    "FileGroupRow",
    "FileMetaRow",
    "SimilarityUpsert",
    "SqlAlchemySimilarityGateway",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeatureMentionRow:
    """``feature_mentions`` 集計用射影。"""

    mention_id: int
    feature_id: int | None
    file_id: int
    folder_path: str
    classifier_category: str | None


@dataclass(frozen=True)
class BodyHitRow:
    """T24-AQ: ``body_fts`` MATCH の 1 ヒット (DB 層 DTO)。

    Attributes:
        file_id: ``files.file_id``。
        snippet: FTS5 ``snippet()`` で得た本文抜粋 (``<mark>`` タグ含む)。
        source_path: 元ファイルの絶対パス。
        file_name: ファイル名。
        folder_label: ``folders.label``。
        modified_at: 更新日時 (UI 表示用、ISO8601 文字列)。
    """

    file_id: int
    snippet: str
    source_path: str
    file_name: str
    folder_label: str | None
    modified_at: str | None


@dataclass(frozen=True)
class FileMetaRow:
    """impact-analysis 表示用に必要な ``files`` + ``folders`` 射影。"""

    file_id: int
    source_path: str
    file_name: str
    folder_id: int
    folder_label: str | None
    modified_at: str | None
    classifier_category: str | None
    file_group_id: int | None


class SqlAlchemySimilarityGateway:
    """``application.similarity_service`` / ``application.impact_service`` 用の委譲層。"""

    def __init__(self, engine: Engine) -> None:
        """Args: engine: SQLAlchemy ``Engine``。"""
        self._engine = engine

    # ---- feature_cooccurrence ---------------------------------------------
    def bulk_upsert_cooccurrence(
        self, entries: Sequence[CooccurrenceUpsert]
    ) -> int:
        """共起ペア群を bulk UPSERT する。"""
        return feature_cooccurrence_repo.bulk_upsert_cooccurrence(self._engine, entries)

    def get_cooccurrence_for_feature(
        self, feature_id: int, *, limit: int
    ) -> list[CooccurrencePair]:
        """共起ペアを score 降順で取得する。"""
        return feature_cooccurrence_repo.get_cooccurrence_for_feature(
            self._engine, feature_id, limit=limit
        )

    def count_cooccurrence_pairs(self) -> int:
        """``feature_cooccurrence`` の総件数。"""
        return feature_cooccurrence_repo.count_cooccurrence_pairs(self._engine)

    # ---- file_groups ------------------------------------------------------
    def fetch_files_for_grouping(self) -> list[FileForGroup]:
        """グループ化対象ファイル一覧を返す。"""
        return file_groups_repo.fetch_files_for_grouping(self._engine)

    def clear_file_group_assignments(self) -> int:
        """既存の ``files.file_group_id`` をクリアする。"""
        return file_groups_repo.clear_file_group_assignments(self._engine)

    def persist_file_group(
        self,
        *,
        group_key: str,
        edit_distance_threshold: int,
        member_file_ids: Sequence[int],
        representative_file_id: int | None,
    ) -> int:
        """1 グループ分の UPSERT + メンバ登録 + 代表設定を 1 TX で実行する。

        Returns:
            ``group_id``。
        """
        with self._engine.begin() as conn:
            gid = file_groups_repo.upsert_file_group(
                conn,
                group_key=group_key,
                edit_distance_threshold=edit_distance_threshold,
            )
            for fid in member_file_ids:
                file_groups_repo.add_member(conn, group_id=gid, file_id=int(fid))
            if representative_file_id is not None:
                file_groups_repo.set_representative(
                    conn, group_id=gid, file_id=int(representative_file_id)
                )
        return gid

    def get_file_group(self, group_id: int) -> FileGroup | None:
        """1 グループ取得。"""
        return file_groups_repo.get_file_group(self._engine, group_id)

    def count_file_groups(self) -> int:
        """``file_groups`` 総数。"""
        return file_groups_repo.count_file_groups(self._engine)

    # ---- feature_similarity ----------------------------------------------
    def bulk_upsert_similarity(self, entries: Sequence[SimilarityUpsert]) -> int:
        """類似ペア群を bulk UPSERT する。"""
        return feature_similarity_repo.bulk_upsert_similarity(self._engine, entries)

    def get_similar_features(
        self, feature_id: int, *, limit: int
    ) -> list[SimilarFeature]:
        """類似 features を取得する。"""
        return feature_similarity_repo.get_similar_features(
            self._engine, feature_id, limit=limit
        )

    def count_similarity_pairs(self) -> int:
        """``feature_similarity`` の総件数。"""
        return feature_similarity_repo.count_similarity_pairs(self._engine)

    # ---- feature_mentions (集計参照のみ) ----------------------------------
    def fetch_mentions_for_cooccurrence(self) -> list[FeatureMentionRow]:
        """共起計算用に ``feature_mentions`` を一括取得する (feature_id NOT NULL)。"""
        sql = text(
            "SELECT mention_id, feature_id, file_id, folder_path, classifier_category "
            "  FROM feature_mentions "
            " WHERE feature_id IS NOT NULL "
            " ORDER BY feature_id, file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            FeatureMentionRow(
                mention_id=int(r[0]),
                feature_id=int(r[1]) if r[1] is not None else None,
                file_id=int(r[2]),
                folder_path=str(r[3]),
                classifier_category=(str(r[4]) if r[4] is not None else None),
            )
            for r in rows
        ]

    def fetch_files_for_feature(self, feature_id: int) -> list[FileMetaRow]:
        """指定 feature_id を含むファイルメタを返す (impact-analysis 用)。"""
        sql = text(
            "SELECT DISTINCT f.file_id, f.source_path, f.file_name, "
            "       f.folder_id, fo.label, f.modified_at, "
            "       f.classifier_category, f.file_group_id "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " ORDER BY f.file_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [_row_to_filemeta(r) for r in rows]

    def get_feature_by_id(self, feature_id: int) -> tuple[int, str] | None:
        """``feature_id`` → ``(feature_id, canonical_name)``。"""
        sql = text(
            "SELECT feature_id, canonical_name FROM features WHERE feature_id = :fid"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"fid": int(feature_id)}).fetchone()
        if row is None:
            return None
        return int(row[0]), str(row[1])

    def get_feature_by_name(self, name: str) -> tuple[int, str] | None:
        """canonical_name → ``(feature_id, canonical_name)``。"""
        if not name:
            return None
        sql = text(
            "SELECT feature_id, canonical_name FROM features WHERE canonical_name = :n"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"n": name}).fetchone()
        if row is None:
            return None
        return int(row[0]), str(row[1])

    def list_feature_names(self) -> list[tuple[int, str]]:
        """全 features の ``(feature_id, canonical_name)`` を返す。"""
        sql = text(
            "SELECT feature_id, canonical_name FROM features "
            "ORDER BY feature_id"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [(int(r[0]), str(r[1])) for r in rows]

    def fetch_visible_files_for_features(
        self,
        feature_ids: Sequence[int],
        *,
        visible_file_ids: set[int] | None,
    ) -> dict[int, list[FileMetaRow]]:
        """``feature_ids`` 群を 1 SQL でまとめて ``files`` JOIN し集約する。

        T24-L: SearchService の N+1 (機能ごとに 1 query) を 1 query に置換する。

        Args:
            feature_ids: 対象 feature_id 列 (重複/空 OK)。
            visible_file_ids: ACL で可視な file_id 集合。
                ``None`` の場合は全 file が可視扱い。
                空 set の場合は「誰も見えない」として空辞書を返す。

        Returns:
            ``{feature_id: [FileMetaRow, ...]}``。
            ヒットしなかった feature_id はキーから除外される。
        """
        # 早期 return: 空入力
        if not feature_ids:
            return {}
        # ACL で全件不可視
        if visible_file_ids is not None and not visible_file_ids:
            return {}

        # 重複除去 + int 化 (順序は問わない)
        unique_ids: list[int] = sorted({int(fid) for fid in feature_ids})
        if not unique_ids:
            return {}

        # SQLite の SQLITE_MAX_VARIABLE_NUMBER (デフォルト 999) を尊重し、
        # 大量 IN 句を chunk に分割して実行する。
        # T24-L: 一般的に検索 1 ページの上位 K 件しか対象にしないので
        # 通常は 1 chunk で完結するが、防御的に対応しておく。
        chunk_size = 500
        out: dict[int, list[FileMetaRow]] = {}
        with self._engine.connect() as conn:
            for start in range(0, len(unique_ids), chunk_size):
                chunk = unique_ids[start : start + chunk_size]
                placeholders = ", ".join(f":id{i}" for i in range(len(chunk)))
                params = {f"id{i}": fid for i, fid in enumerate(chunk)}
                # placeholders は固定文字列 ":id<N>" のみで動的に組み立てる。
                # 値は bind param 経由で渡すため SQL injection は発生しない。
                # ruff S608 は f-string SQL を一律で検出するため明示的に noqa する。
                sql = text(
                    "SELECT DISTINCT m.feature_id, f.file_id, f.source_path, "  # noqa: S608
                    "       f.file_name, f.folder_id, fo.label, f.modified_at, "
                    "       f.classifier_category, f.file_group_id "
                    "  FROM feature_mentions m "
                    "  JOIN files f ON f.file_id = m.file_id "
                    "  JOIN folders fo ON fo.folder_id = f.folder_id "
                    f" WHERE m.feature_id IN ({placeholders}) "
                    "   AND f.status = 'active' "
                    " ORDER BY m.feature_id, f.file_id"
                )
                rows = conn.execute(sql, params).fetchall()
                # 同一 (feature_id, file_id) ペアの重複 mention を防ぐため、
                # SELECT DISTINCT だけでなくアプリ側でも file_id 重複検出する。
                # (DISTINCT は全選択列に対して効くため、folder_label 等の差で
                #  重複が漏れる可能性があるため二重防御)。
                seen: dict[int, set[int]] = {}
                for r in rows:
                    fid = int(r[0])
                    file_id = int(r[1])
                    if visible_file_ids is not None and file_id not in visible_file_ids:
                        continue
                    if file_id in seen.setdefault(fid, set()):
                        continue
                    seen[fid].add(file_id)
                    meta = FileMetaRow(
                        file_id=file_id,
                        source_path=str(r[2]),
                        file_name=str(r[3]),
                        folder_id=int(r[4]),
                        folder_label=str(r[5]) if r[5] is not None else None,
                        modified_at=str(r[6]) if r[6] is not None else None,
                        classifier_category=str(r[7]) if r[7] is not None else None,
                        file_group_id=int(r[8]) if r[8] is not None else None,
                    )
                    out.setdefault(fid, []).append(meta)
        return out

    def search_files_by_path(
        self,
        query: str,
        *,
        limit: int = 100,
        visible_file_ids: set[int] | None = None,
    ) -> list[FileMetaRow]:
        """T24-AF: ファイルパス / ファイル名 / フォルダラベルの部分一致検索。

        Feature Locator は features (機能名) を中心に設計されているが、
        画像/zip 等で本文抽出できないファイルは features 化されない。
        本メソッドは「scan 済 files テーブル」自体を対象に LIKE 検索し、
        パス由来でユーザに到達経路を返すために追加された。

        Args:
            query: 検索語 (空文字は空リストを返す)。
            limit: SQL LIMIT。既定 100 件 (NFR-P 上限ガード)。
            visible_file_ids: ACL 可視 file_id (None なら全件可視)。

        Returns:
            ``FileMetaRow`` のリスト。``classifier_category`` /
            ``file_group_id`` はパス検索では取得しない (None)。
        """
        if not query:
            return []
        if visible_file_ids is not None and not visible_file_ids:
            return []
        # SQLite LIKE は ASCII 大文字小文字非区別、日本語は完全一致 byte 比較。
        # ``%query%`` で部分一致。先頭/末尾の `%` は固定値、query 自体は bind。
        like_pattern = f"%{query}%"
        sql = text(
            "SELECT f.file_id, f.source_path, f.file_name, "
            "       f.folder_id, fo.label, f.modified_at "
            "  FROM files f "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE f.status = 'active' "
            "   AND (f.source_path LIKE :q "
            "        OR f.file_name LIKE :q "
            "        OR fo.label LIKE :q) "
            " ORDER BY f.modified_at DESC NULLS LAST, f.file_id "
            " LIMIT :lim"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(
                sql, {"q": like_pattern, "lim": int(limit)}
            ).fetchall()
        out: list[FileMetaRow] = []
        for r in rows:
            file_id = int(r[0])
            if visible_file_ids is not None and file_id not in visible_file_ids:
                continue
            out.append(
                FileMetaRow(
                    file_id=file_id,
                    source_path=str(r[1]),
                    file_name=str(r[2]),
                    folder_id=int(r[3]),
                    folder_label=str(r[4]) if r[4] is not None else None,
                    modified_at=str(r[5]) if r[5] is not None else None,
                    classifier_category=None,
                    file_group_id=None,
                )
            )
        return out

    def search_files_by_body(
        self,
        query: str,
        *,
        limit: int = 50,
        visible_file_ids: set[int] | None = None,
        snippet_window: int = 80,
    ) -> list["BodyHitRow"]:
        """T24-AQ: ``body_fts`` (trigram FTS5) で本文検索する。

        Word / Excel / PowerPoint の本文 (markitdown で Markdown 化済) が
        ``files.body`` に格納され、トリガで ``body_fts`` に同期される。
        本メソッドは ``MATCH`` クエリで日本語含む本文を高速検索し、
        FTS5 組込み ``snippet()`` で抜粋を返す。

        Args:
            query: 検索語 (FTS5 用にエスケープ済の形で内部組立)。
            limit: SQL LIMIT (UI 表示件数の上限)。
            visible_file_ids: ACL 可視 file_id (None なら全件可視)。
            snippet_window: snippet 抜粋のトークン数 (FTS5 ``snippet`` 第 5 引数)。

        Returns:
            ``BodyHitRow`` のリスト。modified_at 降順 (新しい順)。
            FTS5 ``rank`` は trigram tokenizer では BM25 が機能しにくいため、
            並びは modified_at を優先する (UX 上、新しい資料を上位に出す)。

        備考:
            FTS5 trigram は 3 文字ごとに index されるため、2 文字以下の query は
            ヒット件数が膨大になりやすい。アプリ層で「3 文字未満は本文検索 skip」
            のガードを入れることを推奨。
        """
        if not query:
            return []
        if visible_file_ids is not None and not visible_file_ids:
            return []

        # FTS5 MATCH 構文の特殊文字 (" - * ( ) : 等) を含む query は
        # ダブルクオートで囲んで「フレーズ検索」として扱う。
        # 内部のダブルクオートは "" にエスケープ。
        safe_q = query.replace('"', '""')
        match_expr = f'"{safe_q}"'

        # FTS5 snippet(table, columnIdx, start, end, ellipsis, tokens)
        # columnIdx=0 (content), start/end タグは <mark> でハイライト表示用、
        # ellipsis='…'、tokens=snippet_window で前後文字を抜粋する。
        sql = text(
            "SELECT b.file_id, "
            "       snippet(body_fts, 0, '<mark>', '</mark>', '…', :win) AS snip, "
            "       f.source_path, f.file_name, fo.label, f.modified_at "
            "  FROM body_fts b "
            "  JOIN files f ON f.file_id = b.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE body_fts MATCH :q "
            "   AND f.status = 'active' "
            " ORDER BY f.modified_at DESC NULLS LAST, f.file_id "
            " LIMIT :lim"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(
                sql,
                {
                    "q": match_expr,
                    "lim": int(limit),
                    "win": int(snippet_window),
                },
            ).fetchall()

        out: list[BodyHitRow] = []
        for r in rows:
            file_id = int(r[0])
            if visible_file_ids is not None and file_id not in visible_file_ids:
                continue
            out.append(
                BodyHitRow(
                    file_id=file_id,
                    snippet=str(r[1] or ""),
                    source_path=str(r[2]),
                    file_name=str(r[3]),
                    folder_label=str(r[4]) if r[4] is not None else None,
                    modified_at=str(r[5]) if r[5] is not None else None,
                )
            )
        return out

    def fetch_body_excerpt(
        self,
        file_id: int,
        *,
        max_chars: int = 1200,
    ) -> str | None:
        """T24-AT: 指定 file_id の ``files.body`` 先頭を返す (LLM 根拠資料用)。

        Args:
            file_id: 対象ファイル ID。
            max_chars: 取得する最大文字数 (codex prompt 肥大化を防ぐため)。

        Returns:
            本文先頭 max_chars 文字。body が NULL or 空なら None。
        """
        sql = text(
            "SELECT body FROM files WHERE file_id = :fid AND status = 'active'"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"fid": int(file_id)}).fetchone()
        if row is None or not row[0]:
            return None
        body = str(row[0])
        if len(body) <= max_chars:
            return body
        return body[:max_chars] + "…"

    def get_archived_folder_ids(self) -> set[int]:
        """``folders.is_old_or_archive=1`` の ``folder_id`` 集合。"""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT folder_id FROM folders WHERE is_old_or_archive = 1"
                )
            ).fetchall()
        return {int(r[0]) for r in rows}

    def get_project_labels_for_feature(self, feature_id: int) -> list[dict[str, Any]]:
        """``feature-projects`` 用: feature → folder.label 集計。

        Returns:
            ``[{"label": "...", "folder_count": n, "file_count": m}, ...]``。
        """
        sql = text(
            "SELECT COALESCE(fo.label, '(unlabeled)') AS label, "
            "       COUNT(DISTINCT fo.folder_id) AS folder_count, "
            "       COUNT(DISTINCT f.file_id) AS file_count "
            "  FROM feature_mentions m "
            "  JOIN files f ON f.file_id = m.file_id "
            "  JOIN folders fo ON fo.folder_id = f.folder_id "
            " WHERE m.feature_id = :fid AND f.status = 'active' "
            " GROUP BY COALESCE(fo.label, '(unlabeled)') "
            " ORDER BY file_count DESC, label"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"fid": int(feature_id)}).fetchall()
        return [
            {
                "label": str(r[0]),
                "folder_count": int(r[1]),
                "file_count": int(r[2]),
            }
            for r in rows
        ]


def _row_to_filemeta(r: Any) -> FileMetaRow:
    return FileMetaRow(
        file_id=int(r[0]),
        source_path=str(r[1]),
        file_name=str(r[2]),
        folder_id=int(r[3]),
        folder_label=str(r[4]) if r[4] is not None else None,
        modified_at=str(r[5]) if r[5] is not None else None,
        classifier_category=str(r[6]) if r[6] is not None else None,
        file_group_id=int(r[7]) if r[7] is not None else None,
    )
