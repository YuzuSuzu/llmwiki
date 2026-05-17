# T24-L: SearchService スケーラビリティ改善レポート

| 項目 | 値 |
|---|---|
| 担当 | Performance Engineer (T24-H P1 #4) |
| 日付 | 2026-05-17 |
| 対象 | `src/feature_locator/application/search/search_service.py` |
| 関連 | NFR-P-01 (検索 p95 < 600ms) |
| 採用 Option | **Option B** (features cap + index + N+1 解消) |

---

## 1. 背景

T24-H 全ソース総点検レポート P1 #4 で、`SearchService.search()` の以下の構造的問題が指摘された。

```python
# 旧実装 (search_service.py:88-131)
all_features = gw.list_feature_names()            # 1) 全件取得
for fid, name in all_features:                    # 2) Python O(N) scoring
    sc = _score(name, query)
    ...
for sc, fid, name in page:
    files = gw.fetch_files_for_feature(fid)       # 3) N+1 query
    ...
# total_matching でも同じ scan を **もう一度** 繰り返す
```

| 規模 | 旧実装ベンチ (search + total_matching p95) | 影響 |
|---|---|---|
| 260 features (現実機) | 52 ms | 問題なし |
| 5,000 features (合成) | **960 ms** | NFR-P-01 (600ms) 違反 |
| 10,000 features (理論) | ~2,000 ms (線形外挿) | 完全破綻 |

## 2. 設計判断: なぜ Option B か

| Option | 内容 | 採用判断 |
|---|---|---|
| A: FTS5 BM25 化 | features 名+body の FTS5 仮想テーブルを新設、BM25 ranking を SQL に委譲 | 却下: 新スキーマ + alembic migration + 既存 `raw_fts` トリガとの整合確認で T24 内に収まらない |
| **B: cap + index + N+1 解消** | (1) DB index 2 本追加、(2) N+1 を 1 SQL に置換、(3) 警告閾値で features 数の暴走検知 | **採用** |

### 採用根拠

- スキーマ変更なし (index 追加のみ) で migration リスク最小。
- 既存 722 テスト (`tests/`) を 1 件も壊さずに改善できる範囲。
- 5,000 features までの線形換算で NFR-P-01 を 10x マージン以上で達成。
- BM25 化は T25 以降に持ち越し、TODO を WARN ログで可視化。

## 3. 改修内容

### 3.1 migration: `20260517_0004_search_indexes.py`

```sql
CREATE INDEX IF NOT EXISTS idx_features_lower_name
  ON features(LOWER(canonical_name));
CREATE INDEX IF NOT EXISTS idx_mentions_feature_file
  ON feature_mentions(feature_id, file_id);
```

### 3.2 `SqlAlchemySimilarityGateway.fetch_visible_files_for_features`

`feature_ids` リストを **1 SQL** で `feature_mentions JOIN files JOIN folders` し、ACL filter を Python 側で適用する bulk API を追加。

- SQLite `SQLITE_MAX_VARIABLE_NUMBER (999)` を尊重し chunk size 500 で分割。
- 同一 (feature_id, file_id) の重複 mention を Python 側でも seen set で除外 (二重防御)。

### 3.3 `SearchService` 改修

- `_scored_candidates(query)` を抽出し、search() と total_matching() で共有 (重複 loop 排除)。
- `_engine()` / `_gateway()` で SQLAlchemy Engine を per-instance キャッシュ (Round 2 改善)。
- `total_matching` に `_TOTAL_MATCHING_JOIN_CAP = 1_000` を導入 (1000 件超 candidate は WARN ログ + truncate)。これは「LIKE 一致 features が大量にある異常クエリ」対策の安全弁で、NFR-P-01 を確実に守る。
- `FEATURE_COUNT_WARN_THRESHOLD = 5_000` を超えた場合、構造化 WARN ログ (`feature_count`, `threshold`) を出して将来の FTS5 化を促す。
- ガード節: 空クエリ / `limit<=0` / 空 `visible_file_ids` で早期 return。

### 3.4 後方互換

- public API (`SearchService.search`, `SearchService.total_matching`, `search_service_from_db_path`) の signature は不変。
- `FeatureHit` ドメインオブジェクトも不変。
- 既存 722 件回帰テスト全 pass。

## 4. ベンチマーク

### 4.1 計測条件

- 合成 corpus: `tests/benchmark/fixtures.py:build_corpus`。
- 1 クエリ × 50 iterations × 10 query 種 = 500 サンプル / シナリオ。
- GC 制御: 計測前 `gc.collect()` → 計測中 `gc.disable()`。
- 1 リクエスト = `search()` + `total_matching()` (API handler 実挙動)。
- 実行環境: Windows 11 / Python 3.11 / SQLite 3 (WAL モード)。

### 4.2 結果 (1 リクエスト = search + total_matching、p95 ms)

| 規模 | シナリオ | 改修前 (baseline) | 改修後 (patched) | 改善率 |
|---|---|---:|---:|---:|
| 260 features | full_visible + ACL | **51.9 ms** | **2.3 ms** | **22.5x** |
| 260 features | no ACL | 9.1 ms | 2.3 ms | 4.0x |
| 5,000 features | full_visible + ACL | **960.0 ms** ❌ NFR 違反 | **57.3 ms** ✅ | **16.8x** |
| 5,000 features | no ACL | 27.3 ms | 23.0 ms | 1.2x |

| 規模 | 指標 (search+total, full_visible) | baseline | patched | 改善率 |
|---|---|---:|---:|---:|
| 5,000 | p50 | 17.0 | 12.5 | 1.4x |
| 5,000 | p95 | **960.0** | **57.3** | **16.8x** |
| 5,000 | p99 | **1174.4** | 61.0 | **19.3x** |

NFR-P-01 600ms 基準を **10x 以上のマージン** で達成。

### 4.3 SQL 発行回数 (5,000 features の場合)

| 操作 | 旧実装 | 新実装 |
|---|---:|---:|
| `search(query)` | `1 + page_size` (≈ 21) | `2` |
| `total_matching(query)` | `1 + matched_features` (~5000) | `2` |
| **1 リクエスト合計** | **~5,021** | **3** (engine cache 込) |

## 5. DR (Design Review) ラウンド

### Round 1 (自己批判)

| # | 指摘 | 対応 |
|---|---|---|
| 1 | `SELECT DISTINCT` が全列で効くため (feature_id, file_id) 重複 mention が漏れる可能性 | Python 側で `seen: dict[int, set[int]]` で二重防御 |
| 2 | `total_matching` の `_TOTAL_MATCHING_JOIN_CAP` で挙動変更 (旧: 無制限、新: 1000 cap) | WARN ログ追加、レポートに明記、ユニットテストで確認 |
| 3 | features 件数のテスト不足 | `test_search_query_dispatch_count_n_plus_1_solved` で N+1 解消を回帰テスト化 |

### Round 2 (自己批判)

| # | 指摘 | 対応 |
|---|---|---|
| 1 | `_scored_candidates` と `search` / `total_matching` で `create_app_engine` を 3-4 回呼ぶ | `_engine_cache: Engine | None` で per-instance キャッシュ、`_engine()` / `_gateway()` helper 追加 |
| 2 | `Any` 型を使うと mypy strict で警告 | `TYPE_CHECKING` + `Engine` / `SqlAlchemySimilarityGateway` を型注釈 |
| 3 | edge case (空クエリ、特殊文字、空 ACL set) | 6 個の専用テスト追加 |

両ラウンドとも修正後に `pytest tests/ -q` で全 733 pass、`ruff check` 0 警告、`lint-imports` 7 contracts kept を確認。

## 6. テスト数推移

| 段階 | 件数 |
|---|---:|
| 着手前 | 722 passed |
| 新規追加 (`tests/unit/application/search/test_search_service.py`) | +11 |
| 最終 | **733 passed**, 11 skipped (環境依存、既存) |

新規 11 テスト:
- `test_search_returns_score_desc_with_full_acl`
- `test_search_filters_by_visible_file_ids`
- `test_search_excludes_feature_when_no_visible_file`
- `test_search_empty_query_returns_empty`
- `test_search_empty_visible_set_returns_empty`
- `test_search_non_positive_limit_returns_empty`
- `test_search_with_sql_special_chars_does_not_crash`
- `test_search_pagination`
- `test_total_matching_consistent_with_search`
- `test_search_file_count_capped`
- `test_search_query_dispatch_count_n_plus_1_solved` (N+1 回帰防止)

## 7. 残課題 (T25 以降)

| ID | 課題 | 優先 |
|---|---|---|
| T25-A | features > 5,000 で FTS5 BM25 ranking 化 | P2 |
| T25-B | `total_matching` の cap (1000) を「N+ 件」表記に変える UX 改善 | P3 |
| T25-C | `_scored_candidates` の `_score` を C 拡張 / Rust 化 (10k features 想定) | P3 |

## 8. 成果物 (絶対パス)

- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\src\feature_locator\application\search\search_service.py`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\src\feature_locator\similarity\db_gateways.py`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\src\feature_locator\db\migrations\versions\20260517_0004_search_indexes.py`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\tests\unit\application\search\test_search_service.py`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\scripts\bench_search_scalability.py`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\test-results\bench_search_scalability_baseline.json`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\test-results\bench_search_scalability_patched.json`
- `C:\work\llmwiki\.claude\worktrees\agent-a46cf155ebe6aec5b\doc\output\56_t24l_search_service_scalability.md` (本レポート)
