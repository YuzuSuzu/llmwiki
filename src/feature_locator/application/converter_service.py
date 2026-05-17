"""Converter オーケストレーション (T08 Phase 2)。

``ConverterService.run_once`` で 1 回分の Markdown 変換を実行する:

1. ``files`` テーブルから ``conversion_status IN ('pending','failed_retryable')``
   の active ファイルを取得。
2. 各ファイルを:
   a. ``conversion.max_file_mb`` 超過なら ``too_large`` でスキップ。
   b. Office 系なら ``StagingArea.copy_to_staging()`` (ADR-016)。
   c. ``CompositeConverter.convert()`` で Markdown 化。
   d. 成功時 ``converted_path = <output>`` / ``conversion_status='success'``。
   e. 失敗時 ``conversion_status='failed'`` / ``conversion_error=<kind>``。
3. ``manifest.jsonl`` を変換 root に追記。

NFR-R-01: 1 ファイル失敗で全体停止しない (例外境界は各エントリ単位)。

import-linter 整合:
    本ファイルは ``feature_locator.application`` 配下のため、``db.raw`` を
    直接 import せず ``feature_locator.scanner.db_writer`` 経由で間接利用する。
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict

from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from feature_locator.config import Config, load_config
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.ports.converter import (
    ConversionErrorKind,
    ConversionResult,
    Converter,
)
from feature_locator.scanner.path_sanitizer import compute_output_path
from feature_locator.scanner.staging import StagingArea, make_default_staging, needs_staging

logger = logging.getLogger(__name__)

#: バイト → MB 換算定数 (max_file_mb 比較用)。
BYTES_PER_MB: int = 1024 * 1024

#: 変換 manifest のファイル名 (raw_root 直下に追記)。
MANIFEST_FILENAME: str = "manifest.jsonl"


class ConverterErrorEntry(TypedDict):
    """``ConverterReport.errors`` の 1 要素の型 (Minor-5 対応)。"""

    file_id: str
    error_kind: str


@dataclass
class ConverterReport:
    """1 回の変換 run の集計レポート。"""

    run_id: str
    converted: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[ConverterErrorEntry] = field(default_factory=list)
    output_dir: str = ""

    def summary(self) -> str:
        """人間向けサマリ文字列。"""
        return (
            f"ConverterReport(run_id={self.run_id} "
            f"converted={self.converted} skipped={self.skipped} "
            f"failed={self.failed} output_dir={self.output_dir})"
        )


def _make_run_id() -> str:
    """run_id を生成する。"""
    return f"conv-{uuid.uuid4().hex[:12]}"


def _build_default_converter() -> Converter:
    """既定の ``CompositeConverter`` を組み立てる。"""
    # 遅延 import: 必要時のみ infrastructure を引き込む (テストの差し替え容易化)
    from feature_locator.infrastructure.conversion.composite_converter import (
        CompositeConverter,
    )
    from feature_locator.infrastructure.conversion.markitdown_converter import (
        MarkitdownConverter,
    )
    from feature_locator.infrastructure.conversion.text_converter import (
        TextConverter,
    )

    composite = CompositeConverter()
    # テキスト系を先に判定 (markitdown が .txt も拾いに行くと意図がブレるため)
    composite.register(TextConverter())
    composite.register(MarkitdownConverter())
    return composite


def _result_to_status(result: ConversionResult) -> tuple[str, str | None]:
    """``ConversionResult`` を ``files.conversion_status`` 用に変換する。

    Returns:
        ``(conversion_status, conversion_error)``。
    """
    if result.success:
        return "success", None
    kind = result.error_kind
    if kind is ConversionErrorKind.TOO_LARGE:
        return "too_large", str(kind.value)
    if kind is ConversionErrorKind.UNSUPPORTED:
        return "unsupported", str(kind.value)
    return "failed", str(kind.value) if kind else "unknown"


class ConverterService:
    """1 回分の Markdown 変換を実行するユースケース調整役。"""

    def __init__(
        self,
        config: Config,
        *,
        db_path: str | None = None,
        converter: Converter | None = None,
        staging: StagingArea | None = None,
        output_root: Path | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            config: ロード済 ``Config``。``conversion`` セクション必須。
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定。
            converter: 注入する ``Converter``。``None`` なら既定組合せ。
            staging: 共有 staging。``None`` なら ``state/staging`` を使う。
            output_root: 出力ルート。``None`` なら ``config.conversion.output_root``。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` の場合は
                ``run_once`` 内で ``create_app_engine(self._db_path)`` を呼ぶ
                従来動作 (後方互換)。
        """
        self._config = config
        self._db_path = db_path or get_default_db_path()
        self._converter = converter if converter is not None else _build_default_converter()
        self._staging = staging
        self._own_staging = staging is None
        self._output_root = (
            Path(output_root)
            if output_root is not None
            else Path(config.conversion.output_root)
        )
        self._engine = engine

    @classmethod
    def from_config_path(
        cls, config_path: Path, *, db_path: str | None = None
    ) -> ConverterService:
        """YAML パスから ``ConverterService`` を生成する。"""
        cfg = load_config(Path(config_path))
        return cls(cfg, db_path=db_path)

    @classmethod
    def from_engine(
        cls,
        config: Config,
        engine: Engine,
        *,
        db_path: str | None = None,
        converter: Converter | None = None,
        staging: StagingArea | None = None,
        output_root: Path | None = None,
    ) -> ConverterService:
        """共有 ``Engine`` から ``ConverterService`` を生成する (T24-M)。"""
        return cls(
            config,
            db_path=db_path,
            converter=converter,
            staging=staging,
            output_root=output_root,
            engine=engine,
        )

    def run_once(self) -> ConverterReport:
        """1 回分の変換を同期実行する。

        Returns:
            ``ConverterReport`` (converted / skipped / failed / errors)。
        """
        run_id = _make_run_id()
        report = ConverterReport(run_id=run_id, output_dir=str(self._output_root))

        # 1. DB エンジン + pending 一覧 (T24-M: 共有 engine 優先)
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)

        # 遅延 import: import-linter 上 application → db.raw 直接禁止を回避
        from feature_locator.scanner import db_writer

        pending = db_writer.fetch_pending_conversion(engine)
        logger.info(
            "convert: pending",
            extra={"run_id": run_id, "count": len(pending)},
        )

        if not pending:
            return report

        # 2. 出力ディレクトリ + manifest
        self._output_root.mkdir(parents=True, exist_ok=True)
        manifest_path = self._output_root / MANIFEST_FILENAME

        # 3. staging (Office 用)
        staging = self._staging or make_default_staging(run_id=run_id)

        try:
            with manifest_path.open("a", encoding="utf-8", newline="\n") as mf:
                for rec in pending:
                    self._process_one(
                        rec, engine, staging, mf, run_id, report, db_writer
                    )
        finally:
            if self._own_staging:
                staging.cleanup_all()

        logger.info(
            "convert: done",
            extra={"run_id": run_id, "report": report.summary()},
        )
        return report

    def _process_one(
        self,
        rec: object,
        engine: object,
        staging: StagingArea,
        manifest_fp: object,
        run_id: str,
        report: ConverterReport,
        db_writer: object,
    ) -> None:
        """1 ファイルの変換 + DB 反映 + manifest 追記。

        例外は本メソッド内で全部閉じ込め、呼出元には伝搬しない (NFR-R-01)。
        """
        # 型: rec は files_repo.FileRecord、engine は SQLAlchemy Engine。
        # application 層から型注釈で db.raw を引き込まないよう object で受ける。
        source_path: str = getattr(rec, "source_path", "")
        file_id: int = int(getattr(rec, "file_id", 0))
        size_bytes: int | None = getattr(rec, "size_bytes", None)

        try:
            staged_path, used_staging = self._stage_if_needed(source_path, staging)

            # too_large 判定 (max_file_mb)
            limit_bytes = self._config.conversion.max_file_mb * BYTES_PER_MB
            actual_size = self._safe_size(staged_path, size_bytes)
            if actual_size is not None and actual_size > limit_bytes:
                logger.info(
                    "convert: too_large skip",
                    extra={"run_id": run_id, "file_id": file_id, "size": actual_size},
                )
                self._persist_result(
                    db_writer,
                    engine,
                    file_id,
                    converted_path=None,
                    status="too_large",
                    error=ConversionErrorKind.TOO_LARGE.value,
                )
                self._write_manifest(
                    manifest_fp,
                    run_id=run_id,
                    file_id=file_id,
                    source_path=source_path,
                    output_path=None,
                    status="too_large",
                    error=ConversionErrorKind.TOO_LARGE.value,
                )
                report.skipped += 1
                if used_staging:
                    staging.cleanup(staged_path)
                return

            output_path = compute_output_path(source_path, self._output_root)
            result = self._converter.convert(Path(staged_path), output_path=output_path)
            if used_staging:
                staging.cleanup(staged_path)

            status, err = _result_to_status(result)
            self._persist_result(
                db_writer,
                engine,
                file_id,
                converted_path=str(output_path) if result.success else None,
                status=status,
                error=err,
            )
            self._write_manifest(
                manifest_fp,
                run_id=run_id,
                file_id=file_id,
                source_path=source_path,
                output_path=str(output_path) if result.success else None,
                status=status,
                error=err,
            )

            if result.success:
                report.converted += 1
            elif status in ("too_large", "unsupported"):
                report.skipped += 1
            else:
                report.failed += 1
                report.errors.append(
                    {
                        "file_id": str(file_id),
                        "error_kind": err or "unknown",
                    }
                )
        # NFR-R-01: 想定外例外でも 1 ファイルだけ失敗扱いにして処理継続する。
        except Exception as exc:
            logger.exception(
                "convert: unexpected failure",
                extra={"run_id": run_id, "file_id": file_id, "error": type(exc).__name__},
            )
            try:
                self._persist_result(
                    db_writer,
                    engine,
                    file_id,
                    converted_path=None,
                    status="failed",
                    error=f"unexpected:{type(exc).__name__}",
                )
                self._write_manifest(
                    manifest_fp,
                    run_id=run_id,
                    file_id=file_id,
                    source_path=source_path,
                    output_path=None,
                    status="failed",
                    error=f"unexpected:{type(exc).__name__}",
                )
            # Major-2: ``_persist_result`` 内部は SQLAlchemy 経由のため
            # ``SQLAlchemyError`` を捕捉対象に含めないと run_once 全体が
            # 落ちる (NFR-R-01 違反)。manifest 書き込み失敗の ``OSError`` も同様。
            except (OSError, SQLAlchemyError) as persist_exc:
                logger.warning(
                    "convert: persist failure also failed",
                    extra={"file_id": file_id, "error": type(persist_exc).__name__},
                )
            report.failed += 1
            report.errors.append(
                {
                    "file_id": str(file_id),
                    "error_kind": f"unexpected:{type(exc).__name__}",
                }
            )

    @staticmethod
    def _stage_if_needed(source_path: str, staging: StagingArea) -> tuple[str, bool]:
        """Office 系なら staging にコピーし、(パス, used) を返す。

        失敗時は staging を使わず原本パスを返す (text 系経路 / 後段失敗扱い)。
        """
        if not source_path:
            return source_path, False
        if not needs_staging(source_path):
            return source_path, False
        try:
            staged = staging.copy_to_staging(source_path)
            return str(staged), True
        except (FileNotFoundError, OSError) as exc:
            logger.warning(
                "convert: staging copy failed",
                extra={"error": type(exc).__name__},
            )
            return source_path, False

    @staticmethod
    def _safe_size(path: str, fallback: int | None) -> int | None:
        """``path`` のサイズを取得、失敗時 ``fallback`` を返す。"""
        try:
            return Path(path).stat().st_size
        except OSError:
            return fallback

    @staticmethod
    def _persist_result(
        db_writer: object,
        engine: object,
        file_id: int,
        *,
        converted_path: str | None,
        status: str,
        error: str | None,
    ) -> None:
        """``files`` テーブルへ 1 件分の結果を反映する。"""
        # mypy 上は object だが、呼出元で `scanner.db_writer` モジュールを渡す。
        update = db_writer.make_conversion_update(  # type: ignore[attr-defined]
            file_id,
            converted_path=converted_path,
            conversion_status=status,
            conversion_error=error,
        )
        db_writer.persist_conversion_results(engine, [update])  # type: ignore[attr-defined]

    @staticmethod
    def _write_manifest(
        manifest_fp: object,
        *,
        run_id: str,
        file_id: int,
        source_path: str,
        output_path: str | None,
        status: str,
        error: str | None,
    ) -> None:
        """``manifest.jsonl`` に 1 行追記する。

        ``source_path`` / ``output_path`` は機微情報を含む可能性があるが、
        manifest は state/ 配下のローカル成果物であり API 経由では公開されない。
        ログ出力には ``extra={"path": ...}`` 経由のみ使う (NFR-S-14)。
        """
        line = json.dumps(
            {
                "run_id": run_id,
                "file_id": file_id,
                "source_path": source_path,
                "output_path": output_path,
                "status": status,
                "error": error,
            },
            ensure_ascii=False,
        )
        manifest_fp.write(line + "\n")  # type: ignore[attr-defined]
