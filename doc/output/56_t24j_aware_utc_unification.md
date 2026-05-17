# 56. T24-J: aware UTC `Clock` 統一 / naive datetime 一掃 (P1 #1 + #2)

| 項目 | 内容 |
|---|---|
| Task ID | T24-J |
| Issue | T24-H レポート P1 #1 (`datetime.now(UTC).replace(tzinfo=None)` 残存 7 箇所) + P1 #2 (`_UtcClock` 重複定義) |
| 修正タイプ | refactor (時刻ハンドリング統一、後方互換維持) |
| 完了日 | 2026-05-17 |
| 担当 | Feature Locator dev agent (worktree: `agent-a9a49683385fd2e8d`) |
| 関連 | T24-D (auth `_UtcClock` を aware UTC 化、本 PR の先行作業) |

## 1. 背景・問題

T24-D で `application/admin/auth_services._UtcClock` を **tz-aware UTC** に修正し、
外部 TOTP authenticator が JST 環境で常に拒否されるバグを解消した。

しかし T24-H 全ソース総点検で、依然として:

1. **7 箇所** の `datetime.now(UTC).replace(tzinfo=None)` が残存
2. **`_UtcClock` 重複定義** (`application/admin/auth_services.py:57` と
   `application/acl_service.py:57`、後者は naive のまま)

が検出された。

### リスク (連結時の不具合)

- `Clock` Port の本番実装が **2 箇所に重複** し、片方は aware / 片方は naive
- 将来 middleware で aware UTC を要求する経路に naive datetime が流入した瞬間に
  `TypeError: can't subtract offset-naive and offset-aware datetimes` が発生する
- 特に L1/L2 ACL cache の TTL 判定 (`self._clock.now() - entry.inserted_at`) は
  内部完結でしか動作確認されておらず、本 PR で aware UTC に切替えた瞬間に
  既存 DB 由来の naive ISO 文字列と衝突する潜在的爆発リスクがあった

## 2. 設計

### `infrastructure/time/utc_clock.py` (新規)

`Clock` Port (`domain/ports/clock.py`) の **唯一** の本番実装を新設パッケージに集約:

```python
class UtcClock:
    def now(self) -> datetime:
        return datetime.now(UTC)  # tz-aware
    def monotonic(self) -> float:
        return time.monotonic()

def aware_utc_now() -> datetime: ...
def ensure_aware_utc(value: datetime) -> datetime: ...
```

`ensure_aware_utc` は naive datetime を **UTC として解釈** して aware に昇格する
defensive helper (T24-D の `_parse_utc_iso` パターンの一般化)。
既に aware の場合は `astimezone(UTC)` で UTC に正規化する。

### caller 集約

| ファイル | 変更 |
|---|---|
| `application/admin/auth_services.py` | `_UtcClock` クラス削除 → `from ... import UtcClock as _UtcClock` (後方互換 alias) |
| `application/acl_service.py` | 同上 |
| `application/wiki_service.py` | `_utc_now_naive()` → `_utc_now() = aware_utc_now()` に rename + 実装変更 |
| `application/hardening_service.py` | 同上 |
| `infrastructure/audit/hash_chain.py` | 同上 (audit_log.ts に `+00:00` 接尾辞を書込) |
| `infrastructure/audit/anchor_sync.py` | 同上 (filename safe_ts で `+` → `Z` 置換も追加) |
| `infrastructure/acl/ntfs_acl_provider.py` | `_utcnow()` を aware UTC 化 |
| `infrastructure/acl/fake_acl_provider.py` | 同上 |
| `infrastructure/wiki/markdown_renderer.py` | `generated_at` 既定値を aware UTC 化 |

### 後方互換のための防御層 (L1/L2 cache)

`infrastructure/cache/l1_bitmap_cache.py` および
`infrastructure/cache/l2_acl_cache.py` の `_is_fresh()` に
`ensure_aware_utc` を両辺に挿入:

```python
def _is_fresh(self, entry: _L1Entry) -> bool:
    now_aware = ensure_aware_utc(self._clock.now())
    inserted_aware = ensure_aware_utc(entry.inserted_at)
    return now_aware - inserted_aware < self._ttl
```

これにより:
- **過去 DB に保存された naive ISO 文字列** (SQLite `CURRENT_TIMESTAMP` 由来) でも
  aware/naive 比較で TypeError を吐かない
- **既存テスト の `FakeClock`** が naive を返す現状実装も無修正で動く

## 3. 差分サマリ (修正前 → 修正後)

### 修正前 (例: `application/acl_service.py:57-68`)

