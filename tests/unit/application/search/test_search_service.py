"""SearchService unit テスト (T24-L: N+1 解消 + 重複 loop 解消)。

検証観点:
    - ACL なし: マッチした全 features が返る、score 降順、limit/offset。
    - ACL あり: visible_file_ids から外れた feature は除外。
    - 空クエリ / 空 visible_file_ids の早期 return。
    - 特殊文字クエリでクラッシュしないこと。
    - file_count が PER_FEATURE_FILE_LIMIT で頭打ちになること。
    - search() と total_matching() が同じ ACL filter を共有すること。
    - 同一 (feature_id, file_id) ペアの重複 mention で file_count が二重計上されないこと。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from feature_locator.application.search.search_service import (
    PER_FEATURE_FILE_LIMIT,
    SearchService,
    search_service_from_db_path,
)
from feature_locator.db.connection import create_app_engine


@pytest.fixture
def search_db(tmp_path: Path) -> Path:
    """3 features + 2 files + 4 mentions (重複あり) の DB を作る。

    features:
        10 = 帳票印刷   (file 1, 2)
        11 = 帳票出力   (file 1)         ← 重複 mention が file 1 に 2 個
        12 = 請求書     (file 2)
    file_acls:
        - alice_sid に file 1 のみ allow
        - bob_sid に file 1, 2 両方 allow
    """
    db_path = tmp_path / "search.db"
    project_root = Path(__file__).resolve().parents[4]
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")

    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO folders (folder_id, folder_path, label) "
                "VALUES (1, '/test', 'sales')"
            )
        )
        for fid in (1, 2):
            conn.execute(
                text(
                    "INSERT INTO files (file_id, folder_id, source_path, file_name, "
                    "extension, status, conversion_status) "
                    f"VALUES ({fid}, 1, '/test/f{fid}.md', 'f{fid}.md', "
                    "'.md', 'active', 'success')"
                )
            )
        conn.execute(
            text(
                "INSERT INTO features (feature_id, canonical_name) "
                "VALUES (10, '帳票印刷'), (11, '帳票出力'), (12, '請求書')"
            )
        )
        # mentions: feature 10 -> file 1,2 / feature 11 -> file 1 x2 (重複) /
        # feature 12 -> file 2
        conn.execute(
            text(
                "INSERT INTO feature_mentions (mention_id, feature_id, file_id, "
                "alias, folder_path) VALUES "
                "(1, 10, 1, '帳票印刷', '/test'), "
                "(2, 10, 2, '帳票印刷', '/test'), "
                "(3, 11, 1, '帳票出力', '/test'), "
                "(4, 11, 1, '帳票出力', '/test'), "  # 同 (11, 1) 重複
                "(5, 12, 2, '請求書', '/test')"
            )
        )
    return db_path


def test_search_returns_score_desc_with_full_acl(search_db: Path) -> None:
    """ACL=None で「帳票」検索すると 帳票印刷 / 帳票出力 が score 降順で返る。"""
    svc = search_service_from_db_path(search_db)
    hits = svc.search("帳票", limit=10, offset=0, visible_file_ids=None)
    names = [h.canonical_name for h in hits]
    assert names == ["帳票印刷", "帳票出力"]  # 名前長で score tie → feature_id 昇順
    # 重複 mention があっても file_count は 1 件として数えられる (重複検出が効く)
    name_to_count = {h.canonical_name: h.file_count for h in hits}
    assert name_to_count["帳票印刷"] == 2
    assert name_to_count["帳票出力"] == 1


def test_search_filters_by_visible_file_ids(search_db: Path) -> None:
    """visible_file_ids={1} のとき file 2 しか紐づかない feature は除外される。"""
    svc = search_service_from_db_path(search_db)
    hits = svc.search("帳票", limit=10, offset=0, visible_file_ids={1})
    names = [h.canonical_name for h in hits]
    # 帳票印刷 は file 1 を含むので可視、帳票出力 も file 1 のみで可視
    assert set(names) == {"帳票印刷", "帳票出力"}


def test_search_excludes_feature_when_no_visible_file(search_db: Path) -> None:
    """visible_file_ids={2} なら 帳票出力 (file 1 のみ) は除外される。"""
    svc = search_service_from_db_path(search_db)
    hits = svc.search("帳票", limit=10, offset=0, visible_file_ids={2})
    names = {h.canonical_name for h in hits}
    assert "帳票印刷" in names
    assert "帳票出力" not in names


def test_search_empty_query_returns_empty(search_db: Path) -> None:
    """空クエリは早期 return。"""
    svc = search_service_from_db_path(search_db)
    assert svc.search("", limit=10, offset=0, visible_file_ids=None) == []
    assert svc.total_matching("", visible_file_ids=None) == 0


def test_search_empty_visible_set_returns_empty(search_db: Path) -> None:
    """visible_file_ids が空 set のとき (= 何も見えない) 早期 return。"""
    svc = search_service_from_db_path(search_db)
    assert svc.search("帳票", limit=10, offset=0, visible_file_ids=set()) == []
    assert svc.total_matching("帳票", visible_file_ids=set()) == 0


def test_search_non_positive_limit_returns_empty(search_db: Path) -> None:
    """limit <= 0 は早期 return (ガード節)。"""
    svc = search_service_from_db_path(search_db)
    assert svc.search("帳票", limit=0, offset=0, visible_file_ids=None) == []
    assert svc.search("帳票", limit=-1, offset=0, visible_file_ids=None) == []


def test_search_with_sql_special_chars_does_not_crash(search_db: Path) -> None:
    """SQL 特殊文字 (%、_、'、") を含むクエリでクラッシュしない。

    SearchService は Python の ``in`` 演算子で部分一致を判定するため、
    LIKE のメタ文字としては評価されない (バインドパラメータも使わない)。
    """
    svc = search_service_from_db_path(search_db)
    for q in ("%", "_", "'", '"', "%帳票%", "; DROP TABLE features; --"):
        # クラッシュせず、ヒット 0 件を期待 (これらは feature 名に含まれない)
        hits = svc.search(q, limit=10, offset=0, visible_file_ids=None)
        assert hits == []


def test_search_pagination(search_db: Path) -> None:
    """limit=1 / offset=0 / offset=1 で結果が pagination される。"""
    svc = search_service_from_db_path(search_db)
    page1 = svc.search("帳票", limit=1, offset=0, visible_file_ids=None)
    page2 = svc.search("帳票", limit=1, offset=1, visible_file_ids=None)
    assert len(page1) == 1
    assert len(page2) == 1
    assert page1[0].canonical_name != page2[0].canonical_name


def test_total_matching_consistent_with_search(search_db: Path) -> None:
    """total_matching() と search() が同じ ACL filter を共有する。"""
    svc = search_service_from_db_path(search_db)
    # ACL なし: 帳票一致は 2 件
    assert svc.total_matching("帳票", visible_file_ids=None) == 2
    # ACL 制限: visible={2} なら 帳票印刷 のみ可視 (帳票出力 は除外)
    assert svc.total_matching("帳票", visible_file_ids={2}) == 1
    # ACL 全可視: file 1/2 の両方 visible
    assert svc.total_matching("帳票", visible_file_ids={1, 2}) == 2


def test_search_file_count_capped(tmp_path: Path) -> None:
    """1 feature に大量 mention があっても file_count は PER_FEATURE_FILE_LIMIT で頭打ち。"""
    db_path = tmp_path / "cap.db"
    project_root = Path(__file__).resolve().parents[4]
    cfg = AlembicConfig()
    cfg.set_main_option(
        "script_location", str(project_root / "src/feature_locator/db/migrations")
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")

    engine = create_app_engine(str(db_path))
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO folders (folder_id, folder_path, label) "
                "VALUES (1, '/cap', 'cap')"
            )
        )
        n_files = PER_FEATURE_FILE_LIMIT + 50  # 250
        for i in range(n_files):
            conn.execute(
                text(
                    "INSERT INTO files (folder_id, source_path, file_name, "
                    "extension, status, conversion_status) "
                    f"VALUES (1, '/cap/f{i}.md', 'f{i}.md', '.md', "
                    "'active', 'success')"
                )
            )
        conn.execute(
            text(
                "INSERT INTO features (feature_id, canonical_name) "
                "VALUES (1, 'Cappy')"
            )
        )
        for i in range(n_files):
            conn.execute(
                text(
                    "INSERT INTO feature_mentions (feature_id, file_id, "
                    "alias, folder_path) "
                    f"VALUES (1, {i + 1}, 'cappy', '/cap')"
                )
            )

    svc = SearchService(db_path=str(db_path))
    hits = svc.search("Cappy", limit=10, offset=0, visible_file_ids=None)
    assert len(hits) == 1
    assert hits[0].file_count == PER_FEATURE_FILE_LIMIT


def test_search_query_dispatch_count_n_plus_1_solved(
    search_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T24-L 回帰: features 件数に対し O(1) クエリで集約されることを観測する。

    旧実装は ``fetch_files_for_feature(fid)`` を N+1 回呼び出していた。
    新実装は ``fetch_visible_files_for_features`` を 1 回呼び出す。
    """
    from feature_locator.similarity import db_gateways as gw_module

    original = gw_module.SqlAlchemySimilarityGateway.fetch_visible_files_for_features
    legacy = gw_module.SqlAlchemySimilarityGateway.fetch_files_for_feature
    bulk_call_count = 0
    legacy_call_count = 0

    def _counting_bulk(self, feature_ids, *, visible_file_ids):
        nonlocal bulk_call_count
        bulk_call_count += 1
        return original(self, feature_ids, visible_file_ids=visible_file_ids)

    def _counting_legacy(self, feature_id):
        nonlocal legacy_call_count
        legacy_call_count += 1
        return legacy(self, feature_id)

    monkeypatch.setattr(
        gw_module.SqlAlchemySimilarityGateway,
        "fetch_visible_files_for_features",
        _counting_bulk,
    )
    monkeypatch.setattr(
        gw_module.SqlAlchemySimilarityGateway,
        "fetch_files_for_feature",
        _counting_legacy,
    )

    svc = search_service_from_db_path(search_db)
    svc.search("帳票", limit=10, offset=0, visible_file_ids=None)
    # 旧 N+1 が起きていれば legacy が >= 1 回呼ばれる。新実装は 0 回。
    assert legacy_call_count == 0
    # bulk は 1 回 (search 内で 1 回呼ぶ)
    assert bulk_call_count == 1
