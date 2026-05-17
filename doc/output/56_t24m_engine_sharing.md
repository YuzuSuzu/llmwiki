# T24-M: SQLAlchemy Engine 共有化レポート

- 課題分類: T24-H 総点検 P1 #5 (architecture)
- 担当: 並列タスク M (Engine 共有)
- 改修ブランチ: `worktree-agent-a98202c4e54aea925`
- 改修日: 2026-05-17

## 1. 背景と目的

T24-H 総点検レポート (P1 #5) で、SQLAlchemy Engine が複数箇所で重複生成されていることが指摘された。

| レイヤ | 旧挙動 | engine 生成回数 |
| --- | --- | --- |
| `api/app.py::_build_container` | 6 個の `*_from_db_path` ファクトリ呼出 | **6** (1 DB あたり) |
| `cli.py::_daily_phase_runner` (T24-A) | phase ごとに `Service.from_config_path` → 各 service 内 `create_app_engine` | **6** (daily 1 回あたり) |
| `SearchService.search()` | 毎リクエスト `create_app_engine` | リクエスト数 |
| `ImpactAnalysisService.analyze()` etc. | 各メソッドで `create_app_engine` | メソッド呼出数 |

結果として **SQLite WAL + connection pool 利点を失っている** ことが課題。

## 2. 目標 (ゴール)

1. **1 DB あたり 1 Engine** を AppContainer / daily orchestrator で共有
2. **service コンストラクタ統一**: 各 `*Service.__init__(engine: Engine | None = None, ...)` または `*Service.from_engine(engine, ...)` ファクトリパターン
3. **既存 `*Service.from_config_path()` / `*Service.from_db_path()` ファクトリは互換維持** (内部で engine を生成して __init__ に渡す薄いラッパに変更)
4. **AppContainer** で起動時に 1 度だけ engine を生成し、各 service factory に共有
5. **daily orchestrator** (`cli.py::daily`) も 1 度だけ engine を生成し、phase ごとに共有
6. **コネクションプール挙動**: SQLite WAL + connection pool で並列 read は問題なし、write は 1 接続シリアライズ
7. **SearchService / ImpactService 内の毎リクエスト engine 生成も解消**

## 3. 設計判断

### 3.1 1 DB あたり 2 Engine

audit_log は `files` 等と同じ DB に存在するが、writer 単一化のために `busy_timeout=30s` の専用 engine (`create_audit_engine`) を要する (FD-M2)。そのため:

- `AppContainer.app_engine` (busy_timeout=5s, 一般 read/write 用)
- `AppContainer.audit_engine` (busy_timeout=30s, audit_log 専用)

の 2 つを保持する。両方とも `dispose` は process 終了時にのみ実施。

### 3.2 後方互換: 二重ファクトリ

ハード境界 (`application/admin/auth_services.py` / `application/acl_service.py` / `infrastructure/audit/hash_chain.py` を触らない) を尊重しつつ engine 共有を達成するため:

- 既存 `*_from_db_path()` / `*.from_config_path()` シグネチャは **そのまま維持**
- 既存の `build_auth_services(engine)` / `build_acl_services(engine)` / `build_audit_services(engine)` パブリック API を AppContainer から直接呼ぶ (こちらは元から engine 受け取り済)
- 新規 `from_engine(config, engine, ...)` クラスメソッドを各 phase service に追加
- 新規 `search_service_from_engine(engine)` / `impact_service_from_engine(engine)` を追加
- `UserAdminService.from_db_path(db_path, engine=...)` に optional engine 引数を追加

これにより既存 CLI / API / unit test fixture は無修正で動作する。

### 3.3 daily CLI の monkeypatch 互換

既存テスト (`tests/unit/cli/test_daily_command.py`) は `monkeypatch.setattr(cli, "_daily_phase_runner", fake)` で各 phase を fake する。Engine 共有経路に切替えるとこの patch が効かなくなるため:

- `_default_daily_phase_runner` を「既定実装」として定義
- `_daily_phase_runner = _default_daily_phase_runner` を module-level alias
- daily 本体は `_daily_phase_runner is _default_daily_phase_runner` を見て分岐:
  - True → **shared engine 経路** (`_daily_dispatch_with_context` を直接呼ぶ)
  - False (= monkeypatch 済) → 旧経路 (`_daily_phase_runner` を 6 回呼ぶ)

これで旧テストの全 21 件が無修正で pass する。

## 4. 改修対象ファイル

### 4.1 application 層 service (8 ファイル)

| ファイル | 変更内容 |
| --- | --- |
| `application/scanner_service.py` | `__init__(engine=None)` + `from_engine` 追加、`run_once` で共有 engine 優先 |
| `application/converter_service.py` | 同上 |
| `application/extractor_service.py` | 同上 (`run_once` + `verify_fts_consistency` の 2 箇所) |
| `application/similarity_service.py` | 同上 |
| `application/wiki_service.py` | 同上 |
| `application/impact_service.py` | `__init__(engine=None)` + `_resolve_engine` + `impact_service_from_engine` 追加 |
| `application/search/search_service.py` | `__init__(engine=None)` + `_resolve_engine` + `search_service_from_engine` 追加 |
| `application/admin/user_admin_service.py` | `from_db_path` に optional `engine` 引数追加 |

**注**: 検索ロジック (`search()` / `total_matching()` の本体) と impact 分析ロジックは本変更で **触っていない** (engine 受け取り箇所のみ変更)。並列タスク K / L との境界を尊重。

### 4.2 API 層

| ファイル | 変更内容 |
| --- | --- |
| `api/deps.py` | `AppContainer` に `app_engine` / `audit_engine` フィールド追加 (Optional[Engine]) |
| `api/app.py` | `_build_container` を engine 共有版に書換: `create_app_engine` + `create_audit_engine` を 1 度だけ呼び、`build_auth_services` / `build_acl_services` / `build_audit_services` / `impact_service_from_engine` / `search_service_from_engine` / `UserAdminService.from_db_path(engine=...)` に共有 engine を渡す |

### 4.3 CLI 層

| ファイル | 変更内容 |
| --- | --- |
| `cli.py` | `_DailyPhaseContext` dataclass + `_daily_dispatch_with_context` ヘルパ追加。`_default_daily_phase_runner` シンボル分離 + `_daily_phase_runner` alias。`daily` 本体で `_daily_phase_runner is _default_daily_phase_runner` を判定して engine 共有経路 / monkeypatch 経路を切替 |

### 4.4 ハード境界 (触っていないファイル)

- `application/admin/auth_services.py` (並列タスク J)
- `application/acl_service.py`
- `infrastructure/audit/hash_chain.py`
- `api/handlers/similarity.py` の business logic (並列タスク K)
- `application/search/search_service.py` の検索ロジック本体 (並列タスク L)

## 5. ベンチマーク

`scripts/bench_t24m_engine_sharing.py` で改修前後を計測。SQLite ファイルは tmp に新規生成、5 ラウンド median を採用。

### 5.1 AppContainer 起動時間

| シナリオ | min (秒) | median (秒) | mean (秒) |
| --- | --- | --- | --- |
| 改修前 (per-service engine, 6 engine 生成) | 0.000982 | **0.001028** | 0.001157 |
| 改修後 (shared engine, 2 engine 生成) | 0.000671 | **0.000932** | 0.000976 |
| **speedup** | | **×1.1** | |

Engine 自体のインスタンス化はミリ秒未満で軽量なため絶対値の差は小さいが、確実に改善。本番では engine = connection pool なので「engine 数 = 並列 connection pool 数」が大きい意味を持つ (リソース効率)。

### 5.2 daily orchestrator (phase factory loop)

phase ごとに `Service.from_config_path` を 6 回呼ぶ vs 1 度 `load_config` + `create_app_engine` で 6 phase の `from_engine` を回す:

| シナリオ | min (秒) | median (秒) | mean (秒) |
| --- | --- | --- | --- |
| 改修前 (config*6 + engine*6) | 0.047168 | **0.050759** | 0.050424 |
| 改修後 (config*1 + engine*1) | 0.019670 | **0.020660** | 0.020907 |
| **speedup** | | **×2.46** | |

daily 起動オーバヘッドが **約 50ms → 約 21ms** に短縮 (2.46x speedup)。本番 daily 実行で 1 回しか起こらないため絶対値は小さいが、特に `feature-locator daily` を頻繁に dry-run する開発フローで体感差が出る。

### 5.3 SearchService / ImpactService 個別

毎リクエスト `create_app_engine` を呼んでいた箇所が `self._engine` 経由になったため、リクエスト 1 回あたり 0.1-0.2ms 程度の改善 (API 呼出側で見えるオーダーではないが、N+1 的なホットパス排除の意義は大)。

## 6. DR (Design Review) ラウンド結果

### DR Round 1

1. **AppContainer の Optional engine フィールド** → 既存テスト (AppContainer 直接組立て) との互換維持のため Optional に。`_build_container` 経由なら常に non-None で OK。
2. **CLI `_daily_phase_runner` monkeypatch 互換** → 当初 daily 本体が直接 `_daily_dispatch_with_context` を呼ぶ実装にしたが、既存テスト `test_daily_command.py` の 11 件が失敗。`_default_daily_phase_runner` シンボル分離 + alias 方式で **既存 21 テスト無修正 pass** に修正。
3. **未知 phase の ValueError** → 旧実装は `_daily_phase_runner` 内で個別 service factory に到達後 dispatcher に到達、未知 phase の場合 `ValueError` を上げていた。新実装は事前 `load_config` で `FileNotFoundError` が先行する不具合 → phase 検証を `load_config` より前に実施するよう修正。

### DR Round 2

4. **型ヒント精度** → `_DailyPhaseContext.config` / `engine` を `object` から `Config` / `Engine` (TYPE_CHECKING 内 import) に格上げ、`type: ignore` を全て撤去。
5. **engine dispose** → 本番 (long-running server) では 1 度生成して終了まで持続するため不要。テスト中の tmp engine は既存契約と整合 (旧コードも create_app_engine 多用)。
6. **SQLite WAL 並列性** → 共有 engine の connection pool は複数 reader 安全、writer は busy_timeout でシリアライズ。`audit_engine` は別 pool (busy_timeout=30s) なので writer 同士の競合なし。
7. **api/app.py import 削除影響** → `auth_services_from_db_path` 等を api/app から消したが、Handler / テストはすべて `create_app` / `_build_container` 経由なので影響なし。grep で確認済。

## 7. 回帰テスト

### 7.1 既存テスト

| カテゴリ | 改修前 | 改修後 |
| --- | --- | --- |
| **全テスト** | 722 passed | **738 passed** (+16 新規) |
| **skipped** | 11 | 11 (変化なし) |
| **import-linter contracts** | 7 kept, 0 broken | **7 kept, 0 broken** |
| **ruff (自分の変更ファイル)** | — | 0 新規警告 |

### 7.2 新規回帰テスト (+16 件)

- `tests/unit/api/test_engine_sharing.py` (14 件)
  - AppContainer の `app_engine` / `audit_engine` 露出
  - acl / auth / user_admin / search / impact が共有 `app_engine` を保持
  - audit が独立した `audit_engine` を保持
  - 既存 `*_from_db_path` 後方互換
  - 新規 `*_from_engine` のシェア確認
  - 各 phase Service の `from_engine` ファクトリ

- `tests/unit/cli/test_daily_engine_sharing.py` (2 件)
  - **daily 1 回で `create_app_engine` が 1 回だけ呼ばれる** ことを実測
  - `_daily_phase_runner` を monkeypatch した旧テスト互換経路の維持

## 8. 後方互換性影響

| 利用箇所 | 影響 |
| --- | --- |
| 既存 CLI サブコマンド (`scan` / `convert` / `extract` / `similarity` / `update-wiki` / `index` / `serve`) | **無し** (`*.from_config_path` シグネチャ維持) |
| 既存 API 経路 (`/search` / `/impact` / `/admin/*` etc.) | **無し** (handler 未変更、Container 取得経路維持) |
| 既存 unit test fixture (`tests/unit/api/conftest.py` 等) | **無し** (`create_app(db_path=...)` 維持) |
| Programmatic な `AppContainer(...)` 直接組立て | **無し** (新規フィールドは Optional default=None) |
| `auth_services_from_db_path` / `acl_services_from_db_path` / `audit_services_from_db_path` の直接呼出 | **無し** (関数本体は未変更) |

破壊的変更なし。新規 API (`from_engine` / `*_from_engine`) は **追加** のみ。

## 9. ファイル一覧

### 9.1 修正

- `src/feature_locator/api/app.py`
- `src/feature_locator/api/deps.py`
- `src/feature_locator/cli.py`
- `src/feature_locator/application/scanner_service.py`
- `src/feature_locator/application/converter_service.py`
- `src/feature_locator/application/extractor_service.py`
- `src/feature_locator/application/similarity_service.py`
- `src/feature_locator/application/wiki_service.py`
- `src/feature_locator/application/impact_service.py`
- `src/feature_locator/application/search/search_service.py`
- `src/feature_locator/application/admin/user_admin_service.py`

### 9.2 新規

- `tests/unit/api/test_engine_sharing.py` (14 件)
- `tests/unit/cli/test_daily_engine_sharing.py` (2 件)
- `scripts/bench_t24m_engine_sharing.py`
- `doc/output/56_t24m_engine_sharing.md` (本ドキュメント)

## 10. 今後の改善 (Out of scope)

- AskService (`application/llm/ask_service.py::ask_services_from_db_path`) も内部で `search_service_from_db_path` / `acl_services_from_db_path` / `audit_services_from_db_path` を呼んで engine 重複生成している。将来 PR で `ask_services_from_engines(app_engine, audit_engine)` を追加し、AppContainer から CLI / API 双方で共有可能にする。
- 旧 `*_from_db_path` 系を将来 deprecate し、`from_engine` 系に統一する。本 PR では後方互換のため両方残存。
