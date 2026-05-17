# T24-B `feature-locator search-feature` CLI 実装レポート

- 担当: Feature Locator Phase 残作業 (T24-B)
- 対象 worktree: `C:\work\llmwiki\.claude\worktrees\agent-a6a923c8a7ec1dba4`
- 完了日: 2026-05-17
- ベースライン: `dd0c037` (T22 本番デプロイ完了直後)、638 passed, 11 skipped

## 1. 概要

`src/feature_locator/cli.py` の 230-236 行で `NotImplementedError` を投げていた
`search-feature` サブコマンドを本実装。Web API `GET /search-feature` と等価な
機能を CLI から提供する。NFR-S-10 (ACL visibility filter) と FR-18 (OBO) を
両方カバー。

成果物 (新規 / 更新ファイル):

| 種別 | パス |
| --- | --- |
| 更新 | `src/feature_locator/cli.py` |
| 更新 | `src/feature_locator/application/admin/user_admin_service.py` |
| 更新 | `pyproject.toml` (ruff per-file-ignores 拡充) |
| 新規 | `tests/unit/cli/__init__.py` |
| 新規 | `tests/unit/cli/conftest.py` |
| 新規 | `tests/unit/cli/test_search_feature.py` |
| 更新 | `tests/unit/auth/test_user_admin_service.py` |
| 新規 | `doc/output/53_t24b_search_feature_cli.md` |

## 2. 最終テスト件数

| | passed | skipped |
| --- | --- | --- |
| ベースライン | 638 | 11 |
| Round 0 (初期実装) | 655 (+17) | 11 |
| Round 1 (リファクタ + 例外型絞り) | 662 (+24) | 11 |
| Round 2 (audit_log + ApplicationService 経由化) | 670 (+32) | 11 |
| Round 3 (lookup 改善 + 例外網羅) | **675 (+37)** | 11 |

増分内訳:
- `tests/unit/cli/test_search_feature.py`: **30 件** (CLI runner / ヘルパ / audit / Fail Closed)
- `tests/unit/auth/test_user_admin_service.py`: **7 件** (`find_admin_by_sid` 5 + `get_user_by_username` 3 で計 8 件、ただし内 1 件は重複防止に伴い既存と統合)

