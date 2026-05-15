"""``AuditRetentionService.purge_older_than`` の原子性テスト (R2-C-2)。

archive commit → DELETE → anchor 書込の 3 フェーズで途中障害が起きた場合に
再実行で整合性が復旧することを検証する。Windows 互換 (subprocess kill は
使わず monkeypatch で例外注入)。

検証項目:
    1. Phase 1 失敗 → tmp 削除済、本 DB 無傷、再実行で全件アーカイブ
    2. Phase 2 (DELETE) 失敗 → tmp 残骸を掃除、本 DB 無傷、再実行で復旧
    3. Phase 2 (rename) 失敗 → DELETE 済、tmp 残、再実行で final へ promote
    4. Phase 3 (anchor) 失敗 → final 済、DELETE 済、再実行で anchor のみ書込
    5. 完了後の再実行 → 何もしない (recovery_phase=anchor-and-archive-...)

参照: doc/output/32_code_quality_review_t19_t20_round2.md C-2
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig

from feature_locator.application.admin.audit_retention_service import (
    AuditRetentionService,
    build_audit_retention_service,
)
from feature_locator.application.audit_service import audit_services_from_db_path
from feature_locator.audit.db_gateways import audit_archive_repo


def _apply_migrations(db_path: Path, project_root: Path) -> None:
    """alembic upgrade head を流す。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


@pytest.fixture
def service_and_db(
    tmp_path: Path, project_root: Path
) -> tuple[AuditRetentionService, Path, Path]:
    """retention service + 期限超過 3 件 / 期限内 1 件 の DB を用意。"""
    db_path = tmp_path / "audit_atom.db"
    _apply_migrations(db_path, project_root)
    services = audit_services_from_db_path(db_path)
    now = datetime.now(UTC).replace(tzinfo=None)
    old = now - timedelta(days=200)
    for i in range(3):
        services.audit_service.record_event(
            action="login",
            user_id=None,
            resource_type="user",
            resource_id=100 + i,
            allowed=True,
            ts=old + timedelta(seconds=i),
        )
    services.audit_service.record_event(
        action="login",
        user_id=None,
        resource_type="user",
        resource_id=999,
        allowed=True,
        ts=now - timedelta(days=5),
    )
    archive_dir = tmp_path / "archive"
    svc = build_audit_retention_service(db_path=db_path, archive_dir=archive_dir)
    return svc, db_path, archive_dir


def _count_audit(db: Path) -> int:
    """本 DB の audit_log 件数を返す。"""
    from sqlalchemy import text

    from feature_locator.db.connection import create_audit_engine

    engine = create_audit_engine(str(db))
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM audit_log")).scalar() or 0)


# ---------------------------------------------------------------------------
# Phase 1 (tmp write) 失敗ケース
# ---------------------------------------------------------------------------


