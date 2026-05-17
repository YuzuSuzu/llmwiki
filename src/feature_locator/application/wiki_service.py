"""WikiService オーケストレーション (T11 Phase 5、FR-07)。

``WikiService.run_once`` で 1 サイクルの Wiki 全件再生成を実行する。

動作概要:
    1. ``state/wiki/`` 配下に ``features/`` / ``folders/`` / ``indexes/``
       を準備する (mkdir parents=True, exist_ok=True)。
    2. 全 features を ``MarkdownWikiRenderer.render_feature`` で生成し、
       ``atomic_write`` で永続化する。
    3. 全 folders を ``MarkdownWikiRenderer.render_folder`` で生成し、
       ``atomic_write`` で永続化する。
    4. 索引 2 種 (``feature_to_folder`` / ``similar``) を生成。
    5. ``wiki/log.md`` に append (NFR-R-01 部分失敗の許容)。
       failure があっても run_once は最後まで走り切る。

import-linter 整合:
    本ファイルは ``application`` 層なので ``db.raw`` を直接 import せず
    ``feature_locator.wiki.db_gateways`` 経由でアクセス
    (auth / acl / extraction / similarity と同型)。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from sqlalchemy.engine import Engine

from feature_locator.config import Config, load_config
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.wiki import (
    WikiPage,
    WikiRenderReport,
    WikiRenderTarget,
)
from feature_locator.domain.ports.wiki_renderer import WikiPageRenderer
from feature_locator.infrastructure.time.utc_clock import aware_utc_now
from feature_locator.wiki.atomic_swap import append_log_line, atomic_write

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """**tz-aware UTC** で現在時刻を返す (T24-J、naive UTC 廃止)。"""
    return aware_utc_now()

#: 既定の Wiki 出力ルート (NFR-S-09 配信は API 経由限定)。
DEFAULT_WIKI_DIR: Final[Path] = Path("state/wiki")


def _make_run_id() -> str:
    """run_id を生成する (``wiki-<uuid12>``)。"""
    return f"wiki-{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class _RenderTask:
    """1 ページ生成の単位 (failure ハンドリング用)。

    Attributes:
        target: 種別。
        identity: feature_id / folder_id / index 名のような識別子。
    """

    target: WikiRenderTarget
    identity: str


class WikiService:
    """1 サイクルの Wiki 全件再生成ユースケース調整役 (FR-07)。"""

    def __init__(
        self,
        config: Config,
        *,
        db_path: str | None = None,
        wiki_dir: Path | None = None,
        renderer: WikiPageRenderer | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            config: ロード済 ``Config`` (将来 ``wiki.*`` セクション拡張用)。
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定。
            wiki_dir: 出力ルート (省略時 ``state/wiki``)。
            renderer: 注入する ``WikiPageRenderer`` (テスト用)。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` なら従来動作。
        """
        self._config = config
        self._db_path = db_path or get_default_db_path()
        self._wiki_dir = Path(wiki_dir) if wiki_dir else DEFAULT_WIKI_DIR
        self._injected_renderer = renderer
        self._engine = engine

    @classmethod
    def from_config_path(
        cls,
        config_path: Path,
        *,
        db_path: str | None = None,
        wiki_dir: Path | None = None,
    ) -> WikiService:
        """YAML パスから ``WikiService`` を生成する (CLI 用 factory)。"""
        cfg = load_config(Path(config_path))
        return cls(cfg, db_path=db_path, wiki_dir=wiki_dir)

    @classmethod
    def from_engine(
        cls,
        config: Config,
        engine: Engine,
        *,
        db_path: str | None = None,
        wiki_dir: Path | None = None,
        renderer: WikiPageRenderer | None = None,
    ) -> WikiService:
        """共有 ``Engine`` から ``WikiService`` を生成する (T24-M)。"""
        return cls(
            config,
            db_path=db_path,
            wiki_dir=wiki_dir,
            renderer=renderer,
            engine=engine,
        )

    def run_once(self) -> WikiRenderReport:
        """1 サイクル分の Wiki 再生成を実行する (PoC は full regeneration)。

        Returns:
            ``WikiRenderReport``。
        """
        run_id = _make_run_id()
        generated_at = _utc_now()
        report = WikiRenderReport(run_id=run_id, wiki_dir=str(self._wiki_dir.resolve()))

        # 出力ルートを準備
        try:
            self._ensure_wiki_dirs()
        except OSError as exc:
            logger.exception(
                "wiki: mkdir failed",
                extra={"run_id": run_id, "wiki_dir": str(self._wiki_dir)},
            )
            report.errors.append(
                {
                    "target": "mkdir",
                    "id": str(self._wiki_dir),
                    "error": type(exc).__name__,
                }
            )
            return report

        # Renderer / Gateway を構築 (T24-M: 共有 engine 優先)
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)
        from feature_locator.wiki.db_gateways import SqlAlchemyWikiGateway

        gateway = SqlAlchemyWikiGateway(engine)

        renderer: WikiPageRenderer
        if self._injected_renderer is not None:
            renderer = self._injected_renderer
        else:
            from feature_locator.infrastructure.wiki.markdown_renderer import (
                MarkdownWikiRenderer,
            )

            renderer = MarkdownWikiRenderer(
                wiki_dir=self._wiki_dir,
                gateway=gateway,
                run_id=run_id,
                generated_at=generated_at,
            )

        # log.md にヘッダ生成 (上書きではなく、なければ作成)
        log_page = renderer.render_index(WikiRenderTarget.LOG)
        if not log_page.path.exists():
            try:
                atomic_write(log_page.path, log_page.content)
                report.indexes_rendered += 1
            except OSError as exc:
                logger.warning(
                    "wiki: log header write failed",
                    extra={"run_id": run_id, "error": type(exc).__name__},
                )
                report.errors.append(
                    {"target": "log_header", "id": "log.md", "error": type(exc).__name__}
                )

        # features 全件
        features = gateway.list_features()
        for fe in features:

            def _produce_feature(fid: int = fe.feature_id) -> WikiPage:
                return renderer.render_feature(fid)

            ok = self._safe_write(
                renderer,
                _RenderTask(target=WikiRenderTarget.FEATURE, identity=str(fe.feature_id)),
                _produce_feature,
                report=report,
            )
            if ok:
                report.features_rendered += 1
                self._append_log(
                    log_page.path,
                    run_id=run_id,
                    target=WikiRenderTarget.FEATURE,
                    identity=str(fe.feature_id),
                    status="ok",
                    message=fe.canonical_name,
                )

        # folders 全件
        folders = gateway.list_folders()
        for fo in folders:

            def _produce_folder(fid: int = fo.folder_id) -> WikiPage:
                return renderer.render_folder(fid)

            ok = self._safe_write(
                renderer,
                _RenderTask(target=WikiRenderTarget.FOLDER, identity=str(fo.folder_id)),
                _produce_folder,
                report=report,
            )
            if ok:
                report.folders_rendered += 1
                self._append_log(
                    log_page.path,
                    run_id=run_id,
                    target=WikiRenderTarget.FOLDER,
                    identity=str(fo.folder_id),
                    status="ok",
                    message=fo.label or fo.folder_path,
                )

        # 索引 2 種
        for index_target in (
            WikiRenderTarget.INDEX_FEATURE_TO_FOLDER,
            WikiRenderTarget.INDEX_SIMILAR,
        ):

            def _produce_index(t: WikiRenderTarget = index_target) -> WikiPage:
                return renderer.render_index(t)

            ok = self._safe_write(
                renderer,
                _RenderTask(target=index_target, identity=index_target.value),
                _produce_index,
                report=report,
            )
            if ok:
                report.indexes_rendered += 1
                self._append_log(
                    log_page.path,
                    run_id=run_id,
                    target=index_target,
                    identity=index_target.value,
                    status="ok",
                    message="rendered",
                )

        # 完了 log
        try:
            append_log_line(
                log_page.path,
                _format_log_line(
                    run_id=run_id,
                    target=WikiRenderTarget.LOG,
                    identity="-",
                    status="done",
                    message=report.summary(),
                ),
            )
        except OSError as exc:
            logger.warning(
                "wiki: log append (done) failed",
                extra={"run_id": run_id, "error": type(exc).__name__},
            )
            report.errors.append(
                {"target": "log_append", "id": "done", "error": type(exc).__name__}
            )

        logger.info(
            "wiki: done",
            extra={"run_id": run_id, "report": report.summary()},
        )
        return report

    # ------------------------------------------------------------------
    def _ensure_wiki_dirs(self) -> None:
        """``features`` / ``folders`` / ``indexes`` を mkdir する。"""
        for sub in ("features", "folders", "indexes"):
            (self._wiki_dir / sub).mkdir(parents=True, exist_ok=True)

    def _safe_write(
        self,
        renderer: WikiPageRenderer,
        task: _RenderTask,
        produce: Callable[[], WikiPage],
        *,
        report: WikiRenderReport,
    ) -> bool:
        """1 ページの render + atomic_write を安全に実行する (NFR-R-01)。

        Returns:
            ``True`` なら成功、``False`` なら部分失敗 (report.errors 追記)。
        """
        try:
            page = produce()
        except LookupError as exc:
            logger.warning(
                "wiki: render not found",
                extra={"target": task.target.value, "id": task.identity},
            )
            report.errors.append(
                {
                    "target": task.target.value,
                    "id": task.identity,
                    "error": f"LookupError: {exc}",
                }
            )
            return False
        except Exception as exc:  # NFR-R-01 部分失敗
            logger.exception(
                "wiki: render failed",
                extra={"target": task.target.value, "id": task.identity},
            )
            report.errors.append(
                {
                    "target": task.target.value,
                    "id": task.identity,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            return False
        # 出力データのバリデーション (空コンテンツガード)
        if not page.content or not page.content.strip():
            logger.warning(
                "wiki: empty content skip",
                extra={"target": task.target.value, "id": task.identity},
            )
            report.errors.append(
                {
                    "target": task.target.value,
                    "id": task.identity,
                    "error": "empty_content",
                }
            )
            return False
        try:
            atomic_write(page.path, page.content)
        except OSError as exc:
            logger.exception(
                "wiki: atomic_write failed",
                extra={"target": task.target.value, "id": task.identity},
            )
            report.errors.append(
                {
                    "target": task.target.value,
                    "id": task.identity,
                    "error": type(exc).__name__,
                }
            )
            return False
        return True

    @staticmethod
    def _append_log(
        log_path: Path,
        *,
        run_id: str,
        target: WikiRenderTarget,
        identity: str,
        status: str,
        message: str,
    ) -> None:
        """``log.md`` に 1 行 append する (失敗は warning に下げて続行)。"""
        try:
            append_log_line(
                log_path,
                _format_log_line(
                    run_id=run_id,
                    target=target,
                    identity=identity,
                    status=status,
                    message=message,
                ),
            )
        except OSError:
            logger.warning(
                "wiki: log append failed",
                extra={"run_id": run_id, "target": target.value, "id": identity},
            )


def _format_log_line(
    *,
    run_id: str,
    target: WikiRenderTarget,
    identity: str,
    status: str,
    message: str,
) -> str:
    """``log.md`` 用の 1 行を整形する。"""
    safe_msg = message.replace("\n", " ").replace("|", "/")
    timestamp = _utc_now().isoformat(timespec="seconds")
    return (
        f"- {timestamp} | run_id={run_id} | target={target.value} "
        f"| id={identity} | status={status} | {safe_msg}"
    )


def list_default_targets(features: Iterable[int], folders: Iterable[int]) -> list[_RenderTask]:
    """テスト用ヘルパ: features / folders ID 列から ``_RenderTask`` を組む。"""
    out: list[_RenderTask] = []
    for fid in features:
        out.append(_RenderTask(target=WikiRenderTarget.FEATURE, identity=str(fid)))
    for fid in folders:
        out.append(_RenderTask(target=WikiRenderTarget.FOLDER, identity=str(fid)))
    return out


__all__ = [
    "DEFAULT_WIKI_DIR",
    "WikiService",
    "list_default_targets",
]
