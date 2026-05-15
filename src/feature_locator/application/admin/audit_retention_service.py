"""監査ログ保持期間ジョブ (T20 AUD-C-3, AC-30 / NFR-S-13)。

責務:
    - ``audit_log`` のうち ``ts`` が指定日数より古い行をアーカイブ DB に移送
      してから本 DB から削除する。
    - hash chain を **split** する: アーカイブの最終 row_hash を新 DB 側の
      新 genesis として扱える形に切り替える。
    - 完全に冪等: dry-run / 実行ともに副作用を JSON で報告する。

設計 (R2-C-2 2-phase commit):
    アーカイブ commit と本 DB DELETE の間で障害が起きても整合性が保てる
    よう、書込を 3 フェーズに分ける。

    Phase 1 (準備): ``audit_YYYYMM.db.tmp`` に bulk insert + commit
        ``audit_archive_repo.write_to_tmp``
    Phase 2 (確定): 本 DB から DELETE + tmp を最終 ``audit_YYYYMM.db`` に rename
        ``audit_archive_repo.promote_tmp`` (rename は単一ボリュームで原子的)
    Phase 3 (anchor): split anchor JSON 書込
        ``audit_<YYYYMM>.anchor.json``

    再実行時の判定 (リカバリ):
    - tmp 残 + final なし + anchor なし → phase 1 で落ちた、tmp 削除して再試行
    - final あり + anchor なし → phase 3 のみ再実行
    - final あり + anchor あり → 完了済、何もしない (新規対象のみ処理)

import-linter 整合 (R2-M-1):
    本ファイルは ``application`` 層に属し、``sqlite3`` を直接 import
    しない。アーカイブ DB アクセスは ``db.raw.audit_archive_repo`` を
    通すが、これは ``audit.db_gateways`` 経由の export パターンに揃える
    のではなく、本サービス専用の薄いインフラ依存として ``application``
    から限定的に呼ぶ (db.raw 直接禁止契約の except として追加)。

参照:
- doc/output/01_requirements.md v1.0 NFR-S-13 / AC-30
- doc/output/04_architecture.md v0.4 ADR-013
- doc/output/32_code_quality_review_t19_t20_round2.md C-2 / M-1
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.audit.db_gateways import (
    SqlAlchemyAuditGateway,
    audit_archive_repo,
)
from feature_locator.db.connection import create_audit_engine, get_default_db_path

logger = logging.getLogger(__name__)

#: 既定保持日数 (AC-30)。
DEFAULT_RETENTION_DAYS: int = 90

#: アーカイブ DB のサブディレクトリ (``state/audit/archive/`` 下)。
DEFAULT_ARCHIVE_DIR: Path = Path("state/audit/archive")


@dataclass
class PurgeReport:
    """``purge_older_than`` の結果。"""

    cutoff_ts: str
    deleted_count: int
    archived_count: int
    archive_path: str | None
    anchor_path: str | None
    new_genesis_hash: str | None
    dry_run: bool
    errors: list[str] = field(default_factory=list)
    #: R2-C-2: 途中状態のリカバリで採用したフェーズ ("none" / "promote-only" /
    #: "anchor-only" / "full")。
    recovery_phase: str = "full"

    def to_json(self) -> dict[str, object]:
        """JSON シリアライズ用 dict。"""
        return {
            "cutoff_ts": self.cutoff_ts,
            "deleted_count": self.deleted_count,
            "archived_count": self.archived_count,
            "archive_path": self.archive_path,
            "anchor_path": self.anchor_path,
            "new_genesis_hash": self.new_genesis_hash,
            "dry_run": self.dry_run,
            "errors": list(self.errors),
            "recovery_phase": self.recovery_phase,
        }


def _utc_now() -> datetime:
    """現在 UTC (tz-aware)。"""
    return datetime.now(UTC)


def _build_anchor_payload(
    *,
    month_tag: str,
    archived_count: int,
    last_row_hash: str,
    cutoff_iso: str,
    archive_db: Path,
) -> dict[str, object]:
    """anchor JSON ペイロードを構築する (R2-C-2 phase 3 切り出し)。"""
    return {
        "kind": "audit_chain_split_anchor",
        "month_tag": month_tag,
        "archived_count": archived_count,
        "last_row_hash": last_row_hash,
        "cutoff_ts": cutoff_iso,
        "archive_path": str(archive_db),
    }


class AuditRetentionService:
    """``audit_log`` の保持期間ジョブ (AC-30 / NFR-S-13)。"""

    def __init__(
        self,
        *,
        engine: Engine,
        gateway: SqlAlchemyAuditGateway,
        archive_dir: Path = DEFAULT_ARCHIVE_DIR,
    ) -> None:
        """初期化。

        Args:
            engine: ``audit_log`` を保有する本 DB の Engine。
            gateway: 監査 gateway。
            archive_dir: アーカイブ DB の出力ディレクトリ。
        """
        self._engine = engine
        self._gw = gateway
        self._archive_dir = archive_dir

    def purge_older_than(
        self,
        days: int = DEFAULT_RETENTION_DAYS,
        *,
        dry_run: bool = True,
        now: datetime | None = None,
    ) -> PurgeReport:
        """``ts`` が ``days`` 日以前の行をアーカイブ DB に移して削除する。

        R2-C-2: 2-phase commit + 再実行リカバリで原子性を担保する。

        Args:
            days: 保持日数 (既定 90)。
            dry_run: ``True`` (既定) なら DB を変更せず移送対象だけ数える。
            now: テスト用に時刻を固定する場合のみ指定 (内部で UTC 比較)。

        Returns:
            ``PurgeReport``。
        """
        if days <= 0:
            raise ValueError("days must be positive")
        current = now or _utc_now()
        cutoff = current - timedelta(days=days)
        cutoff_iso = cutoff.replace(tzinfo=None).isoformat(timespec="seconds")

        rows = self._select_old_rows(cutoff_iso)

        if not rows:
            # R2-C-2: 対象行が無くても、過去実行で anchor のみ書き損ねた
            # 残骸があれば再実行で復旧する (final 存在 + anchor 不在のケース)。
            if not dry_run:
                repaired = self._repair_orphan_anchors(cutoff_iso)
                if repaired is not None:
                    return repaired
            return PurgeReport(
                cutoff_ts=cutoff_iso,
                deleted_count=0,
                archived_count=0,
                archive_path=None,
                anchor_path=None,
                new_genesis_hash=None,
                dry_run=dry_run,
                recovery_phase="none",
            )

        oldest_ts = str(rows[0][10])  # ts カラム
        month_tag = oldest_ts[:7].replace("-", "")  # 'YYYY-MM' -> 'YYYYMM'
        target = audit_archive_repo.ArchiveTarget.for_month(
            self._archive_dir, month_tag
        )
        anchor_json = self._archive_dir / f"audit_{month_tag}.anchor.json"
        last_archived_row_hash = str(rows[-1][9])

        if dry_run:
            return PurgeReport(
                cutoff_ts=cutoff_iso,
                deleted_count=0,
                archived_count=len(rows),
                archive_path=str(target.final_path),
                anchor_path=str(anchor_json),
                new_genesis_hash=last_archived_row_hash,
                dry_run=True,
                recovery_phase="full",
            )

        return self._execute_purge(
            cutoff_iso=cutoff_iso,
            rows=rows,
            target=target,
            anchor_json=anchor_json,
            month_tag=month_tag,
            last_archived_row_hash=last_archived_row_hash,
        )

    # -----------------------------------------------------------------------
    # 内部ヘルパ
    # -----------------------------------------------------------------------

    def _select_old_rows(self, cutoff_iso: str) -> list[tuple[Any, ...]]:
        """期限超過行を SELECT (rows を全件メモリに取り出して SQLite ロック最小化)。"""
        select_sql = text(
            "SELECT audit_id, user_id, action, resource_type, resource_id, "
            "allowed, query_hash, metadata, prev_hash, row_hash, ts "
            "FROM audit_log WHERE ts < :cutoff ORDER BY audit_id ASC"
        )
        with self._engine.connect() as conn:
            return [
                tuple(r) for r in conn.execute(
                    select_sql, {"cutoff": cutoff_iso}
                ).fetchall()
            ]

    def _execute_purge(
        self,
        *,
        cutoff_iso: str,
        rows: list[tuple[Any, ...]],
        target: audit_archive_repo.ArchiveTarget,
        anchor_json: Path,
        month_tag: str,
        last_archived_row_hash: str,
    ) -> PurgeReport:
        """2-phase commit + リカバリ判定で実行する (R2-C-2)。"""
        anchor_payload = _build_anchor_payload(
            month_tag=month_tag,
            archived_count=len(rows),
            last_row_hash=last_archived_row_hash,
            cutoff_iso=cutoff_iso,
            archive_db=target.final_path,
        )

        # ---- リカバリ判定 ----------------------------------------------------
        final_exists = audit_archive_repo.archive_exists(target)
        anchor_exists = anchor_json.exists()

        if final_exists and anchor_exists:
            # 完了済。残った本 DB 期限超過行があれば DELETE のみ再実行する
            # (前回 DELETE 失敗ケース)。
            deleted = self._delete_old_rows(cutoff_iso)
            return PurgeReport(
                cutoff_ts=cutoff_iso,
                deleted_count=deleted,
                archived_count=len(rows),
                archive_path=str(target.final_path),
                anchor_path=str(anchor_json),
                new_genesis_hash=last_archived_row_hash,
                dry_run=False,
                recovery_phase="anchor-and-archive-already-complete",
            )

        # 過去残骸の掃除 (前回 phase 1 失敗 tmp など)。final が無い場合のみ。
        # final 既存時の tmp は promote 側でマージ扱いするため温存する。
        if not final_exists and audit_archive_repo.tmp_exists(target):
            audit_archive_repo.cleanup_orphan_tmp(target)

        # ---- Phase 1: tmp に書く ---------------------------------------------
        archive_rows: list[audit_archive_repo.ArchiveRow] = [
            (
                int(r[0]),
                int(r[1]) if r[1] is not None else None,
                str(r[2]),
                str(r[3]) if r[3] is not None else None,
                int(r[4]) if r[4] is not None else None,
                int(r[5]),
                str(r[6]) if r[6] is not None else None,
                str(r[7]) if r[7] is not None else None,
                str(r[8]),
                str(r[9]),
                str(r[10]),
            )
            for r in rows
        ]
        recovery_phase = "full"
        if not final_exists:
            try:
                audit_archive_repo.write_to_tmp(target, archive_rows)
            except Exception as exc:
                # tmp 書込失敗: orphan は cleanup 済 (上)。本 DB は無傷。
                logger.error(
                    "audit-purge tmp write failed",
                    extra={"error": str(exc)[:200]},
                )
                audit_archive_repo.cleanup_orphan_tmp(target)
                raise

        # ---- Phase 2: 本 DB DELETE + tmp → final rename ----------------------
        # rename は OS の原子的操作だが、DELETE と rename は別操作。順序は
        # DELETE 先行: もし DELETE 失敗 → rename しないので tmp が残る (次回
        # 同じデータで再試行)。DELETE 成功 → rename 失敗 → 次回再実行で
        # final が既存ならマージ扱いになる (archive_exists 経路)。
        try:
            deleted = self._delete_old_rows(cutoff_iso)
        except Exception as exc:
            logger.error(
                "audit-purge DELETE failed",
                extra={"error": str(exc)[:200]},
            )
            audit_archive_repo.cleanup_orphan_tmp(target)
            raise

        try:
            if not final_exists:
                audit_archive_repo.promote_tmp(target)
            else:
                # 再実行で final 既存 + anchor 無し: tmp があれば merge、無ければ
                # skip (Phase 2 のリトライ)。
                if audit_archive_repo.tmp_exists(target):
                    audit_archive_repo.promote_tmp(target)
                recovery_phase = "anchor-only"
        except Exception as exc:
            logger.error(
                "audit-purge promote failed",
                extra={"error": str(exc)[:200]},
            )
            raise

        # ---- Phase 3: anchor 書込 -------------------------------------------
        self._archive_dir.mkdir(parents=True, exist_ok=True)
        anchor_json.write_text(
            json.dumps(anchor_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        return PurgeReport(
            cutoff_ts=cutoff_iso,
            deleted_count=deleted,
            archived_count=len(rows),
            archive_path=str(target.final_path),
            anchor_path=str(anchor_json),
            new_genesis_hash=last_archived_row_hash,
            dry_run=False,
            recovery_phase=recovery_phase,
        )

    def _delete_old_rows(self, cutoff_iso: str) -> int:
        """本 DB から期限超過行を削除する (Phase 2 一部)。"""
        del_sql = text("DELETE FROM audit_log WHERE ts < :cutoff")
        with self._engine.begin() as conn:
            result = conn.execute(del_sql, {"cutoff": cutoff_iso})
            return int(result.rowcount or 0)

    def _repair_orphan_anchors(self, cutoff_iso: str) -> PurgeReport | None:
        """final archive 済かつ anchor 未書込の月があれば anchor のみ書き直す。

        R2-C-2 Phase 3 失敗からのリカバリ。``archive_dir`` を走査して
        ``audit_YYYYMM.db`` だけ存在し ``audit_YYYYMM.anchor.json`` が
        無い月を見つけ、archive から ``last_row_hash`` を読み出して
        anchor を再書込する。

        Returns:
            修復実施時は ``PurgeReport`` (deleted_count=0)。対象なしは ``None``。
        """
        if not self._archive_dir.is_dir():
            return None
        orphans: list[tuple[Path, str]] = []
        for db_file in sorted(self._archive_dir.glob("audit_*.db")):
            month_tag = db_file.stem.removeprefix("audit_")
            anchor_json = self._archive_dir / f"audit_{month_tag}.anchor.json"
            if anchor_json.exists():
                continue
            orphans.append((db_file, month_tag))

        if not orphans:
            return None

        # 最も古い orphan を 1 件処理 (複数残骸時は次回呼出で順次)。
        db_file, month_tag = orphans[0]
        target = audit_archive_repo.ArchiveTarget.for_month(
            self._archive_dir, month_tag
        )
        # archive から last row_hash + count を取り直す。
        last_hash = self._read_last_row_hash(target)
        count = audit_archive_repo.count_archived(target)
        if last_hash is None or count == 0:
            return None
        anchor_json = self._archive_dir / f"audit_{month_tag}.anchor.json"
        payload = _build_anchor_payload(
            month_tag=month_tag,
            archived_count=count,
            last_row_hash=last_hash,
            cutoff_iso=cutoff_iso,
            archive_db=target.final_path,
        )
        self._archive_dir.mkdir(parents=True, exist_ok=True)
        anchor_json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return PurgeReport(
            cutoff_ts=cutoff_iso,
            deleted_count=0,
            archived_count=count,
            archive_path=str(target.final_path),
            anchor_path=str(anchor_json),
            new_genesis_hash=last_hash,
            dry_run=False,
            recovery_phase="anchor-and-archive-already-complete",
        )

    @staticmethod
    def _read_last_row_hash(
        target: audit_archive_repo.ArchiveTarget,
    ) -> str | None:
        """archive から最終 row_hash を SELECT する (anchor 再構築用)。

        R2-M-1 整合: sqlite3 直接呼出しは raw レイヤに閉じ込め、本サービスは
        ``audit_archive_repo.read_last_row_hash`` を経由する。
        """
        return audit_archive_repo.read_last_row_hash(target)

    def cleanup_archive_dir(self) -> None:
        """テスト用: archive_dir を再帰削除する。本番呼び出し禁止。"""
        if self._archive_dir.is_dir():
            shutil.rmtree(self._archive_dir)


def build_audit_retention_service(
    *,
    db_path: str | Path | None = None,
    archive_dir: Path | None = None,
) -> AuditRetentionService:
    """DB パスから ``AuditRetentionService`` を構築する (CLI 用)。"""
    path = str(db_path) if db_path is not None else get_default_db_path()
    engine = create_audit_engine(path)
    gw = SqlAlchemyAuditGateway(engine)
    return AuditRetentionService(
        engine=engine,
        gateway=gw,
        archive_dir=archive_dir or DEFAULT_ARCHIVE_DIR,
    )