```python
class _UtcClock:
    """``datetime.utcnow`` ベースの ``Clock`` 実装 (本番、auth と同等)。"""

    def now(self) -> datetime:
        """現在 UTC (tz-naive)。"""
        return datetime.now(UTC).replace(tzinfo=None)

    def monotonic(self) -> float:
        ...
```

### 修正後

```python
# T24-J: ``_UtcClock`` は ``infrastructure.time.UtcClock`` に集約された。
# 旧名 (``application.acl_service._UtcClock``) は import 文で再 export し、
# 既存 caller (``build_acl_services`` の default 等) と互換。
from feature_locator.infrastructure.time.utc_clock import UtcClock as _UtcClock
```

## 4. DR (Design Review) ラウンド結果

### Round 1: 自己批判レビュー

| 観点 | 結果 |
|---|---|
| Timezone 境界 | L1/L2 cache に `ensure_aware_utc` 防御を追加。FakeClock (naive) も無修正で動作 |
| 副作用 | `_utc_now_naive → _utc_now` rename は src/ のみ。tests/ は使用していない |
| 後方互換 (DB) | `audit_log.ts` / `acl_cache.evaluated_at` 既存 naive ISO 行は `ensure_aware_utc` で UTC 解釈 |
| 回帰テスト網羅 | 7 caller × aware UTC helper + L1/L2 mixed-tz × 3 TZ パラメタライズ |
| SOLID | UtcClock は単一責任、Clock Port を実装 (DIP 維持) |
| import-linter | application → infrastructure 経路は既存契約に違反せず (既に application/acl_service が infrastructure/cache を import 済) |

**Round 1 検出 issue**: なし (深く読んだが既知の defensive 範囲内)

### Round 2: 深掘りレビュー

| 観点 | 結果 |
|---|---|
| ISO 8601 文字列の lex sort | `+00:00` 接尾辞は seconds 以降に付くため、`WHERE ts < cutoff` のような lex 比較でも chronological order を保つ (math 検証済) |
| anchor ファイル名 | `+00:00` → `Z00-00` に置換、Windows/POSIX 双方で安全 |
| `EffectiveRights.evaluated_at` | in-memory のみ、DB に書込まれない (pre-existing behavior) |
| `AclEntry.synced_at` | bulk_insert_file_acls は DB 側 `CURRENT_TIMESTAMP` を使用、provider の synced_at は破棄される (pre-existing) |
| `audit_retention_service.cutoff_iso` | pre-existing で `replace(tzinfo=None)` で naive 文字列化、lex 比較で aware/naive 混在 DB と互換 |
| ZoneInfo on Windows | `tzdata` 既に dev dependency、Asia/Tokyo / America/New_York 動作確認済 |

**Round 2 検出 issue**: ruff の import-order 警告 1 件 (`tests/unit/infrastructure_time/test_utc_clock.py`)、`ruff --fix` で解消

## 5. テスト結果

| メトリック | 修正前 (T24-I 直後) | 修正後 (T24-J) |
|---|---:|---:|
| 全テスト pass | 722 | **756** (+34) |
| skipped | 11 | 11 (変化なし) |
| 新規追加 | - | **34** (`tests/unit/infrastructure_time/`) |
| ruff 新規警告 | - | 0 (pre-existing 2 件は変化なし) |
| import-linter contracts | 7 kept | **7 kept** (変化なし) |

### 新規テスト内訳

| ファイル | テスト数 | 観点 |
|---|---:|---|
| `tests/unit/infrastructure_time/test_utc_clock.py` | 20 | UtcClock 契約 / ensure_aware_utc 正規化 / 旧名 alias / 7 helper × aware UTC |
| `tests/unit/infrastructure_time/test_cache_aware_naive_compat.py` | 10 | L1/L2 cache aware/naive 混在 × 3 TZ パラメタライズ |
| `tests/unit/infrastructure_time/test_hash_chain_aware_ts.py` | 4 | audit_log aware ts + legacy naive ts mixed chain verify |
| **合計** | **34** | |

## 6. 後方互換性影響

### DB schema

**変更なし**。SQLite TEXT 列に ISO 8601 文字列で保存される。

### 既存データ

- `audit_log.ts` / `acl_cache.evaluated_at` / `acl_sync_state.last_synced_at` 等の
  既存 naive UTC ISO 行は **無修正で動く**。
- 新規 row は aware UTC ISO (`...+00:00`) で書込まれる。
- 混在チェーンを `verify_chain` で検証する回帰テスト追加済
  (`test_verify_chain_handles_explicit_naive_ts_legacy`)。

### 文字列 lex sort

