"""ExtractorService オーケストレーション (T09 Phase 3)。

``ExtractorService.run_once`` で 1 回分の機能抽出 + 分類を実行する:

1. ``files`` テーブルから ``conversion_status='success'`` かつ
   ``body IS NULL`` の active ファイルを取得。
2. 各ファイルについて:
   a. ``converted_path`` の Markdown を読み込む。
   b. ``RuleBasedClassifier`` で 5 カテゴリ判定。
   c. ``files.body`` + ``classifier_category`` を bulk 更新 (raw_fts トリガで同期)。
   d. ``KeywordFeatureExtractor`` で機能名候補を抽出。
   e. ``features`` / ``feature_aliases`` / ``feature_mentions`` を UPSERT。
3. NFR-R-01: 1 ファイル失敗で全体停止しない。

import-linter 整合:
    本ファイルは ``feature_locator.application`` 配下のため、``db.raw`` を
    直接 import せず ``feature_locator.extraction.db_gateways`` 経由で
    間接利用する (auth / acl と同型)。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from sqlalchemy.engine import Engine

from feature_locator.config import Config, load_config
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.feature import ClassificationResult, ExtractedFeature
from feature_locator.domain.ports.feature_extractor import FeatureExtractor
from feature_locator.domain.ports.file_classifier import FileClassifier

logger = logging.getLogger(__name__)

#: 既定の汎用辞書パス (config.dict_path で上書き可)。
DEFAULT_DICT_PATH: Final[str] = "config/dict/general.yaml"

#: ``files.body`` に転送する Markdown の最大バイト数 (FTS5 安全マージン)。
MAX_BODY_BYTES: Final[int] = 5 * 1024 * 1024  # 5 MB


@dataclass
class ExtractionReport:
    """1 回の抽出 run の集計レポート。"""

    run_id: str
    files_processed: int = 0
    features_added: int = 0
    mentions_added: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        """人間向けサマリ文字列。"""
        return (
            f"ExtractionReport(run_id={self.run_id} "
            f"files={self.files_processed} features+={self.features_added} "
            f"mentions+={self.mentions_added} errors={len(self.errors)})"
        )


def _make_run_id() -> str:
    """run_id を生成する。"""
    return f"extract-{uuid.uuid4().hex[:12]}"


def _build_default_extractor(dict_path: Path) -> FeatureExtractor:
    """既定の ``KeywordFeatureExtractor`` を組み立てる (遅延 import)。"""
    from feature_locator.infrastructure.extraction.keyword_extractor import (
        KeywordFeatureExtractor,
    )

    return KeywordFeatureExtractor.from_dict_path(dict_path)


def _build_default_classifier(dict_path: Path) -> FileClassifier:
    """既定の ``RuleBasedClassifier`` を組み立てる (遅延 import)。"""
    from feature_locator.infrastructure.extraction.rule_classifier import (
        RuleBasedClassifier,
    )

    return RuleBasedClassifier.from_dict_path(dict_path)


def _read_body(converted_path: str | None) -> str | None:
    """``converted_path`` の Markdown を読み込む (失敗時 None)。

    巨大ファイルは ``MAX_BODY_BYTES`` で切り詰める (FTS5 安定性のため)。
    """
    if not converted_path:
        return None
    p = Path(converted_path)
    if not p.is_file():
        return None
    try:
        size = p.stat().st_size
        # UTF-8 想定。大きすぎる場合は先頭バイトだけ読む。
        with p.open("r", encoding="utf-8", errors="replace") as fp:
            if size <= MAX_BODY_BYTES:
                return fp.read()
            return fp.read(MAX_BODY_BYTES)
    except OSError:
        return None


class ExtractorService:
    """1 回分の機能抽出 + 分類を実行するユースケース調整役。"""

    def __init__(
        self,
        config: Config,
        *,
        db_path: str | None = None,
        extractor: FeatureExtractor | None = None,
        classifier: FileClassifier | None = None,
        dict_path: Path | None = None,
        engine: Engine | None = None,
    ) -> None:
        """初期化。

        Args:
            config: ロード済 ``Config``。
            db_path: 上書き DB パス。``None`` なら環境変数 / 既定。
            extractor: 注入する ``FeatureExtractor``。``None`` なら既定。
            classifier: 注入する ``FileClassifier``。``None`` なら既定。
            dict_path: 辞書 YAML 上書き。``None`` なら DEFAULT_DICT_PATH。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` の場合は
                各メソッド内で ``create_app_engine`` を呼ぶ従来動作。
        """
        self._config = config
        self._db_path = db_path or get_default_db_path()
        self._dict_path = Path(dict_path) if dict_path else Path(DEFAULT_DICT_PATH)
        self._extractor = (
            extractor if extractor is not None
            else _build_default_extractor(self._dict_path)
        )
        self._classifier = (
            classifier if classifier is not None
            else _build_default_classifier(self._dict_path)
        )
        self._engine = engine

    @classmethod
    def from_config_path(
        cls, config_path: Path, *, db_path: str | None = None
    ) -> ExtractorService:
        """YAML パスから ``ExtractorService`` を生成する。"""
        cfg = load_config(Path(config_path))
        return cls(cfg, db_path=db_path)

    @classmethod
    def from_engine(
        cls,
        config: Config,
        engine: Engine,
        *,
        db_path: str | None = None,
        extractor: FeatureExtractor | None = None,
        classifier: FileClassifier | None = None,
        dict_path: Path | None = None,
    ) -> ExtractorService:
        """共有 ``Engine`` から ``ExtractorService`` を生成する (T24-M)。"""
        return cls(
            config,
            db_path=db_path,
            extractor=extractor,
            classifier=classifier,
            dict_path=dict_path,
            engine=engine,
        )

    def run_once(self) -> ExtractionReport:
        """1 回分の抽出を同期実行する。

        Returns:
            ``ExtractionReport``。
        """
        run_id = _make_run_id()
        report = ExtractionReport(run_id=run_id)

        # T24-M: 共有 engine 優先 (AppContainer / orchestrator が供給)
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)

        # 遅延 import: application → db.raw 直接禁止 (import-linter)
        from feature_locator.extraction.db_gateways import (
            AliasInsert,
            MentionInsert,
            SqlAlchemyExtractionGateway,
        )
        from feature_locator.scanner import db_writer

        gw = SqlAlchemyExtractionGateway(engine)
        pending = gw.fetch_pending_extraction()
        logger.info(
            "extract: pending",
            extra={"run_id": run_id, "count": len(pending)},
        )
        if not pending:
            return report

        # Phase 1: body 反映 + 分類 (per-file)
        body_updates = []
        per_file_features: dict[int, list[ExtractedFeature]] = {}
        per_file_meta: dict[int, tuple[str, ClassificationResult]] = {}

        for rec in pending:
            try:
                body = _read_body(rec.converted_path)
                if body is None or not body.strip():
                    logger.info(
                        "extract: empty body skip",
                        extra={"run_id": run_id, "file_id": rec.file_id},
                    )
                    continue

                file_path = Path(rec.source_path)
                classification = self._classifier.classify(file_path, body[:1000])
                folder_path = gw.get_folder_path(rec.file_id) or ""

                body_updates.append(
                    db_writer.make_body_update(
                        rec.file_id,
                        body=body,
                        classifier_category=classification.category.value,
                        classifier_version=classification.classifier_version,
                    )
                )
                per_file_meta[rec.file_id] = (folder_path, classification)

                # 機能抽出
                features = list(
                    self._extractor.extract(body, file_path=file_path)
                )
                per_file_features[rec.file_id] = features

                report.files_processed += 1
            except Exception as exc:  # NFR-R-01 1 ファイル失敗で停止しない
                logger.exception(
                    "extract: per-file failure",
                    extra={
                        "run_id": run_id,
                        "file_id": rec.file_id,
                        "error": type(exc).__name__,
                    },
                )
                report.errors.append(
                    {
                        "file_id": str(rec.file_id),
                        "error_kind": f"per_file:{type(exc).__name__}",
                    }
                )
                continue

        # Phase 2: bulk DB 反映
        if body_updates:
            gw.bulk_update_file_body(body_updates)

        # 2a. canonical_name を集めて bulk UPSERT
        all_names: list[str] = []
        for feats in per_file_features.values():
            all_names.extend(f.canonical_name for f in feats)
        feature_id_map = gw.bulk_upsert_features(all_names)
        report.features_added = len(feature_id_map)

        # 2b. alias の bulk UPSERT (canonical 自身も alias として登録)
        alias_inserts: list = []
        seen_aliases: set[tuple[int, str]] = set()
        for feats in per_file_features.values():
            for f in feats:
                fid = feature_id_map.get(f.canonical_name)
                if fid is None:
                    continue
                for alias in {f.canonical_name, f.alias}:
                    key = (fid, alias)
                    if key in seen_aliases or not alias:
                        continue
                    seen_aliases.add(key)
                    alias_inserts.append(
                        AliasInsert(
                            feature_id=fid,
                            alias=alias,
                            confidence=1.0 if f.source == "rule" else 0.5,
                            source=f.source,
                        )
                    )
        if alias_inserts:
            gw.bulk_upsert_aliases(alias_inserts)

        # 2c. mention bulk insert
        mention_inserts: list = []
        for file_id, feats in per_file_features.items():
            folder_path, classification = per_file_meta[file_id]
            for f in feats:
                fid = feature_id_map.get(f.canonical_name)
                mention_inserts.append(
                    MentionInsert(
                        feature_id=fid,
                        alias=f.alias,
                        file_id=file_id,
                        folder_path=folder_path,
                        hit_count=1,
                        confidence=1.0 if f.source == "rule" else 0.5,
                        snippet=f.snippet,
                        classifier_category=classification.category.value,
                        classifier_version=classification.classifier_version,
                        detected_by="keyword",
                    )
                )
        if mention_inserts:
            gw.bulk_insert_mentions(mention_inserts)
            report.mentions_added = len(mention_inserts)

        # BLK-1 / FR-17: feature_acls 一次テーブルを派生 populate する。
        # file_acls と feature_mentions が揃ったタイミングで idempotent に実行。
        try:
            from feature_locator.acl.db_gateways import SqlAlchemyAclGateway

            acl_gw = SqlAlchemyAclGateway(engine)
            populated = acl_gw.populate_feature_acls_from_intersection()
            logger.info(
                "extract: feature_acls populated",
                extra={"run_id": run_id, "feature_acls_added": populated},
            )
        except Exception as exc:  # NFR-R-01 抽出本体は成功させる
            logger.warning(
                "feature_acls populate failed (non-fatal)",
                extra={"run_id": run_id, "error": str(exc)[:120]},
            )

        logger.info(
            "extract: done",
            extra={"run_id": run_id, "report": report.summary()},
        )
        return report

    def verify_fts_consistency(self) -> dict[str, int]:
        """``raw_fts`` と ``files.body`` の行数を比較する (T09 index コマンド用)。

        Returns:
            ``{"files_with_body": n, "raw_fts_rows": m, "delta": n-m}``。
        """
        # T24-M: 共有 engine 優先
        engine = self._engine if self._engine is not None else create_app_engine(self._db_path)
        from feature_locator.extraction.db_gateways import (
            SqlAlchemyExtractionGateway,
        )

        gw = SqlAlchemyExtractionGateway(engine)
        n = gw.count_active_files_with_body()
        m = gw.count_raw_fts_rows()
        return {"files_with_body": n, "raw_fts_rows": m, "delta": n - m}


def collect_canonical_names(features: Iterable[ExtractedFeature]) -> list[str]:
    """テスト用: ExtractedFeature 列から canonical_name のみ抜く。"""
    return [f.canonical_name for f in features]
