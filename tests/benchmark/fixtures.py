"""benchmark 用大規模 DB fixture 生成 (T21 Round 1 DR M-2 / N-1 対応)。

責務:
    - LoadProfile 定義 (light / medium / heavy)
    - Alembic で空 DB に最新 schema を適用
    - folders / files / features / mentions / file_acls の bulk insert
    - heavy プロファイルでも N+1 を起こさない pre-computed map

設計判断:
    - DDL は持たない (regression リスク排除、Alembic に依存)。
    - ``_bulk_insert_mentions`` は file_id → folder_path map を事前構築し
      ループ内ネスト SELECT を排除 (M-2)。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text
from sqlalchemy.engine import Engine

from feature_locator.acl.db_gateways import FileAclInsert, SqlAlchemyAclGateway
from feature_locator.db.connection import create_app_engine

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------------
# ロードプロファイル
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadProfile:
    """1 つのロードプロファイル設定。"""

    name: str
    file_count: int
    feature_count: int
    user_count: int
    concurrent_users: int
    request_count: int


#: 利用可能プロファイル一覧 (3 段階、ローカル PC で完走することを優先)。
PROFILES: dict[str, LoadProfile] = {
    "light": LoadProfile(
        name="light",
        file_count=1_000,
        feature_count=100,
        user_count=10,
        concurrent_users=1,
        request_count=100,
    ),
    "medium": LoadProfile(
        name="medium",
        file_count=5_000,
        feature_count=500,
        user_count=50,
        concurrent_users=10,
        request_count=1_000,
    ),
    "heavy": LoadProfile(
        name="heavy",
        file_count=10_000,
        feature_count=1_000,
        user_count=100,
        concurrent_users=100,
        request_count=10_000,
    ),
}


def get_active_profile() -> LoadProfile:
    """環境変数 ``FL_LOAD_PROFILE`` から profile を選択する。"""
    name = os.environ.get("FL_LOAD_PROFILE", "light").lower()
    if name not in PROFILES:
        logger.warning("unknown profile %s, fallback to light", name)
        name = "light"
    return PROFILES[name]


# ----------------------------------------------------------------------------
# Alembic schema 適用
# ----------------------------------------------------------------------------


def apply_migrations(db_path: Path, project_root: Path) -> None:
    """Alembic で空 DB に最新 schema を適用する。"""
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")


# ----------------------------------------------------------------------------
# 大規模 DB fixture
# ----------------------------------------------------------------------------


@dataclass
class BuiltCorpus:
    """benchmark 用ダミー corpus の総覧。"""

    engine: Engine
    db_path: Path
    profile: LoadProfile
    feature_ids: list[int] = field(default_factory=list)
    file_ids: list[int] = field(default_factory=list)
    sids: list[str] = field(default_factory=list)
    feature_names: list[str] = field(default_factory=list)


def _bulk_insert_folders(engine: Engine, count: int) -> list[int]:
    """``folders`` を ``count`` 件投入し folder_id 列を返す。"""
    folder_ids: list[int] = []
    with engine.begin() as conn:
        for i in range(count):
            res = conn.execute(
                text(
                    "INSERT INTO folders (folder_path, label) "
                    "VALUES (:p, :l)"
                ),
                {"p": f"/bench/folder_{i:04d}", "l": f"label_{i % 10:02d}"},
            )
            folder_ids.append(int(res.lastrowid))
    return folder_ids


def _bulk_insert_files(
    engine: Engine, folder_ids: list[int], count: int
) -> list[int]:
    """``files`` を ``count`` 件投入し file_id 列を返す。"""
    if not folder_ids:
        raise ValueError("folder_ids must not be empty")
    file_ids: list[int] = []
    with engine.begin() as conn:
        for i in range(count):
            fld = folder_ids[i % len(folder_ids)]
            res = conn.execute(
                text(
                    "INSERT INTO files ("
                    "source_path, folder_id, file_name, extension, "
                    "size_bytes, modified_at, status, classifier_category"
                    ") VALUES (:p, :fid, :n, :ext, :sz, :mod, 'active', 'design')"
                ),
                {
                    "p": f"/bench/folder_{i % len(folder_ids):04d}/file_{i:06d}.md",
                    "fid": fld,
                    "n": f"file_{i:06d}.md",
                    "ext": ".md",
                    "sz": 1024,
                    "mod": "2026-05-15T00:00:00",
                },
            )
            file_ids.append(int(res.lastrowid))
    return file_ids


def _bulk_insert_features(
    engine: Engine, count: int, *, name_seed: list[str] | None = None
) -> tuple[list[int], list[str]]:
    """``features`` を ``count`` 件投入し ``(feature_id, name)`` 列を返す。"""
    seed = list(name_seed or [])
    feature_ids: list[int] = []
    feature_names: list[str] = []
    used_names: set[str] = set()
    with engine.begin() as conn:
        for i in range(count):
            if i < len(seed):
                name = seed[i]
            else:
                name = f"BenchFeature_{i:04d}"
            if name in used_names:
                name = f"{name}_dup{i:04d}"
            used_names.add(name)
            res = conn.execute(
                text(
                    "INSERT INTO features (canonical_name, feature_type) "
                    "VALUES (:n, 'design')"
                ),
                {"n": name},
            )
            feature_ids.append(int(res.lastrowid))
            feature_names.append(name)
    return feature_ids, feature_names


def _bulk_insert_aliases(
    engine: Engine,
    feature_id_by_name: dict[str, int],
    alias_map: dict[str, list[str]],
) -> int:
    """gold-set alias を ``feature_aliases`` に bulk insert する (M-1 対応)。

    Args:
        engine: SQLAlchemy engine。
        feature_id_by_name: canonical_name → feature_id マップ。
        alias_map: canonical_name → alias 列。

    Returns:
        投入件数。
    """
    if not alias_map:
        return 0
    rows: list[dict[str, object]] = []
    for canonical, aliases in alias_map.items():
        fid = feature_id_by_name.get(canonical)
        if fid is None:
            continue
        seen: set[str] = set()
        for alias in aliases:
            if not alias or alias in seen:
                continue
            seen.add(alias)
            rows.append(
                {
                    "feature_id": fid,
                    "alias": alias,
                    "confidence": 0.9,
                    "source": "goldset_seed",
                }
            )
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO feature_aliases "
                "(feature_id, alias, confidence, source) "
                "VALUES (:feature_id, :alias, :confidence, :source)"
            ),
            rows,
        )
    return len(rows)


def _bulk_insert_mentions(
    engine: Engine, feature_ids: list[int], file_ids: list[int]
) -> int:
    """各 feature を ~5 ファイルに mention 紐付け (M-2: N+1 解消)。

    file_id → folder_path のマップを事前構築してネスト SELECT を排除する。
    """
    if not feature_ids or not file_ids:
        return 0

    # 1) folder_path map を pre-fetch (M-2 対応、O(F) 1 回のみ)
    folder_path_by_file: dict[int, str] = {}
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT files.file_id, folders.folder_path "
                "FROM files "
                "JOIN folders ON folders.folder_id = files.folder_id"
            )
        ).fetchall()
    for fid, fpath in rows:
        folder_path_by_file[int(fid)] = str(fpath)

    # 2) bulk insert (1 トランザクション、executemany)
    payload: list[dict[str, object]] = []
    for fid in feature_ids:
        sample = [file_ids[(fid * 7 + k) % len(file_ids)] for k in range(5)]
        for file_id in sample:
            payload.append(
                {
                    "fid": fid,
                    "alias": f"alias_{fid:04d}",
                    "fid_f": file_id,
                    "folder_path": folder_path_by_file.get(int(file_id), ""),
                }
            )
    if not payload:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO feature_mentions ("
                "feature_id, alias, file_id, folder_path, "
                "classifier_category, hit_count, confidence, detected_by"
                ") VALUES ("
                ":fid, :alias, :fid_f, :folder_path, "
                "'design', 1, 0.9, 'keyword')"
            ),
            payload,
        )
    return len(payload)


def _bulk_insert_file_acls(
    engine: Engine, sids: list[str], file_ids: list[int]
) -> int:
    """各 SID に file 全体の ~10% を allow させる。"""
    if not sids or not file_ids:
        return 0
    gw = SqlAlchemyAclGateway(engine)
    full_visible_entries = [
        FileAclInsert(file_id=int(fid), sid=sids[0], perm="allow", source="ntfs")
        for fid in file_ids
    ]
    total = gw.bulk_insert_file_acls(full_visible_entries)
    per_sid = max(1, len(file_ids) // 10)
    n_files = len(file_ids)
    for idx, sid in enumerate(sids[1:], start=1):
        # Round 2 DR M-5: wrap-around を含めて常に per_sid 件選ぶようにする。
        # 旧実装は slice_end > n_files の場合に subset が短くなり、末尾 SID で
        # ACL 件数が決定論的に減少していた (eviction シナリオの再現性を阻害)。
        slice_start = (idx * per_sid) % max(1, n_files)
        if slice_start + per_sid <= n_files:
            subset = file_ids[slice_start : slice_start + per_sid]
        else:
            # wrap-around 結合
            head = file_ids[slice_start:]
            tail_needed = per_sid - len(head)
            subset = head + file_ids[:tail_needed]
        if not subset:
            subset = file_ids[:per_sid]
        entries = [
            FileAclInsert(file_id=int(fid), sid=sid, perm="allow", source="ntfs")
            for fid in subset
        ]
        total += gw.bulk_insert_file_acls(entries)
    return total


def build_corpus(
    db_path: Path,
    project_root: Path,
    profile: LoadProfile,
    *,
    feature_name_seed: list[str] | None = None,
    sid_count_override: int | None = None,
    alias_map: dict[str, list[str]] | None = None,
) -> BuiltCorpus:
    """大規模 fixture を作る。

    Args:
        db_path: 出力先 sqlite DB パス (上書き)。
        project_root: プロジェクトルート (Alembic script_location 解決用)。
        profile: ロードプロファイル。
        feature_name_seed: gold-set 由来の機能名を投入したい場合のリスト。
        sid_count_override: profile.user_count を上書き (C-3 eviction 試験用)。
        alias_map: feature_aliases に投入する alias 列 (M-1 alias_recall 計測用)。
    """
    if db_path.exists():
        db_path.unlink()
    apply_migrations(db_path, project_root)

    engine = create_app_engine(str(db_path))
    folder_ids = _bulk_insert_folders(engine, count=max(20, profile.feature_count // 20))
    file_ids = _bulk_insert_files(engine, folder_ids, count=profile.file_count)
    feature_ids, feature_names = _bulk_insert_features(
        engine, count=profile.feature_count, name_seed=feature_name_seed
    )

    # gold-set seed と alias 投入 (M-1)
    if alias_map:
        feature_id_by_name = dict(zip(feature_names, feature_ids, strict=False))
        _bulk_insert_aliases(engine, feature_id_by_name, alias_map)

    _bulk_insert_mentions(engine, feature_ids, file_ids)

    sid_count = sid_count_override if sid_count_override is not None else profile.user_count
    sids = [f"S-1-5-21-1-2-{i:05d}" for i in range(sid_count)]
    _bulk_insert_file_acls(engine, sids, file_ids)

    logger.info(
        "built benchmark corpus",
        extra={
            "profile": profile.name,
            "files": len(file_ids),
            "features": len(feature_ids),
            "sids": len(sids),
        },
    )
    return BuiltCorpus(
        engine=engine,
        db_path=db_path,
        profile=profile,
        feature_ids=feature_ids,
        file_ids=file_ids,
        sids=sids,
        feature_names=feature_names,
    )


__all__ = [
    "PROFILES",
    "BuiltCorpus",
    "LoadProfile",
    "apply_migrations",
    "build_corpus",
    "get_active_profile",
]
