"""``MarkdownWikiRenderer``: 機能 / フォルダ / 索引ページの Markdown 生成 (T11 Phase 5)。

f-string ベースで Markdown を組み立てる (Jinja2 非依存)。Wiki テンプレ
分離は将来 (T11 v2 もしくは T18) に Jinja2 化を検討する。

出典:
- doc/output/01_requirements.md v1.0 FR-07
- doc/output/02_functional_design.md v0.4 §5.1
- doc/output/08_feature_extraction_example.md v0.2

import-linter 整合:
    本ファイルは ``infrastructure`` 層なので ``domain`` を import 可、
    ``db.raw`` は禁止 → ``feature_locator.wiki.db_gateways`` 経由。
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Final

from feature_locator.domain.models.wiki import WikiPage, WikiRenderTarget
from feature_locator.infrastructure.time.utc_clock import aware_utc_now
from feature_locator.wiki.db_gateways import (
    FeatureSummary,
    FolderSummary,
    MentionWithSnippet,
    SqlAlchemyWikiGateway,
    WikiFileRow,
)

logger = logging.getLogger(__name__)

#: 機能ページに載せる代表ファイル件数上限。
MAX_REPRESENTATIVE_FILES: Final[int] = 5

#: 機能ページ「関連フォルダ」セクションに載せる件数上限。
MAX_RELATED_FOLDERS: Final[int] = 20

#: 機能ページ「類似機能」セクションに載せる件数上限。
MAX_SIMILAR_FEATURES: Final[int] = 10

#: 根拠スニペットの 1 件あたり最大表示文字数。
SNIPPET_PREVIEW_CHARS: Final[int] = 200

#: 根拠スニペット最大件数 (機能ページ)。
MAX_SNIPPET_ROWS: Final[int] = MAX_SIMILAR_FEATURES

#: 索引ページ (similar) に載せる pair 数上限。
MAX_INDEX_SIMILAR_ROWS: Final[int] = 200


def _safe_segment(name: str, *, max_len: int = 80) -> str:
    """ファイル名に使えない文字を ``_`` に置換し ``max_len`` で切り詰める。

    Windows / Linux 双方の禁則文字 ``\\/:*?"<>|`` + 制御文字を変換し、
    また長すぎるパスや空文字を防ぐ (NFR-S-09 配信前のサニタイズ)。
    """
    bad = set('\\/:*?"<>|')
    cleaned = "".join("_" if c in bad or ord(c) < 0x20 else c for c in name)
    cleaned = cleaned.strip(" .")
    if not cleaned:
        cleaned = "_"
    return cleaned[:max_len]


def _md_escape(value: str) -> str:
    """Markdown table cell 用に ``|`` / 改行をエスケープする。"""
    if value is None:
        return ""
    return value.replace("|", r"\|").replace("\r", "").replace("\n", " ")


def _truncate(value: str | None, limit: int) -> str:
    """``value`` を ``limit`` 文字で省略する (末尾 ``...``)。"""
    if not value:
        return ""
    text = value.replace("\r", "").replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "..."


def _format_front_matter(meta: dict[str, object]) -> str:
    """YAML 風 front matter を生成する (依存なしの簡易版)。"""
    lines = ["---"]
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, bool):
            lines.append(f"{k}: {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            lines.append(f"{k}: {v}")
        else:
            s = str(v).replace("\n", " ")
            lines.append(f'{k}: "{s}"')
    lines.append("---")
    return "\n".join(lines)


class MarkdownWikiRenderer:
    """``WikiPageRenderer`` 具象実装。f-string で Markdown を組み立てる。

    Attributes:
        wiki_dir: 出力ルート (``state/wiki`` 等の絶対パス)。
        gateway: ``SqlAlchemyWikiGateway``。
        run_id: 現在の Wiki 生成 ``run_id`` (front matter / log 用)。
        generated_at: 生成タイムスタンプ (ISO8601)。
    """

    def __init__(
        self,
        *,
        wiki_dir: Path,
        gateway: SqlAlchemyWikiGateway,
        run_id: str,
        generated_at: datetime | None = None,
    ) -> None:
        """初期化。"""
        self._wiki_dir = Path(wiki_dir)
        self._gateway = gateway
        self._run_id = run_id
        # T24-J: **tz-aware UTC** に統一 (Issue P1 #1)。
        # Wiki front matter の ISO 文字列は ``+00:00`` 接尾辞付きになり、
        # 過去 (naive 出力) との互換は読み手 (人間) に影響なし。
        now_aware = generated_at or aware_utc_now()
        self._generated_at = now_aware.isoformat(timespec="seconds")

    # ------------------------------------------------------------------
    # WikiPageRenderer Protocol 実装
    # ------------------------------------------------------------------
    def render_feature(self, feature_id: int) -> WikiPage:
        """機能 1 件分の Markdown ページを返す (FR-07)。

        Raises:
            LookupError: 機能が存在しない。
        """
        feature = self._gateway.get_feature(feature_id)
        if feature is None:
            raise LookupError(f"feature not found: feature_id={feature_id}")

        files = self._gateway.fetch_files_for_feature(feature_id)
        snippets = self._gateway.fetch_mention_snippets(feature_id, limit=MAX_SNIPPET_ROWS)
        similar = self._gateway.fetch_similar_features(feature_id, limit=MAX_SIMILAR_FEATURES)
        projects = self._gateway.fetch_project_labels_for_feature(feature_id)
        aliases = self._gateway.get_aliases(feature_id)

        rep_files = [f for f in files if f.is_representative][:MAX_REPRESENTATIVE_FILES]
        if not rep_files:
            rep_files = files[:MAX_REPRESENTATIVE_FILES]

        related_folders = self._dedup_folders(files, limit=MAX_RELATED_FOLDERS)

        front_matter: dict[str, object] = {
            "kind": "feature",
            "feature_id": feature.feature_id,
            "canonical_name": feature.canonical_name,
            "run_id": self._run_id,
            "generated_at": self._generated_at,
        }
        body = self._build_feature_body(
            feature=feature,
            rep_files=rep_files,
            related_folders=related_folders,
            similar=similar,
            snippets=snippets,
            projects=projects,
            aliases=aliases,
        )
        content = _format_front_matter(front_matter) + "\n\n" + body
        path = self._feature_page_path(feature)
        return WikiPage(path=path, content=content, front_matter=front_matter)

    def render_folder(self, folder_id: int) -> WikiPage:
        """フォルダ 1 件分の Markdown ページを返す (FR-07)。

        Raises:
            LookupError: フォルダが存在しない。
        """
        folder = self._gateway.get_folder(folder_id)
        if folder is None:
            raise LookupError(f"folder not found: folder_id={folder_id}")

        files = self._gateway.fetch_files_for_folder(folder_id)
        features = self._gateway.fetch_features_for_folder(folder_id)
        rep_files = [f for f in files if f.is_representative][:MAX_REPRESENTATIVE_FILES]
        if not rep_files:
            rep_files = files[:MAX_REPRESENTATIVE_FILES]

        front_matter: dict[str, object] = {
            "kind": "folder",
            "folder_id": folder.folder_id,
            "folder_path": folder.folder_path,
            "label": folder.label,
            "archived": folder.is_old_or_archive,
            "run_id": self._run_id,
            "generated_at": self._generated_at,
        }
        body = self._build_folder_body(
            folder=folder, rep_files=rep_files, features=features, files=files
        )
        content = _format_front_matter(front_matter) + "\n\n" + body
        path = self._folder_page_path(folder)
        return WikiPage(path=path, content=content, front_matter=front_matter)

    def render_index(self, target: WikiRenderTarget) -> WikiPage:
        """索引ページを返す (FR-07)。

        Args:
            target: ``INDEX_FEATURE_TO_FOLDER`` / ``INDEX_SIMILAR`` / ``LOG``。

        Raises:
            ValueError: ``target`` が ``FEATURE`` / ``FOLDER`` の場合
                (機能/フォルダ単体は ``render_feature/render_folder``)。
        """
        if target == WikiRenderTarget.INDEX_FEATURE_TO_FOLDER:
            return self._render_index_feature_to_folder()
        if target == WikiRenderTarget.INDEX_SIMILAR:
            return self._render_index_similar()
        if target == WikiRenderTarget.LOG:
            return self._render_log_header()
        raise ValueError(f"unsupported render target: {target!r}")

    # ------------------------------------------------------------------
    # path 計算
    # ------------------------------------------------------------------
    def _feature_page_path(self, feature: FeatureSummary) -> Path:
        seg = _safe_segment(feature.canonical_name)
        return self._wiki_dir / "features" / f"{feature.feature_id:06d}_{seg}.md"

    def _folder_page_path(self, folder: FolderSummary) -> Path:
        # folder_path は絶対パスや UNC を含むので、folder_id + label/末尾名で安定化
        label_seg = _safe_segment(folder.label or "")
        tail = _safe_segment(Path(folder.folder_path).name or folder.folder_path)
        seg = (label_seg + "_" + tail).strip("_") or "folder"
        return self._wiki_dir / "folders" / f"{folder.folder_id:06d}_{seg}.md"

    def _index_path(self, name: str) -> Path:
        return self._wiki_dir / "indexes" / f"{name}.md"

    def log_path(self) -> Path:
        """``log.md`` のパスを返す。"""
        return self._wiki_dir / "log.md"

    # ------------------------------------------------------------------
    # 機能ページ本文
    # ------------------------------------------------------------------
    def _build_feature_body(
        self,
        *,
        feature: FeatureSummary,
        rep_files: list[WikiFileRow],
        related_folders: list[tuple[str, str | None]],
        similar: list[tuple[int, str, float, str | None]],
        snippets: list[MentionWithSnippet],
        projects: list[tuple[str, int, int]],
        aliases: list[str],
    ) -> str:
        """機能ページの Markdown 本文を組み立てる。"""
        lines: list[str] = []
        lines.append(f"# 機能: {feature.canonical_name}")
        lines.append("")
        lines.append(f"- feature_id: {feature.feature_id}")
        lines.append(f"- feature_type: {feature.feature_type or '(未分類)'}")
        if feature.description_short:
            lines.append(f"- description: {feature.description_short}")
        if aliases:
            lines.append(f"- aliases: {', '.join(aliases)}")
        lines.append("")

        lines.append("## 代表ファイル")
        lines.append("")
        if rep_files:
            lines.append("| path | category | modified_at | label |")
            lines.append("|---|---|---|---|")
            for f in rep_files:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            _md_escape(f.source_path),
                            _md_escape(f.classifier_category or "-"),
                            _md_escape(f.modified_at or "-"),
                            _md_escape(f.folder_label or "-"),
                        ]
                    )
                    + " |"
                )
        else:
            lines.append("_(該当ファイルなし)_")
        lines.append("")

        lines.append("## 関連フォルダ")
        lines.append("")
        if related_folders:
            lines.append("| folder_path | label |")
            lines.append("|---|---|")
            for fp, lbl in related_folders:
                lines.append(f"| {_md_escape(fp)} | {_md_escape(lbl or '-')} |")
        else:
            lines.append("_(関連フォルダなし)_")
        lines.append("")

        lines.append("## 類似機能")
        lines.append("")
        if similar:
            lines.append("| feature_id | canonical_name | score | reason |")
            lines.append("|---:|---|---:|---|")
            for fid, name, score, reason in similar:
                lines.append(
                    f"| {fid} | {_md_escape(name)} | {score:.3f} | {_md_escape(reason or '-')} |"
                )
        else:
            lines.append("_(類似機能の事前計算結果なし)_")
        lines.append("")

        lines.append("## 根拠スニペット")
        lines.append("")
        if snippets:
            for s in snippets:
                preview = _truncate(s.snippet, SNIPPET_PREVIEW_CHARS)
                lines.append(
                    f"- `{_md_escape(s.source_path)}` "
                    f"[{s.detected_by or '-'} / conf={s.confidence:.2f}]"
                )
                if preview:
                    lines.append(f"  > {preview}")
        else:
            lines.append("_(スニペット未登録)_")
        lines.append("")

        lines.append("## プロジェクト一覧")
        lines.append("")
        if projects:
            lines.append("| label | folder_count | file_count |")
            lines.append("|---|---:|---:|")
            for label, fc, ffc in projects:
                lines.append(f"| {_md_escape(label)} | {fc} | {ffc} |")
        else:
            lines.append("_(プロジェクト集計なし)_")
        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _dedup_folders(files: list[WikiFileRow], *, limit: int) -> list[tuple[str, str | None]]:
        """``files`` から (folder_path, label) を dedup して返す。"""
        seen: set[str] = set()
        out: list[tuple[str, str | None]] = []
        for f in files:
            if f.folder_path in seen:
                continue
            seen.add(f.folder_path)
            out.append((f.folder_path, f.folder_label))
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------------
    # フォルダページ本文
    # ------------------------------------------------------------------
    def _build_folder_body(
        self,
        *,
        folder: FolderSummary,
        rep_files: list[WikiFileRow],
        features: list[FeatureSummary],
        files: list[WikiFileRow],
    ) -> str:
        """フォルダページの Markdown 本文を組み立てる。"""
        lines: list[str] = []
        lines.append(f"# フォルダ: {folder.label or folder.folder_path}")
        lines.append("")
        if folder.is_old_or_archive:
            lines.append("> WARNING: このフォルダは ``archived`` フラグ付き (FR-29)。")
            lines.append("")
        lines.append(f"- folder_id: {folder.folder_id}")
        lines.append(f"- folder_path: {folder.folder_path}")
        if folder.folder_type:
            lines.append(f"- folder_type: {folder.folder_type}")
        if folder.label:
            lines.append(f"- label: {folder.label}")
        lines.append("")

        if folder.summary_short:
            lines.append("## 主題")
            lines.append("")
            lines.append(folder.summary_short)
            lines.append("")
        if folder.main_topics:
            lines.append("## トピック")
            lines.append("")
            lines.append(folder.main_topics)
            lines.append("")

        lines.append("## 含まれる機能")
        lines.append("")
        if features:
            lines.append("| feature_id | canonical_name | feature_type |")
            lines.append("|---:|---|---|")
            for fe in features:
                lines.append(
                    f"| {fe.feature_id} | {_md_escape(fe.canonical_name)} | "
                    f"{_md_escape(fe.feature_type or '-')} |"
                )
        else:
            lines.append("_(機能 mention なし)_")
        lines.append("")

        lines.append("## 代表ファイル")
        lines.append("")
        if rep_files:
            lines.append("| path | category | modified_at |")
            lines.append("|---|---|---|")
            for f in rep_files:
                lines.append(
                    f"| {_md_escape(f.source_path)} | "
                    f"{_md_escape(f.classifier_category or '-')} | "
                    f"{_md_escape(f.modified_at or '-')} |"
                )
        else:
            lines.append("_(代表ファイル無し)_")
        lines.append("")

        lines.append(f"## 含まれるファイル (active: {len(files)} 件)")
        lines.append("")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 索引ページ
    # ------------------------------------------------------------------
    def _render_index_feature_to_folder(self) -> WikiPage:
        """機能 → フォルダ索引を生成する。"""
        features = self._gateway.list_features()
        lines = ["# 索引: 機能 → フォルダ", ""]
        if features:
            lines.append("| feature_id | canonical_name | folder_paths |")
            lines.append("|---:|---|---|")
            for fe in features:
                files = self._gateway.fetch_files_for_feature(fe.feature_id)
                folders = self._dedup_folders(files, limit=MAX_RELATED_FOLDERS)
                folder_text = ", ".join(_md_escape(fp) for fp, _ in folders) or "-"
                lines.append(
                    f"| {fe.feature_id} | {_md_escape(fe.canonical_name)} | {folder_text} |"
                )
        else:
            lines.append("_(features 未登録)_")
        lines.append("")
        front_matter: dict[str, object] = {
            "kind": "index_feature_to_folder",
            "run_id": self._run_id,
            "generated_at": self._generated_at,
        }
        content = _format_front_matter(front_matter) + "\n\n" + "\n".join(lines)
        return WikiPage(
            path=self._index_path("feature_to_folder"),
            content=content,
            front_matter=front_matter,
        )

    def _render_index_similar(self) -> WikiPage:
        """類似機能ペアの索引を生成する。"""
        pairs = self._gateway.fetch_all_similar_pairs(limit=MAX_INDEX_SIMILAR_ROWS)
        lines = ["# 索引: 類似機能ペア", ""]
        if pairs:
            lines.append("| left | right | score | reason |")
            lines.append("|---|---|---:|---|")
            for left_id, left_name, right_id, right_name, score, reason in pairs:
                lines.append(
                    f"| {left_id}: {_md_escape(left_name)} | "
                    f"{right_id}: {_md_escape(right_name)} | "
                    f"{score:.3f} | {_md_escape(reason or '-')} |"
                )
        else:
            lines.append("_(feature_similarity 未登録)_")
        lines.append("")
        front_matter: dict[str, object] = {
            "kind": "index_similar",
            "run_id": self._run_id,
            "generated_at": self._generated_at,
        }
        content = _format_front_matter(front_matter) + "\n\n" + "\n".join(lines)
        return WikiPage(
            path=self._index_path("similar"),
            content=content,
            front_matter=front_matter,
        )

    def _render_log_header(self) -> WikiPage:
        """``log.md`` のヘッダのみを返す (内容は append で蓄積)。"""
        front_matter: dict[str, object] = {
            "kind": "log",
            "run_id": self._run_id,
            "generated_at": self._generated_at,
        }
        body = "# Wiki 生成ログ\n\n各行: run_id / target / id / status / message\n"
        content = _format_front_matter(front_matter) + "\n\n" + body
        return WikiPage(
            path=self.log_path(),
            content=content,
            front_matter=front_matter,
        )


__all__ = [
    "MAX_INDEX_SIMILAR_ROWS",
    "MAX_RELATED_FOLDERS",
    "MAX_REPRESENTATIVE_FILES",
    "MAX_SIMILAR_FEATURES",
    "MAX_SNIPPET_ROWS",
    "SNIPPET_PREVIEW_CHARS",
    "MarkdownWikiRenderer",
]