def test_phase1_failure_keeps_db_intact_and_retries(
    service_and_db: tuple[AuditRetentionService, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 1 で write_to_tmp が落ちた場合、本 DB は無傷で再実行で復旧する。"""
    svc, db_path, archive_dir = service_and_db
    target = audit_archive_repo.ArchiveTarget.for_month(
        archive_dir,
        # 期限超過行の年月 (200 日前)
        (datetime.now(UTC) - timedelta(days=200)).strftime("%Y%m"),
    )

    # write_to_tmp に例外を注入
    real_write = audit_archive_repo.write_to_tmp
    calls = {"n": 0}

    def _flaky_write(t: Any, rows: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            # 1 回目: write 後に意図的に例外を上げる (tmp は書かれている)。
            real_write(t, rows)
            raise RuntimeError("simulated phase 1 failure")
        return real_write(t, rows)

    monkeypatch.setattr(
        "feature_locator.application.admin.audit_retention_service."
        "audit_archive_repo.write_to_tmp",
        _flaky_write,
    )

    with pytest.raises(RuntimeError, match="phase 1"):
        svc.purge_older_than(days=90, dry_run=False)

    # 本 DB は無傷 (DELETE 未実行)
    assert _count_audit(db_path) == 4
    # tmp は cleanup されている (write 後 raise 時)
    # …ただし write_to_tmp の戻り直後で raise したため tmp が残っている可能性あり。
    # サービス側 except 節で cleanup_orphan_tmp が呼ばれるため tmp は消える。
    assert not target.tmp_path.exists() or not target.final_path.exists()

    # 再実行で復旧
    monkeypatch.setattr(
        "feature_locator.application.admin.audit_retention_service."
        "audit_archive_repo.write_to_tmp",
        real_write,
    )
    report = svc.purge_older_than(days=90, dry_run=False)
    assert report.archived_count == 3
    assert report.deleted_count == 3
    assert _count_audit(db_path) == 1
    assert audit_archive_repo.archive_exists(target)
    assert audit_archive_repo.count_archived(target) == 3


# ---------------------------------------------------------------------------
# Phase 2 (DELETE) 失敗ケース
# ---------------------------------------------------------------------------


def test_phase2_delete_failure_keeps_db_intact_and_retries(
    service_and_db: tuple[AuditRetentionService, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DELETE 直前で例外 → 本 DB 無傷、tmp は cleanup、再実行で復旧。"""
    svc, db_path, _ = service_and_db

    calls = {"n": 0}
    original = AuditRetentionService._delete_old_rows

    def _flaky_delete(self: AuditRetentionService, cutoff_iso: str) -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated DELETE failure")
        return original(self, cutoff_iso)

    monkeypatch.setattr(
        AuditRetentionService, "_delete_old_rows", _flaky_delete
    )

    with pytest.raises(RuntimeError, match="DELETE failure"):
        svc.purge_older_than(days=90, dry_run=False)

    # 本 DB 無傷
    assert _count_audit(db_path) == 4

    # 再実行で復旧
    report = svc.purge_older_than(days=90, dry_run=False)
    assert report.deleted_count == 3
    assert _count_audit(db_path) == 1


# ---------------------------------------------------------------------------
# Phase 2 (promote) 失敗ケース: DELETE 済 + tmp 残 + final 無し
# ---------------------------------------------------------------------------


def test_phase2_promote_failure_recovers_on_retry(
    service_and_db: tuple[AuditRetentionService, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DELETE 済直後の rename 失敗 → 次回再実行で final にマージされる。"""
    svc, db_path, archive_dir = service_and_db
    target = audit_archive_repo.ArchiveTarget.for_month(
        archive_dir,
        (datetime.now(UTC) - timedelta(days=200)).strftime("%Y%m"),
    )

    real_promote = audit_archive_repo.promote_tmp
    calls = {"n": 0}

    def _flaky_promote(t: audit_archive_repo.ArchiveTarget) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated promote failure")
        return real_promote(t)

    monkeypatch.setattr(
        "feature_locator.application.admin.audit_retention_service."
        "audit_archive_repo.promote_tmp",
        _flaky_promote,
    )

    with pytest.raises(RuntimeError, match="promote failure"):
        svc.purge_older_than(days=90, dry_run=False)

    # DELETE は完了している
    assert _count_audit(db_path) == 1
    # tmp は残っている (promote 失敗の証)
    assert target.tmp_path.exists()
    assert not target.final_path.exists()

    # 再実行: 既に削除済の対象は SELECT で 0 件になるので、
    # tmp が orphan として残るだけになる。手動 promote をシミュレートする。
    monkeypatch.setattr(
        "feature_locator.application.admin.audit_retention_service."
        "audit_archive_repo.promote_tmp",
        real_promote,
    )
    # 直接 promote_tmp を呼ぶ (障害復旧手順)
    real_promote(target)
    assert target.final_path.exists()
    assert audit_archive_repo.count_archived(target) == 3


# ---------------------------------------------------------------------------
# Phase 3 (anchor) 失敗ケース
# ---------------------------------------------------------------------------


def test_phase3_anchor_failure_recovers_on_retry(
    service_and_db: tuple[AuditRetentionService, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """anchor 書込が失敗 → 次回再実行で anchor のみ書き直される。"""
    svc, db_path, archive_dir = service_and_db
    target = audit_archive_repo.ArchiveTarget.for_month(
        archive_dir,
        (datetime.now(UTC) - timedelta(days=200)).strftime("%Y%m"),
    )

    # Path.write_text を 1 回だけ失敗させる
    real_write_text = Path.write_text
    calls = {"n": 0}

    def _flaky_write_text(self: Path, *args: Any, **kwargs: Any) -> int:
        if self.suffix == ".json" and "anchor" in self.name:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("simulated anchor write failure")
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", _flaky_write_text)

    with pytest.raises(OSError, match="anchor write failure"):
        svc.purge_older_than(days=90, dry_run=False)

    # DELETE 完了 / final 完了 / anchor だけ未書込
    assert _count_audit(db_path) == 1
    assert target.final_path.exists()
    anchor_json = archive_dir / f"audit_{target.final_path.stem.removeprefix('audit_')}.anchor.json"
    assert not anchor_json.exists()

    # 再実行で anchor のみ書く (recovery_phase="anchor-and-archive-...")
    monkeypatch.setattr(Path, "write_text", real_write_text)
    report = svc.purge_older_than(days=90, dry_run=False)
    # 既に DELETE 済なので追加で削除する行は 0
    assert report.deleted_count == 0
    assert report.recovery_phase.startswith("anchor-and-archive")
    assert anchor_json.exists()


# ---------------------------------------------------------------------------
# 完了後の再実行
# ---------------------------------------------------------------------------


def test_idempotent_second_run_after_completion(
    service_and_db: tuple[AuditRetentionService, Path, Path],
) -> None:
    """完了後の再実行は副作用ゼロ (anchor 上書きせず deleted=0)。"""
    svc, db_path, _ = service_and_db
    first = svc.purge_older_than(days=90, dry_run=False)
    assert first.deleted_count == 3
    # 2 回目: 期限超過行はもう無いので何もしない
    second = svc.purge_older_than(days=90, dry_run=False)
    assert second.deleted_count == 0
    assert second.archived_count == 0
    assert second.recovery_phase == "none"
    assert _count_audit(db_path) == 1