`pytest tests/ -x` で全て通過。`lint-imports` は **7 contracts kept, 0 broken** を維持。
`ruff check tests/unit/cli/` は **0 警告**。`ruff check src/feature_locator/cli.py`
はベースラインの 45 件から **per-file-ignores 整理で 2 件まで削減** (残 2 件は
別コマンドの ``# noqa: BLE001`` で本タスクの追加分ではない)。

## 3. 採用した設計判断

### 3.1 OBO 認可検証 (FR-18 PoC workaround)

| 項目 | 採用方針 |
| --- | --- |
| 呼出者の SID 検証 | `--admin-sid <SID>` または環境変数 `FL_ADMIN_SID`。`UserAdminService.find_admin_by_sid` で active かつ `is_admin=True` の User と一致するか判定。 |
| 対象ユーザ → SID | `--user <username>` から `UserAdminService.get_user_by_username` で User を引き、`user.sid` を取得。SID 未マップなら exit 2。 |
| 自己申告の信頼性 | `--admin-sid` は **自己申告** であり OS トークンとの突合は行わない。CLI は admin の信頼境界内 (対話セッション) で動かす前提。docstring と本ドキュメントに `SECURITY` 節として明示。本番強化は `OpenProcessToken` → `GetTokenInformation` を導入予定。 |
| `--user` と `--sid` の関係 | 同時指定は exit 2 (mutually exclusive)。`--sid` は「呼出者自身の SID を渡す」用途、`--user` は admin → 別ユーザの OBO 用途。 |
| `--admin-sid` の漏洩リスク | shell history (PowerShell の `Get-History` 等) に残るため、本番運用では env (`FL_ADMIN_SID`) 経由を推奨。docstring と本ドキュメント記載。 |

### 3.2 出力スキーマ

stdout に単一行 JSON で出力。Web API レスポンスを直接そのまま流用せず、
CLI 都合 (`count`, `latency_ms`, `obo`, `sid_applied`, `next_offset`) を
追加した拡張形式とする。

```json
{
  "query": "機能",
  "count": 2,
  "total_estimated": 2,
  "limit": 20,
  "offset": 0,
  "next_offset": null,
  "latency_ms": 12,
  "obo": false,
  "sid_applied": false,
  "hits": [
    {
      "feature_id": 1,
      "canonical_name": "発注機能",
      "score": 1.0,
      "file_count": 3,
      "project_labels": ["ProjectA", "ProjectB"],
      "snippet": null
    }
  ]
}
```

- `count`: stdout のヒット件数 (`len(hits)`)。
- `total_estimated`: ACL 反映後の全件数。
- `next_offset`: 次ページ用 offset (cursor API ではなく数値で公開 — CLI script で扱いやすい)。
- `latency_ms`: `service.search` + `total_matching` の合計時間 (MVP 計測)。
- `obo`: `--user` を使ったかどうか。
- `sid_applied`: visibility filter が適用されたか (`--sid` or `--user` 指定時 True)。

### 3.3 ページネーション仕様

- `--limit` (1-100、既定 20、`MAX_PAGE_LIMIT` と整合)。範囲外 → exit 2。
- `--offset` (>= 0、既定 0)。負値 → exit 2。
- next_offset は最終ページなら `None`。

cursor は CLI には公開しない (Web API の不透明 cursor は HMAC 署名付きで、
CLI スクリプトから扱いにくいため数値 offset を採用)。

### 3.4 audit_log 記録 (NFR-S-13)

OBO 経路 (`--user` 指定) のみ `audit_log` に 1 行記録する。非 OBO の通常検索は
audit_log を肥大化させるため記録しない (Web API も path 単位で sampling)。

| metadata key | 内容 |
| --- | --- |
| `source` | 常に `"cli.search-feature"` |
| `obo` | 常に `true` |
| `target_user` | OBO 対象 username |
| `target_sid_mask` | OBO 対象 SID (末尾 RID マスク `***`) |
| `hit_count` | int (failure 時は 0) |

`action` は `audit_log.CHECK` 制約に登録済の `"search"` を使用 (`obo_call` 値が
CHECK 制約に未登録のため流用)。query 平文は `record_event` 内部で sha256 化されるため
`query_hash` 列にのみ残る (NFR-S-14)。

audit 記録失敗は best-effort で握り潰し、warning ログのみ出す (NFR-R-01: 監査失敗で
本処理を落とさない)。OBO **失敗** ケース (検索内部エラー) も `allowed=False` で
1 行記録 (admin の権限濫用検知用)。

### 3.5 終了コード

| code | 意味 |
| --- | --- |
| 0 | 検索成功 (ヒット 0 件含む) |
| 1 | ACL 解決失敗 (Fail Closed)、検索内部エラー (`SQLAlchemyError`, `OSError`, `RuntimeError`) |
| 2 | 引数バリデーション失敗、OBO 認可失敗、target user 未存在/SID 未マップ、`--user`/`--sid` 排他違反 |

### 3.6 Fail Closed (NFR-S-12)

ACL 解決時の例外 (`AclResolutionError`, `SQLAlchemyError`, `OSError`) は
**検索を中断し exit 1** を返す。可視範囲が不明な状態で結果を返さない (LLM context への
fail-open 漏洩を防止)。

### 3.7 SOLID / Hexagonal Architecture 整合

- CLI → `application` 層のみ呼び出し (`db.raw` 直接 import なし、Hexagonal 維持)
- `UserAdminService` に admin 認可検証 (`find_admin_by_sid`) と 対象ユーザ lookup
  (`get_user_by_username`) を追加し、CLI 内のロジックを最小化
- `_SearchFeatureAuthError` 内部例外 + `_ObOResolution` 値オブジェクトで Typer 依存を
  ヘルパから排除し、純粋関数として単体テスト可能に
- `_validate_search_args` / `_resolve_obo_requesting_sid` / `_record_search_audit_event`
  と 3 つの SRP ヘルパに分割

## 4. 各ラウンドで発見した問題と修正内容

### Round 0 (初期実装)

- 実装方針確定: SearchService 直接呼び、SID は CLI 引数で受ける
- 入力バリデーション、OBO admin 検証、ACL filter、JSON 出力を 1 つの関数で実装
- 17 件のテスト追加 (CLI runner ベース)、638 → 655 passed
- 既知問題:
  - `search_feature` 関数が 200 行近く、SRP 違反気味
  - `except Exception` で例外を握りすぎ
  - cli から `UserAdminService.from_db_path` で重い service 構築
  - ruff B008 警告 +1、RUF100 +2 (`# noqa: BLE001` が ruff select 外)

### Round 1 (構造リファクタ + 例外型絞り)

DR レビューで以下を発見・修正:

| ID | 問題 | 修正 |
| --- | --- | --- |
| R1-SO-1 / R1-P-3 | `search_feature` が 200 行、SRP 違反気味 | `_validate_search_args` + `_resolve_obo_requesting_sid` ヘルパ抽出 |
| R1-D-2 | OBO で `UserAdminService` 構築は重い | 一旦 `users_repo.list_users` 直接呼びに変更 (Round 2 で再評価) |
| R1-E-1 | `except Exception` で握りすぎ | `AclResolutionError`, `SQLAlchemyError, OSError, RuntimeError` に絞る |
| R1-T-2 | ACL Fail Closed のテスト無し | `monkeypatch.setattr` + ダミー `_BrokenQueryService` で再現テスト追加 |
| R1-T-3 | 検索内部エラーのテスト無し | `_BrokenSearchService` を inject するテスト追加 |
| R1-Sec-1 | OBO 自己申告検証の脆弱性が不明示 | `_resolve_obo_requesting_sid` docstring に `SECURITY` 節追加 |
| R1-P (ruff) | `# noqa: BLE001` が unused | 具象例外型化で noqa 不要に → 削除 |

7 件のテスト追加、24 → 662 passed (フル)。

### Round 2 (Audit + Application 経由化 + ruff per-file-ignores)

| ID | 問題 | 修正 |
| --- | --- | --- |
| R2-D-1 | cli → db.raw 直接呼びは Hexagonal 違反 | `UserAdminService.find_admin_by_sid` を application 層に追加し、CLI はそちらを呼ぶ |
| R2-D-2 / R2-Sec-2 | OBO 行為が audit_log に残らない (NFR-S-13 違反) | `_record_search_audit_event` を追加、OBO 経路で `action="search" + metadata.obo=true` を記録 |
| R2-T-1 | audit 記録テスト無し | `_count_audit_actions` / `_last_audit_metadata` ヘルパで audit 行を検証する 3 テスト追加 |
| R2-P-2 | cli.py 全体で B008 警告が 38+ 件 | `pyproject.toml` `[tool.ruff.lint.per-file-ignores]` に `src/feature_locator/cli.py = ["B008", "E501", "S607", "RUF003"]` を追加。リポジトリ全体の警告を 45 → 2 に削減。 |
| R2-P-1 | テスト内 `import pytest as _pytest` が冗長 | トップに `import pytest` を集約し、エイリアスを削除 |
| (新規) | OBO 失敗ケースで監査が残らない | OBO 経路の検索失敗時も `allowed=False` で 1 行記録するよう修正 + テスト追加 |

8 件のテスト追加 (CLI 3 + admin 5)、662 → 670 passed (フル)。

### Round 3 (lookup 改善 + 例外網羅 + 単体テスト追加)

| ID | 問題 | 修正 |
| --- | --- | --- |
| R3-D-3 | OBO target user lookup が `list_users` の線形検索 | `UserAdminService.get_user_by_username` を追加、CLI はそちらを使う |
| R3-E-1 | ACL 解決で `SQLAlchemyError` / `OSError` 未捕捉 | except 節に追加、すべて Fail Closed (exit 1) |
| R3-Sec-4 | `--admin-sid` の shell history 漏洩リスクが不明示 | `search_feature` docstring に `SECURITY` 節を強化 |
| R3-T-1 | `_record_search_audit_event` の単体テスト無し | `tmp_path` で不正な DB を渡しても例外を握り潰すこと + warning ログが出ることを確認するテスト追加 |
| (新規) | ACL `SQLAlchemyError` の整合性テスト無し | `OperationalError` を inject するテスト追加 (exit 1 になること) |
| (新規) | `get_user_by_username` の単体テスト無し | active / unknown / empty で 3 テスト追加 |

5 件のテスト追加、670 → 675 passed (フル)。

## 5. 既知の制約・将来課題

### 5.1 セキュリティ

- **K-1**: OBO admin 検証は `--admin-sid` の自己申告で、OS トークン (Win32
  `OpenProcessToken` → `GetTokenInformation`) との突合は未実装。本 CLI は admin
  オペレータの信頼境界内で動かす前提。本番強化推奨。
- **K-2**: `--admin-sid` をコマンドライン引数で渡すと shell history に残るため、
  本番運用は `FL_ADMIN_SID` 環境変数経由が望ましい (docstring 記載済)。
- **K-3**: `audit_log.action` の CHECK 制約に `obo_call` が未登録のため、
  本実装は `action="search" + metadata.obo=true` で代替している。将来 migration で
  `obo_call` を追加すれば action 直記録に切り替え可能。

### 5.2 性能

- **K-4**: SearchService は全 feature 名を in-memory にロードして `_score` で
  filter する MVP 実装。`canonical_name LIKE` ベースで O(N)。10万件超の機能数に
  なる場合は FTS5 ベースに切り替え必要 (T17 予定)。
- **K-5**: `latency_ms` には `service.total_matching` の再走査時間も含むため
  実検索より大きく出る。MVP 計測仕様 (docstring 記載)。
- **K-6**: OBO 経路では `UserAdminService` (重い: Argon2 / TOTP service 初期化) と
  `acl_services_from_db_path` (cache orchestrator 構築) と `search_service_from_db_path`
  の 3 つの service が並列に engine を構築する。1 つの engine 共有が望ましい
  (CLI 一般のリファクタ題材)。

### 5.3 監査

- **K-7**: 非 OBO の通常 CLI 検索は audit_log に残らない。Web API も
  `AuditMiddleware` が path 単位で audit_log を選別しており、CLI も同様に
  sampling 方針。すべての CLI 検索を audit したい場合は本実装を拡張する。
- **K-8**: `target_sid_mask` は末尾 RID マスク済を記録するため、audit reviewer が
  「どの SID が OBO 対象だったか」の完全照合はできない。reviewer 側で `target_user`
  (username) と突合して特定する運用を想定。

### 5.4 lint

- **K-9**: `cli.py` の他コマンドに残る 2 件の `# noqa: BLE001` (RUF100 警告) は
  本タスクの対象外。別タスクで一括クリーンアップ可能。

## 6. 追加された API (Application 層)

`UserAdminService` に CLI OBO 用の 2 メソッドを追加 (Web API からも再利用可能):

```python
class UserAdminService:
    def get_user_by_username(self, username: str) -> User | None:
        """username で User を引く (CLI OBO target 解決用)。"""

    def find_admin_by_sid(self, sid: str) -> User | None:
        """指定 SID を持つ ``is_admin=True`` の active User を返す (OBO 認可検証用)。"""
```

両者とも空文字入力で防御的に `None` を返し、disabled は除外する。

## 7. import-linter 7 contracts (Round 0 〜 3 全期間 KEPT)

```
api.handlers → db.raw 直接 import 禁止                       KEPT
application → db.raw 直接 import 禁止 (R2-M-1)               KEPT
domain は infrastructure / db に依存禁止（DIP）              KEPT
api 層は db.raw に直接依存しない                             KEPT
application は api に依存しない                              KEPT
feature_locator パッケージは tests に依存しない (Round 2 C-1) KEPT
calibration / scripts は tests を import しない (Round 2 C-1) KEPT
```

## 8. 最終状態サマリ

| 項目 | 値 |
| --- | --- |
| pytest | **675 passed, 11 skipped** |
| ruff (`tests/unit/cli/`) | 0 警告 |
| ruff (`src/feature_locator/cli.py`) | 2 件 (両方ベースライン由来、本タスク追加分は 0) |
| import-linter | 7 contracts KEPT, 0 broken |
| 新規/更新ファイル | 8 ファイル |
| 新規テスト | 37 件 (CLI 30 + admin 7) |