`WHERE ts < cutoff` のような SQL 比較は、`+00:00` 接尾辞が秒以降に付くため
chronological order を保つ。math 検証:

- `"2026-05-17T10:00:00+00:00"` vs `"2026-05-17T10:00:00"`: 同時刻、shorter が小、`<` False (正しい)
- `"2026-05-17T10:00:01+00:00"` vs `"2026-05-17T10:00:00"`: chronologically later、`<` False (正しい)
- `"2026-05-16T23:00:00+00:00"` vs `"2026-05-17T00:00:00"`: chronologically earlier、`<` True (正しい)

### 旧 `_UtcClock` 参照

`application.admin.auth_services._UtcClock` / `application.acl_service._UtcClock` は
import 文で `UtcClock` を再 export しているため、既存ドキュメント (`doc/output/54_t24d_*.md`)
やテスト (`test_totp_timezone.py`, `test_db_gateways_tz.py`) のシンボル参照は **そのまま動く**。

### Wiki / log.md フォーマット

`generated_at` / log timestamp が ISO 接尾辞 `+00:00` を含むようになる。
- 人間が読む用途のみで、機械解析する箇所なし (grep で確認済)
- 既存 wiki/log.md ファイルは上書き不可 (atomic_swap append-only)、混在しても問題なし

### anchor 同期 JSON ファイル名

`AnchorPayload.ts` が `...+00:00` を含むため、ファイル名から `+` を `Z` に置換するロジックを追加
(`anchor_sync.py:LocalFileAnchor.submit`)。例:

- 旧: `2026-05-17T10-00-00_audit_42.json`
- 新: `2026-05-17T10-00-00Z00-00_audit_42.json`

ファイル名の正確な形式に依存するテストはない (grep 確認済)。

## 7. 改善された不変条件

T24-J 後に成立する不変条件:

1. **`Clock` Port 本番実装は `UtcClock` ただ 1 つ** (重複定義ゼロ)
2. **本番経路で生成される全 datetime は tz-aware UTC**
   (DB stored ts を除く既存値はパース時に `ensure_aware_utc` で aware に昇格)
3. **aware / naive 比較による TypeError は発生しない** (L1/L2 cache 防御済)
4. **連結時の middleware が aware UTC を期待しても crash しない** (本 PR の主要目的)

## 8. 推奨フォローアップ (本 PR スコープ外)

- **lint rule**: aware/naive 比較を検出する ruff custom rule (DTZ001-006) の有効化は現状未導入。
  T25 で `select = [...] + ["DTZ"]` 追加検討 (現状 DTZ 違反 ~50 件あり、別 PR で段階的修正必要)。
- **FakeClock の aware 化**: `tests/unit/acl/conftest.py:FakeClock` は naive のまま。
  T24-J の defensive normalization で動くが、将来 aware に統一する選択肢あり。
- **`audit_retention_service.cutoff_iso`**: pre-existing で naive 文字列化。lex sort の数学的安全性は
  本 PR で検証済だが、aware ISO に統一する選択肢あり (T25 検討)。

## 9. 参照

- `doc/output/55_t24h_source_audit_report.md` P1 #1 / #2 (本 PR のトリガ)
- `doc/output/54_t24d_totp_timezone_fix.md` (auth 側先行修正)
- ADR-017 (Clock Port、テスト決定論性)
- Python 3.12+ `datetime.utcnow()` deprecation

## 10. 修正ファイル一覧

### 新規 (3)

- `src/feature_locator/infrastructure/time/__init__.py`
- `src/feature_locator/infrastructure/time/utc_clock.py`
- `tests/unit/infrastructure_time/__init__.py`
- `tests/unit/infrastructure_time/test_utc_clock.py`
- `tests/unit/infrastructure_time/test_cache_aware_naive_compat.py`
- `tests/unit/infrastructure_time/test_hash_chain_aware_ts.py`

### 変更 (11)

- `src/feature_locator/application/admin/auth_services.py`
- `src/feature_locator/application/acl_service.py`
- `src/feature_locator/application/wiki_service.py`
- `src/feature_locator/application/hardening_service.py`
- `src/feature_locator/infrastructure/audit/hash_chain.py`
- `src/feature_locator/infrastructure/audit/anchor_sync.py`
- `src/feature_locator/infrastructure/acl/ntfs_acl_provider.py`
- `src/feature_locator/infrastructure/acl/fake_acl_provider.py`
- `src/feature_locator/infrastructure/wiki/markdown_renderer.py`
- `src/feature_locator/infrastructure/cache/l1_bitmap_cache.py`
- `src/feature_locator/infrastructure/cache/l2_acl_cache.py`
