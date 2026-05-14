# 機能設計書: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント ID | FD-001 |
| バージョン | **0.4 (v1.0 連動更新)** |
| 作成日 | 2026-05-14 |
| 最終更新 | 2026-05-14 (要件 v1.0 連動: FR-33 AI 自動発見化、FR-35 新規、Q-16 解決、NFR-O-05 (1) 改訂をクロスリファレンス) |
| 出典 | `01_requirements.md` **v1.0**（v0.8 step-up MFA / v0.9 AC-46 / v1.0 FR-33 改訂 + FR-35 新規）/ `04_architecture.md` v0.3 |
| ステータス | DR Iter2 反映済（Critical step-up MFA + Major 7 + Minor 5）|
| スコープ | バックエンド中心（UI ワイヤフレームは Stitch に委譲） |
| 次フェーズ | `03_api_design.md`（OpenAPI 仕様）、UI 設計（Stitch 出力反映） |

## 改訂履歴

| Ver | 日付 | 主な変更 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版（要件 v0.6 + アーキ v0.3 を機能設計に落とす）。UI ワイヤは別系統。バックエンドのモジュール構成・クラス図・DDL・アルゴリズム・データフロー・Port 仕様・画面遷移シーケンス・設定値・audit_log キュー・コールドスタート対策を網羅。 |
| 0.2 | 2026-05-14 | DR Iter1 指摘（Critical 5 + Major 8 + Minor 5 + 要件カバレッジ補強 7）を全件反映。**Critical**: ①DDL 宣言順を依存逆順に並び替え (folders→files→features→ACL→FTS→集計→users→audit)、②部分 INDEX に対応するクエリ例を §4 に明示、③`raw_fts` の AFTER INSERT/DELETE/UPDATE トリガを §3.2 に追加、④`file_groups.representative_file_id NULL` 化＋二段手順を §3.3 と §4.6 に明記、⑤`/similar-features` の `visible_files`/`visible_features` 利用とサイドチャネル検証を §5.2 / §11.5 に追加。**Major**: ①StorageBackend に `open_read_stream`、`staging.py` クラス図と staging 戦略を §2/§4 に追加、②接続毎 PRAGMA を §3.5 に明示、③F1≥0.7 gold-set 運用を §11、④編集距離は bk-tree 採用 (§4.2)、⑤audit `last_row_hash` の in-memory キャッシュ + anchor 用 RO 接続分離 (§7.2)、⑥thundering herd ベンチ手順 (§11.6)、⑦§1.2 を表形式分離+NTFS ACL 表追加、⑧`certificate_pinning:false` 起動拒否 (§9.7)。**Minor**: HMAC 鍵 DPAPI 保管 / `FOLDER_KIND_PRIOR` 外出し / 画面数注記 / 障害注入フィクスチャ名 / `access_denied` 統一。**要件カバレッジ補強**: FR-20 drift 検知 / FR-28 copy_event 3 形式 / FR-30 /feature-projects / NFR-S-16 FTS5 物理隔離 / NFR-S-24/25 Read-Only lint / NFR-R-09 staging / ADR-015 snapshot 非採用を §4/§5/§9/§11 にクロスリファレンス。 |
| **0.4** | **2026-05-14** | **要件 v1.0 連動更新（surgical）**: §1 出典を v1.0 に更新 / §4.3 分類器の「監査」記述に FR-35 AI 自動発見ジョブの注記を追加 / §9.6 `classifier.business_layer_store` 欄に「FR-35 AI 自動発見ジョブにより管理者承認で書込（step-up MFA 必須）」を追記 / アルゴリズム本体・DDL・受入条件には影響なし（業務固有層のロード経路は不変、書込トリガのみ AI 自動発見に切替）。 |
| **0.3** | **2026-05-14** | **DR Iter2 指摘（Critical 1 / Major 7 / Minor 5）を全件反映。** **Critical (step-up MFA / FR-34 / NFR-S-26 / AC-45・AC-46 反映)**: 要件 v0.8/v0.9 で追加された step-up MFA が機能設計に完全欠落していた点を全章で解消。①AuthN ミドルウェアに `step_up_required(action)` 追加（§2.3）、②AdminApplication に step-up 検証を前段配置 + 新規 `StepUpService` を `domain/services/` に追加（§2.4 / §2.5）、③`sessions` テーブルに `last_totp_at` / `step_up_verified_at` を追加（§3.5）、④管理者ユーザ管理シーケンスに step-up モーダル経路を追加（§6.5）、⑤`auth.step_up_ttl_seconds=300` と `auth.step_up_required_actions`（監査閲覧含む拡張 5 アクション）を §9.2 に外出し、⑥`step_up_mfa_required` を ERROR_MAP に追加（§10.2）、⑦step-up 専用テスト 8 件を §11 に追加（50→58 ケース）。**Major (7 件)**: M1 `files` に `body TEXT` 列を初期 DDL から導入し `raw_fts_after_update_content` トリガの前方依存を解消（§3.1）/ M2 bk-tree 30 秒の根拠を定量化（ノード追加 O(log N)・最悪 O(N)、N=10 万シード分布、§11.6 合格基準を §4.2）/ M3 `AccessControlledRepository` に `has_feature_access` / `get_visible_feature_ids` を明記し SQL クエリ例を §3.2 / §2.5 に追加 / M4 `asyncio.Semaphore(8)` と sync/async mix の整理（`asyncio.to_thread` 明記 + 8 並列 × 25ms = 200ms 試算、§8.2）/ M5 AuditWriter の単一性をファイルロック `state/audit/writer.lock` で物理担保 + stale lock cleanup（§7.2）/ M6 dummy delay の実装パターン明記（p50 基準 50ms 固定遅延、rdtsc 計測、3 母集団 × 100 サンプル × p95 ≤ 50ms、§10.3）/ M7 `PostConditionValidator` クラス図 + cache key + NFC 正規化を §2 に追加。**Minor (5 件)**: §1.1 出典を v0.9 に更新 / §3.5 `step_up_verified_at` 確認 / §3.6 `audit_log.action` に CHECK 制約 / 付録 B を §11.7.1 への相互参照に縮退（DRY）/ §0 目次に §4.7 / §4.8 / §4.9 アンカーを追加。 |

---

## 0. 目次

1. [概要とスコープ](#1-概要とスコープ)
2. [モジュール構成とクラス図](#2-モジュール構成とクラス図)
3. [スキーマ DDL](#3-スキーマ-ddl)（順序: コアデータ → ACL → 全文検索 → 集計 → 認証 → 監査 → マイグレーション/PRAGMA）
4. [アルゴリズム詳細](#4-アルゴリズム詳細)
   - 4.1 [ACL Hybrid 同期 + drift](#41-acl-hybrid-同期-push-on-scan--pull-verify)
   - 4.2 [編集距離計算 + bk-tree (FD-M4 / FD2-M2)](#42-編集距離計算--file_group-事前計算bk-tree-採用--fd-m4--fd-c4)
   - 4.3 [分類器](#43-分類器-5-カテゴリ--辞書バージョニング)
   - 4.4 [ランキング](#44-ランキング-tf-idf--recency--folder_kind--project_relevance)
   - 4.5 [共起事前計算](#45-共起事前計算-feature_cooccurrence)
   - 4.6 [代表ファイル選定](#46-代表ファイル選定)
   - 4.7 [staging 戦略](#47-staging-戦略fd-m1--nfr-r-09)
   - 4.8 [/feature-projects](#48-feature-projects-アルゴリズムfr-30--要件カバレッジ補強)
   - 4.9 [copy_event](#49-copy_event-アルゴリズムfr-28--要件カバレッジ補強)
   - **4.10 [step-up MFA 検証（FR-34 / NFR-S-26 / AC-45 / AC-46）](#410-step-up-mfa-検証fr-34--nfr-s-26--ac-45--ac-46--fd2-c1)**
5. [データフロー詳細](#5-データフロー詳細)
6. [画面遷移シーケンス（5 画面 + サブ画面）](#6-画面遷移シーケンス5-画面--サブ画面)
7. [audit_log 非同期キュー設計](#7-audit_log-非同期キュー設計)
8. [ACL コールドスタート対策（thundering herd 回避）](#8-acl-コールドスタート対策thundering-herd-回避)
9. [設定値詳細 (`config/default.yaml`)](#9-設定値詳細-configdefaultyaml)
10. [エラーハンドリング戦略](#10-エラーハンドリング戦略)
11. [テスト戦略](#11-テスト戦略)（11.3.1 F1 gold-set / 11.5.1 サイドチャネル / 11.6.1 thundering herd / 11.7 アーキ契約 lint）
12. [次フェーズ引き継ぎ](#12-次フェーズ引き継ぎ)

---

## 1. 概要とスコープ

### 1.1 本書の位置づけ

- **入力**: 要件 **v0.9**（FR-01〜34 / NFR-S/R/P/M/C/O/Q、step-up MFA = FR-34 / NFR-S-26 / AC-45 / AC-46 を含む）+ アーキ v0.3（C4 / Hexagonal 3 ポート + 3 抽象 / ACL Authority）
- **出力**: 実装着手可能な粒度の機能設計（クラス名・メソッドシグネチャ・SQL DDL・アルゴリズム擬似コード・データフロー）
- **読み手**: 実装担当・レビュー担当・QA
- **非スコープ**: UI ワイヤフレーム（Stitch に委譲）、OpenAPI 仕様（`03_api_design.md` に委譲）、デプロイ手順（運用設計書）

### 1.2 設計の核（再掲）

| 原則 | 反映ポイント |
|---|---|
| ACL Authority 単一責務 | `AccessControlledRepository` 経由のみで DB アクセス。§2.4 / §6.7 |
| Defense in Depth | API ミドルウェア / Repository / DB / OS の 4 層 |
| Hexagonal（限定的） | 3 Port（Storage / Search / LLM）+ 3 補助 Port（Clock / Random / FileSystem）+ 3 Windows 固定具象（NtfsAcl / Wfp / DPAPI） |
| Fail Closed | ACL 系障害は 503、SID 未マップは 403 |
| **FTS5 物理隔離方式 (NFR-S-16)** | `raw_fts` 仮想テーブルは `state/index.db` 単一ファイル内に配置し、`feature-locator-svc` の **F (排他)** 権限で OS レベル隔離。一般ユーザ・他サービスの読み取りは NTFS ACL で物理拒否。§3.2 トリガで `files` と同期、§9.3 `acl.pragma_settings` で設定固定 |
| **Read-Only Source (ADR-011)** | `scan.target_roots[].path` はサービスアカウントに **R only** を付与し、Scanner も `open_read_stream` 経由でのみ読み出す。書込メソッド（write_bytes / delete 等）は `StorageBackend` Port から **物理的に除外**（§2.7.1 / §11 import-linter 契約） |
| サイドチャネル抑制 | 応答時間 50ms、ボディサイズ 1KB、ファセット件数も可視集合限定 |

#### 1.2.1 NTFS ACL 付与方針（運用設計と機能設計の橋渡し）

| パス | feature-locator-svc | SYSTEM | Administrators | 一般ユーザ |
|---|---|---|---|---|
| `state/index.db`（`raw_fts` 含む） | F (排他) | F | F | - |
| `state/audit/*` | F | F | F | - |
| `state/dict/business.dpapi` | F | F | F | - |
| `raw/converted/` | F | F | F | - |
| `wiki/` | F (Renderer のみ書込) | F | F | - |
| UNC `scan.target_roots[].path` | **R only**（書込権限なし） | - | - | 既存設定踏襲（変更しない） |
| `staging/` (Office 系一時 copy) | F | F | F | - |

- `feature-locator-svc` のサービスアカウント SID は `acl.svc_account_sid` で設定値化（§9.3）。
- 一般ユーザは `state/` 配下に到達不可。これにより FTS5 索引（本文を含む）への OS レベル横取りを物理的に防ぐ（NFR-S-16）。
- UNC `target_roots` への **書込権限を保持しないこと** を起動時に検証（権限を持っていたら警告ログ + 起動継続、ただし `egress.enforcement=strict` 同様に本番では拒否設定可能）。
- 本表は運用設計書のセットアップ手順と一致させ、変更時は両ドキュメント同時改版。

### 1.3 用語の機能設計層での確定

| 用語 | 機能設計上の定義 |
|---|---|
| **可視 Bitmap** | `Roaring Bitmap` 型 (`pyroaring.BitMap`)、要素は `file_id : int32` |
| **OBO トークン** | Codex CLI 等から渡される `Authorization: OBO <session_token>`、Repository に渡る前に `user_sid` へ解決 |
| **file_group_id** | 編集距離 ≤ 3 + 先頭 2 文字一致で同一視されたファイル群の代表 ID |
| **classifier_category** | `0=other / 1=requirements / 2=design / 3=implementation / 4=test`（INT 固定） |
| **acl_invalidation_queue** | Scanner が ACL 変更検知時に enqueue、API が 5 秒間隔でポーリング |
| **audit_writer_queue** | API ハンドラ → audit writer タスク間の in-process キュー（§7） |

---

## 2. モジュール構成とクラス図

### 2.1 パッケージツリー（実装単位の確定）

```
src/feature_locator/
├── api/                                # ② インターフェース
│   ├── handlers/
│   │   ├── auth.py                     # login/logout
│   │   ├── search.py                   # /search-feature, /similar-features
│   │   ├── impact.py                   # /impact-analysis, /feature-projects
│   │   ├── folder.py                   # /folder-profile, /evidence
│   │   ├── ask.py                      # /ask (external/embedded)
│   │   ├── admin.py                    # /admin/*
│   │   ├── copy_event.py               # /copy-event
│   │   └── health.py                   # /health
│   ├── middleware/
│   │   ├── authn.py                    # Session + CSRF
│   │   ├── authz.py                    # OBO resolve → user_sid
│   │   ├── audit.py                    # audit_writer_queue.enqueue
│   │   └── egress_guard.py             # アプリ層 egress 二重防御
│   └── schemas/                        # pydantic レスポンスモデル
├── application/                        # ③ アプリケーション層 (DI ハブ)
│   ├── search/search_app.py
│   ├── impact/impact_app.py
│   ├── ask/ask_app.py
│   ├── admin/admin_app.py
│   └── di.py                           # コンテナ。Port ↔ Adapter の wire-up
├── domain/                             # ④ ドメイン (OS 非依存)
│   ├── repositories/
│   │   └── access_controlled_repo.py   # ACL Authority 唯一の DB ゲート
│   ├── services/
│   │   ├── ranking.py
│   │   ├── classifier.py
│   │   ├── representative_file.py
│   │   ├── facet_aggregator.py
│   │   └── cooccurrence.py
│   ├── ports/                          # ⑤ Ports
│   │   ├── storage_backend.py
│   │   ├── search_engine.py
│   │   ├── llm_adapter.py
│   │   ├── clock.py
│   │   ├── random_source.py
│   │   └── file_system.py
│   └── models/                         # 不変ドメインモデル (frozen dataclass)
├── infrastructure/                     # ⑥ Adapters + Windows 固定具象
│   ├── storage/
│   │   ├── local_fs_backend.py
│   │   └── unc_backend.py
│   ├── search/fts5_lexical_engine.py
│   ├── llm/azure_openai_adapter.py
│   ├── acl/ntfs_acl_provider.py        # ★Windows 固定具象
│   ├── egress/wfp_egress_policy.py     # ★Windows 固定具象
│   ├── credential/dpapi_credential.py  # ★Windows 固定具象
│   └── clock/system_clock.py           # Clock Port 実装
├── db/
│   ├── raw/                            # 生 SQL (API から直接 import 禁止)
│   │   ├── connection.py
│   │   ├── migrations/                 # Alembic
│   │   └── statements.py
│   └── repositories/                   # Domain Repository の DB 実装
├── scanner/                            # Scanner Worker (独立プロセス)
│   ├── crawler.py
│   ├── staging.py
│   ├── differ.py
│   ├── converter.py
│   ├── extractor.py
│   ├── classifier_runner.py
│   ├── acl_sync.py
│   └── precompute/
│       ├── cooccurrence.py
│       └── file_groups.py
├── wiki/
│   ├── feature_page.py
│   ├── folder_page.py
│   └── index_page.py
├── audit/
│   ├── queue.py                        # in-process キュー
│   └── writer.py                       # 100ms ごとに drain & hash chain
├── cli.py
├── config.py
└── logging_setup.py
```

### 2.2 API ハンドラ層クラス図

```mermaid
classDiagram
  class SearchHandler {
    +search_app: SearchApplication
    +get_search_feature(req: SearchRequest) SearchResponse
    +get_similar_features(req: SimilarRequest) SimilarResponse
  }
  class ImpactHandler {
    +impact_app: ImpactApplication
    +get_impact_analysis(req: ImpactRequest) ImpactResponse
    +get_feature_projects(req: ProjectsRequest) ProjectsResponse
  }
  class FolderHandler {
    +search_app: SearchApplication
    +get_folder_profile(req: FolderRequest) FolderResponse
    +get_evidence(req: EvidenceRequest) EvidenceResponse
  }
  class AskHandler {
    +ask_app: AskApplication
    +post_ask(req: AskRequest) AskResponse
  }
  class AdminHandler {
    +admin_app: AdminApplication
    +list_users() UserListResponse
    +create_user(req: CreateUserRequest) UserResponse
    +get_audit_log(cursor: str) AuditLogResponse
  }
  class CopyEventHandler {
    +post_copy_event(req: CopyEventRequest) None
  }
  class HealthHandler {
    +get_health() HealthResponse
  }
  SearchHandler --> SearchApplication
  ImpactHandler --> ImpactApplication
  AskHandler --> AskApplication
  AdminHandler --> AdminApplication
```

### 2.3 ミドルウェア層クラス図

```mermaid
classDiagram
  class AuthNMiddleware {
    +session_repo: SessionRepository
    +csrf_validator: CsrfValidator
    +step_up_service: StepUpService
    +__call__(req, call_next) Response
    -validate_session(cookie: str) Session
    -enforce_csrf(req) None
    +step_up_required(action: str, ctx: UserContext) bool
  }
  class AuthZMiddleware {
    +obo_resolver: OboTokenResolver
    +__call__(req, call_next) Response
    -resolve_user_sid(req) UserContext
  }
  class AuditMiddleware {
    +audit_queue: AuditWriterQueue
    +__call__(req, call_next) Response
    -enqueue_event(ctx: UserContext, req, res) None
  }
  class EgressGuardMiddleware {
    +allowed_fqdns: list~str~
    +__call__(req, call_next) Response
  }
  AuthNMiddleware ..> SessionRepository
  AuthNMiddleware ..> StepUpService
  AuthZMiddleware ..> OboTokenResolver
  AuditMiddleware ..> AuditWriterQueue
```

**`step_up_required(action, ctx)` 仕様（FD2-C1 / FR-34 / NFR-S-26）**:
- 引数 `action` が `auth.step_up_required_actions`（§9.2）に含まれ、かつ呼出元が **管理者ロール**（`ctx.is_admin == true`）の場合のみ、`StepUpService.verify_grace(ctx.user_id, clock.now())` を評価する。
- `verify_grace` が `False` を返したら、AuthN ミドルウェアは **後続ハンドラへ進めず** `401 step_up_mfa_required` を返却（§10.2）。
- `True` のときはハンドラに進み、AdminApplication 側で再度 `StepUpService.verify_grace` を呼んで二重チェック（middleware bypass を許容しない、Defense in Depth）。
- 戻り値 `bool` は「step-up が必要 (=未充足) なら True」。命名規約: True 時にハンドラ側で 401 早期 return。

### 2.4 Application 層（DI ハブ）クラス図

Application 層は **具象 (NtfsAclProvider / WfpEgressPolicy / DpapiCredentialProvider) を生成し、結果のみを Repository に inject する**（v0.3 DIP 修正）。

```mermaid
classDiagram
  class SearchApplication {
    -repo: AccessControlledRepository
    -acl_provider: NtfsAclProvider
    -ranking: RankingService
    -rep_selector: RepresentativeFileSelector
    -facet: FacetAggregator
    +search(query: str, ctx: UserContext, opts: SearchOptions) SearchResult
    +similar(feature_id: int, ctx: UserContext) SimilarResult
  }
  class ImpactApplication {
    -repo: AccessControlledRepository
    -acl_provider: NtfsAclProvider
    -classifier: FileClassifier
    +impact(feature_id: int, ctx: UserContext) ImpactResult
    +projects(feature_id: int, ctx: UserContext) ProjectsResult
  }
  class AskApplication {
    -repo: AccessControlledRepository
    -llm: LLMAdapter
    -egress: WfpEgressPolicy
    -validator: PostConditionValidator
    +ask(question: str, ctx: UserContext, mode: Literal) AskResult
  }
  class AdminApplication {
    -user_repo: UserRepository
    -audit_repo: AuditRepository
    -acl_warm: AclWarmupJob
    -step_up: StepUpService
    -clock: Clock
    +create_user(sid: str, ctx: UserContext, ...) User
    +disable_user(user_id: int, ctx: UserContext) None
    +reset_totp(user_id: int, ctx: UserContext) None
    +read_audit(cursor: str, ctx: UserContext) AuditPage
    +edit_business_dict(payload, ctx: UserContext) None
    -ensure_step_up(action: str, ctx: UserContext) None
  }
  SearchApplication --> AccessControlledRepository
  SearchApplication --> RankingService
  ImpactApplication --> AccessControlledRepository
  AskApplication --> LLMAdapter
  AskApplication --> PostConditionValidator
  AdminApplication --> StepUpService
```

**AdminApplication.ensure_step_up(action, ctx) の責務（FD2-C1）**:
- 各管理操作メソッド（`create_user` / `disable_user` / `reset_totp` / `read_audit` / `edit_business_dict`）の **冒頭で必ず呼出**。
- `auth.step_up_required_actions` に含まれる action のみ TTL チェック。含まれない `action` は no-op。
- TTL 未充足時は `StepUpRequired` 例外を送出 → §10.2 ERROR_MAP で `401 step_up_mfa_required` に変換。
- AuthN ミドルウェア側の事前チェック（§2.3）と二重で評価（middleware bypass 防御）。
- 操作実行成功後の audit_log にも `step_up_verified_at` を含めて記録（NFR-S-13 hash chain）。

### 2.4.1 StepUpService クラス図（FD2-C1 新規 / FR-34 / NFR-S-26 / AC-45 / AC-46）

```mermaid
classDiagram
  class StepUpService {
    -audit_reader: AuditReader
    -clock: Clock
    -ttl_seconds: int
    -required_actions: set~str~
    +verify_grace(user_id: int, now: float) bool
    +record_totp_verification(user_id: int, ts: float) None
    +is_required_action(action: str) bool
    -fetch_last_totp_at(user_id: int) float
  }
  class AuditReader {
    +fetch_last_action_ts(user_id: int, action: str) float
  }
  StepUpService ..> Clock
  StepUpService ..> AuditReader
  StepUpService ..> SessionRepository : updates last_totp_at
```

`domain/services/step_up_service.py` 配置:

```python
# src/feature_locator/domain/services/step_up_service.py
from dataclasses import dataclass

class StepUpRequired(Exception):
    """TTL 超過時に AdminApplication.ensure_step_up が送出。"""

@dataclass(frozen=True)
class StepUpResult:
    granted: bool
    remaining_seconds: float
    last_totp_at: float | None

class StepUpService:
    def __init__(self, audit_reader, session_repo, clock,
                 ttl_seconds: int, required_actions: set[str]):
        self._audit  = audit_reader
        self._sess   = session_repo
        self._clock  = clock
        self._ttl    = ttl_seconds          # auth.step_up_ttl_seconds (300)
        self._req    = required_actions     # auth.step_up_required_actions

    def is_required_action(self, action: str) -> bool:
        return action in self._req

    def verify_grace(self, user_id: int, now: float) -> bool:
        """直近の TOTP 入力時刻から ttl 以内なら True（grace 内）。
        AC-46 ポジティブパス: rolling 更新を行わず、最初の TOTP 入力時刻から固定 TTL を維持する。
        """
        last_totp_at = self._fetch_last_totp_at(user_id)
        if last_totp_at is None:
            return False
        return (now - last_totp_at) <= self._ttl

    def record_totp_verification(self, user_id: int, ts: float) -> None:
        """TOTP 再入力成功時に呼ぶ。audit_log と sessions.last_totp_at の両方を更新。"""
        # (1) audit_log への記録（hash chain 経由、§7）
        self._audit.enqueue(action='totp_verified', user_id=user_id, ts=ts, allowed=True)
        # (2) sessions.last_totp_at / step_up_verified_at 更新（§3.5）
        self._sess.update_step_up(user_id=user_id, last_totp_at=ts, step_up_verified_at=ts)

    def _fetch_last_totp_at(self, user_id: int) -> float | None:
        # 高速パス: sessions.last_totp_at (1 行)
        v = self._sess.get_last_totp_at(user_id)
        if v is not None:
            return v
        # フォールバック: audit_log から最新 totp_verified を引く（initial bootstrap 用）
        return self._audit.fetch_last_action_ts(user_id, 'totp_verified')
```

- **TTL 評価式**: `(now - last_totp_at) <= 300` （境界 300.000 秒は **grace 内**、300.001 秒で要求）。AC-46 と整合。
- **rolling 禁止**: 操作実行時に `last_totp_at` を更新しない（機密性優先、NFR-S-26）。
- **3 回失敗ロックアウト**: TOTP 再入力 3 回失敗で `users.failed_login_count` インクリメント、`auth.lockout_threshold`（既定 5）到達で `users.status='locked'` + `audit_log.action='step_up_locked'` 記録。
- **Cancel 動作**: モーダル Cancel 時、`failed_login_count` 不変、`last_totp_at` 不変。元 dialog のみ閉じる（§6.5）。

### 2.5 Domain 層クラス図

```mermaid
classDiagram
  class AccessControlledRepository {
    -conn: SqliteConnection
    -clock: Clock
    +get_visible_file_ids(sid: str) RoaringBitmap
    +search_with_acl(query: str, visible: RoaringBitmap, opts) list~Hit~
    +get_cooccurrence(feature_id: int, visible: RoaringBitmap) list~CoEntry~
    +get_folder_profile(folder_id: int, visible: RoaringBitmap) FolderProfile
    +get_evidence(file_id: int, sid: str) Evidence
    +final_access_check(sid: str, file_ids: list~int~) list~int~
    +get_feature_acl(feature_id: int, sid: str) bool
    +has_feature_access(user_sid: str, feature_id: int) bool
    +get_visible_feature_ids(user_sid: str, visible_files: RoaringBitmap) Set~int~
  }
  class RankingService {
    -weights: RankingWeights
    +rank(hits: list~Hit~, ctx: RankingContext) list~RankedHit~
    -tfidf_score(hit, corpus_stats) float
    -recency_score(hit, now) float
    -folder_kind_score(hit) float
    -project_relevance_score(hit, query_intent) float
    -normalize(weights: dict) dict
  }
  class FileClassifier {
    -dictionary: ClassifierDictionary
    -dictionary_version: int
    +classify(file: File) Category
    +reclassify_stale(version_changed: bool) int
  }
  class RepresentativeFileSelector {
    -naming_rank: list~str~
    -w_recency: float
    -w_naming: float
    +select(group_files: list~File~, visible: RoaringBitmap) RepResult
    -score(file: File) float
    -tiebreak(files: list~File~) File
  }
  class FacetAggregator {
    +aggregate(hits: list~Hit~, facets: list~str~, visible: RoaringBitmap) FacetMap
  }
  class CooccurrenceCalculator {
    +precompute_pairs(features: list~Feature~, mentions: list~Mention~) list~CoPair~
    -score_pair(left, right, same_file_n, same_folder_n) float
  }
  AccessControlledRepository ..> Clock
  RankingService --> RankingWeights
  FileClassifier --> ClassifierDictionary
  RepresentativeFileSelector ..> Clock
```

#### 2.5.1 `has_feature_access` / `get_visible_feature_ids` の DDL 裏付け（FD2-M3）

`feature_acls`（§3.2）と `feature_mentions` × `files`（§3.3 / §3.1）の JOIN で実装。両メソッドとも `acl_cache` L2（§3.2）を介してクエリ毎に SQLite に当たることを避ける。

```sql
-- has_feature_access: 1 機能 × 1 SID の可否判定 (O(1) に近い)
SELECT 1
  FROM feature_acls fa
 WHERE fa.feature_id = :feature_id
   AND fa.sid = :user_sid
   AND fa.perm & 1 = 1               -- read ビット
 LIMIT 1;

-- get_visible_feature_ids: visible_files (RoaringBitmap) から到達可能な feature_id の集合
-- feature_acls (perm allow) ∩ feature_mentions の file_id が visible_files に含まれる
SELECT DISTINCT fa.feature_id
  FROM feature_acls fa
  JOIN feature_mentions fm USING (feature_id)
 WHERE fa.sid = :user_sid
   AND fa.perm & 1 = 1
   AND fm.file_id IN (SELECT value FROM json_each(:visible_files_json));
```

- 第二クエリは `visible_files` が大きい場合、`json_each` ではなく **temp table + INDEXED join** に切替（Python 側で `BitMap.to_array()` → temp table 投入）。閾値は `len(visible_files) > 1000` を目安。
- 戻り値の `Set[int]` は §5.2 `/similar-features` で `scope_features` として使われる（FD-C5）。
- L1 キャッシュキー: `(user_sid, hash(visible_files.serialize()))`、TTL 60 秒。

#### 2.5.2 PostConditionValidator クラス図（FD2-M7 / NFR-S-21）

LLM `embedded` モードの回答検証用。AskApplication.ask の post-condition チェックで呼出 (§5.3)。

```mermaid
classDiagram
  class PostConditionValidator {
    -clock: Clock
    -cache: TTLCache
    -cache_ttl_sec: int
    -alias_normalizer: AliasNormalizer
    +verify(answer_text: str, visible_features: Set~int~, visible_paths: Set~str~, visible_aliases: Set~str~) ValidationResult
    -extract_entities(text: str) ExtractedEntities
    -nfc_normalize(s: str) str
  }
  class ValidationResult {
    +ok: bool
    +violations: list~Violation~
    +cache_hit: bool
  }
  class PostConditionViolation {
    <<Exception>>
    +entity_type: str
    +entity_value: str
  }
  class AliasNormalizer {
    +normalize(s: str) str
  }
  PostConditionValidator ..> AliasNormalizer
  PostConditionValidator ..> Clock
```

**振る舞い**:
- **cache key**: `sha256(answer_text[:1000])`、TTL 60 秒（同一回答の再検証を避ける、レスポンス再送やリトライ計測時のオーバヘッド削減）。
- **alias 正規化**: `unicodedata.normalize('NFC', s)` → 全角/半角統一（`mojimoji.zen_to_han(s, kana=False, digit=True, ascii=True)`）→ `casefold()`。
- **抽出**: テキストから `[a-zA-Z0-9　-鿿_/.-]+` の最長一致トークンを取得し、可視集合との差集合を取る。
- **違反時挙動**: AC-05b.3 に従い、全体破棄 + 汎用エラー `500 answer_validation_failed` + **リトライ禁止**。`audit_log` に `action='answer_validation_failed'` を記録。
- **例外**: `PostConditionViolation`（`entity_type` ∈ `feature/path/alias`、`entity_value` はログのみで、レスポンス本体には載せない、NFR-S-14）。

### 2.6 Infrastructure 層クラス図

```mermaid
classDiagram
  class NtfsAclProvider {
    +get_security_descriptor(path: str) SecurityDescriptor
    +get_effective_rights(path: str, sid: str) Rights
    +lookup_account_sid(sid: str) AccountInfo
    +detect_sid_reuse(sid: str) bool
    +purge_bitmap_for_sid(sid: str) None
  }
  class WfpEgressPolicy {
    +preflight_check() PreflightResult
    +validate_destination(host: str, ip: str) bool
  }
  class DpapiCredentialProvider {
    +load_secret(name: str) bytes
    +store_secret(name: str, value: bytes) None
  }
  class Fts5LexicalEngine {
    +match(query: str, visible_bitmap: RoaringBitmap, limit: int) list~Hit~
    +index_document(file_id: int, content: str) None
    +simulate_failure(mode: str) None
  }
  class AzureOpenAIAdapter {
    -endpoint: str
    -api_key: str
    +complete(prompt: str, context: SearchSummary) str
    +simulate_failure(mode: str) None
  }
  class LocalFsBackend {
    +iter_files(root: str) Iterator~RemoteFile~
    +read_bytes(path: str) bytes
    +stat(path: str) FileStat
  }
  class UNCBackend {
    +iter_files(root: str) Iterator~RemoteFile~
    +read_bytes(path: str) bytes
    +stat(path: str) FileStat
    -circuit_breaker: CircuitBreaker
  }
  NtfsAclProvider ..|> AclProvider
  Fts5LexicalEngine ..|> SearchEngine
  AzureOpenAIAdapter ..|> LLMAdapter
  LocalFsBackend ..|> StorageBackend
  UNCBackend ..|> StorageBackend
```

#### 2.6.1 staging.py クラス図（NFR-R-09 / FD-M1）

```mermaid
classDiagram
  class StagingManager {
    -staging_root: Path
    -fs: FileSystem
    -clock: Clock
    +copy_to_staging(source_path: str, backend: StorageBackend) Path
    +cleanup(staged_path: Path) None
    +is_text_extension(ext: str) bool
    -ensure_staging_dir() None
    -atomic_copy(src_stream, dst: Path) None
  }
  class StorageBackend {
    <<Protocol>>
    +open_read_stream(path: str) BinaryIO
  }
  StagingManager ..> StorageBackend : open_read_stream
  StagingManager ..> FileSystem
```

**振る舞い**:
- `copy_to_staging(source_path, backend)`: backend が遠隔 (UNC 等) でかつ拡張子が Office 系 (`.xlsx/.docx/.pptx`) の場合のみ、`backend.open_read_stream(source_path)` をローカル `staging/<uuid>/<basename>` に流し込む（atomic_copy: tmp + os.replace）。テキスト系 (`.md/.txt/.csv`) は staging せず直接バイト読込。
- `cleanup(staged_path)`: 変換完了後に同期削除。バッチ中断時は起動時の `staging_orphan_sweeper` で 24 時間以上経過したものを掃除。
- staging 専用ディレクトリは §1.2.1 表に従い `F` 権限で隔離。

### 2.7 Port インターフェース定義（6 ポート）

#### 2.7.1 StorageBackend

```python
# src/feature_locator/domain/ports/storage_backend.py
from typing import Protocol, Iterator
from dataclasses import dataclass

@dataclass(frozen=True)
class RemoteFile:
    path: str            # 抽象パス (backend が解釈)
    size: int
    modified_at: float   # epoch
    sha256: str | None   # None なら未計算

@dataclass(frozen=True)
class FileStat:
    size: int
    modified_at: float

class StorageBackend(Protocol):
    """ファイル取得の責務のみ。ACL は AclProvider が担当 (NFR-C-06/08)。

    Read-Only contract (ADR-011 / NFR-S-24): 書込系メソッドは **意図的に未定義**。
    UNC target_roots はサービスアカウントに R only の NTFS 権限のみ付与されており、
    Backend 実装も読込みメソッドだけを公開する。これを import-linter + AST custom lint
    で静的検証する（§11.7）。
    """
    label: str           # target_root.label

    def iter_files(self, root: str) -> Iterator[RemoteFile]: ...
    def read_bytes(self, path: str) -> bytes: ...
    def open_read_stream(self, path: str) -> "BinaryIO": ...  # FD-M1: staging 用ストリーム
    def stat(self, path: str) -> FileStat: ...
    def is_reachable(self) -> bool: ...
    # テストフック (NFR-M-11)
    def simulate_failure(self, mode: str) -> None: ...
```

- `open_read_stream(path)`: バッファ済みストリーム (`BinaryIO`) を返す。Office 系の大きなファイルを `staging/` にローカルコピーする際、メモリ常駐させずに済む。
- `read_bytes(path)`: 小さなテキスト系のみで使用 (`scan.max_file_mb` 以下を想定)。
- 書込系（`write_bytes` / `delete` / `mkdir` 等）は **存在しない**。本契約に違反する実装が混入していないことを §11.7 の lint で検証。

#### 2.7.2 SearchEngine（ACL 注入点付き）

```python
# src/feature_locator/domain/ports/search_engine.py
from typing import Protocol
from pyroaring import BitMap

@dataclass(frozen=True)
class Hit:
    file_id: int
    feature_id: int | None
    score: float          # 検索エンジン素のスコア (BM25 等)
    snippet: str          # 300 文字以内に切詰済

class SearchEngine(Protocol):
    """ACL 注入点を抽象境界に持つ (NFR-C-07)。"""

    def match(
        self,
        query: str,
        visible_bitmap: BitMap,   # ★ACL 注入点。pre-filter or hybrid AND
        limit: int,
    ) -> list[Hit]: ...

    def index_document(self, file_id: int, content: str) -> None: ...
    def delete_document(self, file_id: int) -> None: ...
    def simulate_failure(self, mode: str) -> None: ...
```

#### 2.7.3 LLMAdapter

```python
# src/feature_locator/domain/ports/llm_adapter.py
from typing import Protocol

@dataclass(frozen=True)
class SearchSummary:
    feature_ids: list[int]
    file_ids: list[int]
    snippets: list[str]   # 既にユーザ可視で検証済

class LLMAdapter(Protocol):
    def complete(self, prompt: str, context: SearchSummary) -> str: ...
    def is_available(self) -> bool: ...
    def simulate_failure(self, mode: str) -> None: ...
```

#### 2.7.4 補助 Port: Clock / RandomSource / FileSystem

```python
# domain/ports/clock.py
class Clock(Protocol):
    def now(self) -> float: ...      # epoch
    def utcnow_iso(self) -> str: ...

# domain/ports/random_source.py
class RandomSource(Protocol):
    def token(self, n_bytes: int) -> str: ...     # cursor / session token
    def uniform(self, lo: float, hi: float) -> float: ...

# domain/ports/file_system.py
class FileSystem(Protocol):
    def atomic_write(self, path: str, data: bytes) -> None: ...   # tmp + os.replace
    def exists(self, path: str) -> bool: ...
    def listdir(self, path: str) -> list[str]: ...
```

これら 3 つは ADR-017 由来のテスト決定論性確保用。本番実装は `SystemClock` / `SecretsRandom` / `LocalFileSystem`、テストは `FakeClock` 等で差し替える。

### 2.8 ドメインモデル（不変 dataclass）

```python
# domain/models/file.py
from dataclasses import dataclass

@dataclass(frozen=True)
class File:
    file_id: int
    source_path: str
    converted_path: str | None
    folder_id: int
    sha256: str
    modified_at: float
    file_group_id: int | None
    classifier_category: int
    target_root_label: str

@dataclass(frozen=True)
class Feature:
    feature_id: int
    canonical_name: str
    classifier_version: int

@dataclass(frozen=True)
class UserContext:
    user_id: int
    sid: str
    is_admin: bool
    via_obo: bool
```

---

## 3. スキーマ DDL

すべて SQLite 3.40+ / FTS5 前提。タイムスタンプは UNIX epoch (INTEGER, ms 精度) 統一。文字列照合は `BINARY`（パス比較の安定性を確保）。

**FD-C1**: 本章の DDL 提示順は **FOREIGN KEY の依存関係に従い親テーブル → 子テーブル → 派生テーブルの順**で並べる（v0.1 の混在順では `file_acls → files` の前方参照になっていた）。Alembic の初期リビジョン (`migrations/0001_initial.py`) もこの順序で `op.create_table` を発行する。

DDL 適用順:
1. **§3.1 コアデータ**: `folders` → `files` → `features` → `feature_aliases`
2. **§3.2 ACL 系**: `file_acls` → `feature_acls` → `folder_acls` → `acl_sync_state` → `acl_cache` → `acl_invalidation_queue`
3. **§3.3 全文検索**: `feature_mentions` → `raw_fts` (FTS5) + 同期トリガ
4. **§3.4 集計・事前計算**: `feature_cooccurrence` → `file_groups` → `feature_similarity`
5. **§3.5 認証**: `users` → `sessions`
6. **§3.6 監査**: `audit_log` → `audit_meta_log`
7. **§3.7 マイグレーション戦略 + PRAGMA**

### 3.1 コアデータ（親テーブル: folders → files → features → feature_aliases）

```sql
-- folders
CREATE TABLE folders (
    folder_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_path      TEXT NOT NULL UNIQUE,
    target_root_label TEXT NOT NULL,                  -- FR-30 プロジェクト識別子
    folder_type      TEXT NOT NULL DEFAULT 'unknown', -- design/requirements/test/impl/other
    is_old_archive   INTEGER NOT NULL DEFAULT 0,
    last_scanned_at  INTEGER NOT NULL,
    representative_file_id INTEGER,                   -- 代表ファイル (FR-05)
    CHECK (folder_type IN ('design','requirements','test','impl','other','unknown'))
);
CREATE INDEX idx_folders_root ON folders(target_root_label);
CREATE INDEX idx_folders_archive ON folders(is_old_archive);

-- files
-- FD2-M1: body TEXT 列を初期 DDL から導入。raw_fts_after_update_content トリガが
--          SELECT body FROM files を参照する前方依存を解消（旧 v0.2 の Alembic 後段リビジョン依存を撤廃）。
--          Converter が Markdown 化済本文を直接 UPDATE で書き、raw_fts トリガが同期。
CREATE TABLE files (
    file_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_path      TEXT NOT NULL UNIQUE,
    converted_path   TEXT,
    folder_id        INTEGER NOT NULL,
    sha256           TEXT NOT NULL,
    size_bytes       INTEGER NOT NULL,
    modified_at      INTEGER NOT NULL,
    indexed_at       INTEGER NOT NULL,
    file_group_id    INTEGER,                         -- FR-27 事前計算済 group ID
    classifier_category INTEGER NOT NULL DEFAULT 0,   -- 0=other,1=req,2=design,3=impl,4=test
    classifier_version INTEGER NOT NULL DEFAULT 1,
    conversion_status TEXT NOT NULL DEFAULT 'pending',-- pending/ok/error/skipped
    target_root_label TEXT NOT NULL,
    body             TEXT,                            -- FD2-M1: Markdown 化済本文（raw_fts と同期）
    FOREIGN KEY (folder_id) REFERENCES folders(folder_id),
    CHECK (conversion_status IN ('pending','ok','error','skipped'))
);
CREATE INDEX idx_files_sha256 ON files(sha256);
CREATE INDEX idx_files_modified ON files(modified_at);
CREATE INDEX idx_files_group ON files(file_group_id);
CREATE INDEX idx_files_root ON files(target_root_label);
CREATE INDEX idx_files_category ON files(classifier_category);

-- features
CREATE TABLE features (
    feature_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name   TEXT NOT NULL UNIQUE,
    first_seen_at    INTEGER NOT NULL,
    last_seen_at     INTEGER NOT NULL,
    mention_count    INTEGER NOT NULL DEFAULT 0,
    classifier_version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_features_canonical ON features(canonical_name);

-- feature_aliases
CREATE TABLE feature_aliases (
    alias_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    feature_id       INTEGER NOT NULL,
    alias            TEXT NOT NULL,
    alias_normalized TEXT NOT NULL,                   -- Unicode 正規化 (NFKC)
    confidence       REAL NOT NULL DEFAULT 1.0,
    FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE,
    UNIQUE (feature_id, alias_normalized)
);
CREATE INDEX idx_aliases_norm ON feature_aliases(alias_normalized);
```

### 3.2 ACL 系（file_acls / feature_acls / folder_acls / acl_sync_state / acl_cache / acl_invalidation_queue）

```sql
-- file_acls: NTFS Effective Rights を sid × file で正規化
CREATE TABLE file_acls (
    file_id          INTEGER NOT NULL,
    sid              TEXT NOT NULL,
    perm             INTEGER NOT NULL,                -- bitmask: 1=read, 2=write, 4=execute
    synced_at        INTEGER NOT NULL,
    ntfs_sd_hash     TEXT NOT NULL,
    PRIMARY KEY (file_id, sid),
    FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
);
CREATE INDEX idx_file_acls_sid ON file_acls(sid);
CREATE INDEX idx_file_acls_synced ON file_acls(synced_at);

-- feature_acls: feature_mentions 経由でファイル ACL の積集合から導出
CREATE TABLE feature_acls (
    feature_id       INTEGER NOT NULL,
    sid              TEXT NOT NULL,
    perm             INTEGER NOT NULL,
    derived_at       INTEGER NOT NULL,
    PRIMARY KEY (feature_id, sid),
    FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE
);
CREATE INDEX idx_feature_acls_sid ON feature_acls(sid);

-- folder_acls: 配下ファイルの可視 ACL 積集合 ∪ 直接付与
CREATE TABLE folder_acls (
    folder_id        INTEGER NOT NULL,
    sid              TEXT NOT NULL,
    perm             INTEGER NOT NULL,
    derived_at       INTEGER NOT NULL,
    PRIMARY KEY (folder_id, sid),
    FOREIGN KEY (folder_id) REFERENCES folders(folder_id) ON DELETE CASCADE
);

-- acl_sync_state: 各パスの最新 SD ハッシュ
CREATE TABLE acl_sync_state (
    path             TEXT PRIMARY KEY,
    ntfs_sd_hash     TEXT NOT NULL,
    last_synced_at   INTEGER NOT NULL,
    last_verified_at INTEGER NOT NULL,
    sync_source      TEXT NOT NULL CHECK (sync_source IN ('push_on_scan','pull_verify','drift_job'))
);

-- acl_cache: L2 (TTL 15 分)。クエリ時の高速判定用
CREATE TABLE acl_cache (
    sid              TEXT NOT NULL,
    file_id          INTEGER NOT NULL,
    can_read         INTEGER NOT NULL,
    evaluated_at     INTEGER NOT NULL,
    PRIMARY KEY (sid, file_id)
) WITHOUT ROWID;
CREATE INDEX idx_acl_cache_eval ON acl_cache(evaluated_at);

-- acl_invalidation_queue: Scanner → API への ACL 変更通知 (5 秒ポーリング)
CREATE TABLE acl_invalidation_queue (
    queue_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sid              TEXT,                            -- NULL 可: 全 SID 無効化
    file_id          INTEGER,                         -- NULL 可: 全 file 無効化
    reason           TEXT NOT NULL,                   -- ntfs_diff/sid_reuse/manual/drift_job
    enqueued_at      INTEGER NOT NULL,
    processed_at     INTEGER
);
-- 部分インデックス: processed_at IS NULL のみを高速検索（FD-C2）
CREATE INDEX idx_inval_unprocessed
    ON acl_invalidation_queue(queue_id) WHERE processed_at IS NULL;
```

### 3.3 全文検索（feature_mentions + raw_fts + 同期トリガ）

```sql
-- feature_mentions
CREATE TABLE feature_mentions (
    mention_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    feature_id       INTEGER NOT NULL,
    file_id          INTEGER NOT NULL,
    snippet          TEXT NOT NULL,                   -- ≤ 300 文字
    offset_start     INTEGER NOT NULL,
    offset_end       INTEGER NOT NULL,
    matched_via      TEXT NOT NULL,                   -- canonical/alias/regex
    classifier_category INTEGER NOT NULL DEFAULT 0,
    classifier_version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (feature_id) REFERENCES features(feature_id) ON DELETE CASCADE,
    FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
);
CREATE INDEX idx_mentions_feature ON feature_mentions(feature_id);
CREATE INDEX idx_mentions_file ON feature_mentions(file_id);
CREATE INDEX idx_mentions_classifier_ver ON feature_mentions(classifier_version);

-- raw_fts: FTS5 仮想テーブル (Markdown 化済本文)
-- FD-C3: contentless モードではなく、files テーブルとトリガで同期する正規モード
CREATE VIRTUAL TABLE raw_fts USING fts5(
    file_id UNINDEXED,
    source_path UNINDEXED,
    content,
    tokenize = 'unicode61 remove_diacritics 2'
);

-- FD-C3: files INSERT 時に raw_fts へ空 content で行を作成
CREATE TRIGGER raw_fts_after_insert AFTER INSERT ON files BEGIN
    INSERT INTO raw_fts(rowid, source_path, content, file_id)
    VALUES (NEW.file_id, NEW.source_path, '', NEW.file_id);
END;

-- FD-C3: files DELETE 時に raw_fts からも削除（FK ON DELETE CASCADE は仮想テーブルには効かないため明示）
CREATE TRIGGER raw_fts_after_delete AFTER DELETE ON files BEGIN
    DELETE FROM raw_fts WHERE file_id = OLD.file_id;
END;

-- FD-C3 + FD2-M1: converted_path もしくは body 更新時に raw_fts へ本文を反映。
-- body 列は §3.1 で初期 DDL から定義済（前方依存なし）。
CREATE TRIGGER raw_fts_after_update_content
AFTER UPDATE OF converted_path, body ON files
WHEN NEW.converted_path IS NOT NULL BEGIN
    UPDATE raw_fts
       SET content = COALESCE(NEW.body, '')
     WHERE file_id = NEW.file_id;
END;
```

**FD2-M1 解消の根拠**: v0.2 では body 列を「後段 Alembic リビジョンで導入」と注記していたが、本トリガが `(SELECT body FROM files ...)` を参照するため、初期リビジョン適用直後に `OperationalError: no such column: body` が発生する状態だった。v0.3 では §3.1 の `CREATE TABLE files` に `body TEXT` を組み込み、トリガも `NEW.body` を直接参照する（サブクエリ不要、パフォーマンス改善）。Alembic の `0001_initial.py` で `files` テーブル → `raw_fts` 仮想テーブル → 各トリガの順に発行する（§3 冒頭の依存逆順と一致）。

**運用注**: `raw_fts` の物理隔離は §1.2.1 表の NTFS ACL で実現する (NFR-S-16)。`state/index.db` 全体が `feature-locator-svc` の F (排他) 権限下にあるため、`raw_fts` 仮想テーブルも同一隔離境界に置かれる。

### 3.4 集計・事前計算（feature_cooccurrence / file_groups / feature_similarity）

```sql
-- feature_cooccurrence: AC-07.3 事前計算
CREATE TABLE feature_cooccurrence (
    feature_left     INTEGER NOT NULL,
    feature_right    INTEGER NOT NULL,
    same_file_count  INTEGER NOT NULL DEFAULT 0,
    same_folder_count INTEGER NOT NULL DEFAULT 0,
    score            REAL NOT NULL DEFAULT 0.0,       -- 0..1 正規化済
    computed_at      INTEGER NOT NULL,
    PRIMARY KEY (feature_left, feature_right),
    FOREIGN KEY (feature_left) REFERENCES features(feature_id) ON DELETE CASCADE,
    FOREIGN KEY (feature_right) REFERENCES features(feature_id) ON DELETE CASCADE,
    CHECK (feature_left < feature_right)              -- 一方向のみ保存
);
CREATE INDEX idx_cooc_left ON feature_cooccurrence(feature_left, score DESC);
CREATE INDEX idx_cooc_right ON feature_cooccurrence(feature_right, score DESC);

-- file_groups: AC-10.2b 編集距離事前計算
-- FD-C4: representative_file_id を NULL 可に変更（クラスタ確定 → 代表選定の二段手順）
CREATE TABLE file_groups (
    group_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    representative_file_id INTEGER NULL,              -- NULL 可（§4.6 の二段手順、確定後 UPDATE）
    group_signature  TEXT NOT NULL UNIQUE,            -- 先頭 2 文字 + 編集距離 cluster key
    member_count     INTEGER NOT NULL,
    computed_at      INTEGER NOT NULL,
    FOREIGN KEY (representative_file_id) REFERENCES files(file_id) ON DELETE SET NULL
);
CREATE INDEX idx_filegroup_sig ON file_groups(group_signature);

-- feature_similarity: 類似機能 (Top-K のみ保存)
CREATE TABLE feature_similarity (
    feature_left     INTEGER NOT NULL,
    feature_right    INTEGER NOT NULL,
    similarity       REAL NOT NULL,                   -- 0..1
    computed_at      INTEGER NOT NULL,
    PRIMARY KEY (feature_left, feature_right),
    CHECK (feature_left != feature_right)
);
CREATE INDEX idx_sim_left ON feature_similarity(feature_left, similarity DESC);
```

### 3.5 認証関連（users / sessions）

```sql
-- users: アカウント本体
CREATE TABLE users (
    user_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sid              TEXT NOT NULL UNIQUE,            -- Windows SID, 必須
    username         TEXT NOT NULL UNIQUE,
    display_name     TEXT NOT NULL,
    password_hash    TEXT NOT NULL,                   -- Argon2id encoded
    totp_secret_enc  BLOB,                            -- DPAPI 暗号化済 (admin only)
    is_admin         INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL DEFAULT 'active',  -- active/disabled/locked
    failed_login_count INTEGER NOT NULL DEFAULT 0,
    locked_until     INTEGER,
    created_at       INTEGER NOT NULL,
    updated_at       INTEGER NOT NULL,
    CHECK (status IN ('active','disabled','locked'))
);
CREATE INDEX idx_users_sid ON users(sid);

-- sessions: 自前セッション
-- FD2-C1: step-up MFA 用に last_totp_at / step_up_verified_at を追加（FR-34 / NFR-S-26 / AC-45 / AC-46）。
CREATE TABLE sessions (
    session_id            TEXT PRIMARY KEY,                -- 32B random hex
    user_id               INTEGER NOT NULL,
    token_hash            TEXT NOT NULL,                   -- HMAC over session_id
    csrf_token            TEXT NOT NULL,
    expires_at            INTEGER NOT NULL,
    created_at            INTEGER NOT NULL,
    ip_address            TEXT,
    user_agent_hash       TEXT,
    last_totp_at          INTEGER,                         -- FD2-C1: 最後の TOTP 入力時刻 (UTC ms)
    step_up_verified_at   INTEGER,                         -- FD2-C1 / Minor 9: step-up 通過時刻 (UTC ms)
                                                           -- last_totp_at と通常一致するが、record_totp_verification 内で
                                                           -- 両カラムを同一トランザクションで UPDATE
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);
CREATE INDEX idx_sessions_user ON sessions(user_id);
CREATE INDEX idx_sessions_expires ON sessions(expires_at);
CREATE INDEX idx_sessions_last_totp ON sessions(user_id, last_totp_at);  -- FD2-C1: StepUpService の高速パス
```

**FD2-C1 補足**:
- `last_totp_at` はログイン時 TOTP 入力で初期セット、step-up 再入力 (`POST /auth/step-up`) で更新。
- `step_up_verified_at` は AC-45 のテスト容易性のため別カラムで保持（rolling かどうかの監査痕跡）。両者は通常一致するが、将来 rolling 仕様に切替えた場合の互換性確保。
- セッション複製攻撃時の対策: `step_up_verified_at` は **当該 session_id 内でのみ有効**（別セッションへの巻戻し攻撃を阻止）。

### 3.6 監査（audit_log / audit_meta_log）

```sql
-- audit_log: hash chain
-- FD2-Minor10: action 列に CHECK 制約を追加し許容値を明示（誤った action 値の混入を DB レベルで阻止）。
CREATE TABLE audit_log (
    audit_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER,                         -- 未認証アクセスは NULL
    sid              TEXT,
    action           TEXT NOT NULL,                   -- 下記 CHECK 参照
    resource_type    TEXT,                            -- file/feature/folder/user
    resource_id      INTEGER,
    allowed          INTEGER NOT NULL,
    via_obo          INTEGER NOT NULL DEFAULT 0,
    query_hash       TEXT,                            -- SHA-256(query)
    ip_address       TEXT,
    prev_hash        TEXT NOT NULL,                   -- 前行 row_hash (Genesis: 64 個の '0')
    row_hash         TEXT NOT NULL,                   -- SHA-256(prev_hash || canonical_fields)
    ts               INTEGER NOT NULL,
    error_code       TEXT,
    -- FD2-Minor10: 許容値リスト
    CHECK (action IN (
        'login', 'logout', 'totp_verified',
        'search', 'ask', 'copy',
        'admin_user_add', 'admin_user_disable', 'admin_totp_reset',
        'admin_audit_view',
        'dict_business_edit', 'dict_business_update',
        'step_up_locked',
        'answer_validation_failed',
        'hmac_key_rotated'
    ))
);
CREATE INDEX idx_audit_ts ON audit_log(ts);
CREATE INDEX idx_audit_user ON audit_log(user_id, ts);
CREATE INDEX idx_audit_action ON audit_log(action, ts);

-- audit_meta_log: anchor sync 用メタログ (NFR-S-13 外部 anchor)
CREATE TABLE audit_meta_log (
    meta_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    last_audit_id    INTEGER NOT NULL,
    last_row_hash    TEXT NOT NULL,
    anchor_target    TEXT NOT NULL,                   -- 外部保管先識別子
    synced_at        INTEGER NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('ok','fail','retry'))
);
```

### 3.7 マイグレーション戦略 (Alembic) + 接続毎 PRAGMA

| 項目 | 方針 |
|---|---|
| ツール | Alembic（環境変数 `FL_DB_URL` から DB 接続）|
| マイグレーション粒度 | 1 機能改修 = 1 リビジョン、`alembic revision -m` で生成 |
| FTS5 | 仮想テーブルとトリガは `op.execute()` で生 DDL 実行（Alembic 標準サポート外）|
| ダウングレード | PoC では best-effort、本番昇格時に必須化 |
| 整合性検証 | `alembic upgrade head` 後に `PRAGMA integrity_check` + 全インデックス再構築（CI 必須）|
| データ移行 | スキーマ変更時の再インデックスは `daily` バッチに統合（手動 SQL 禁止）|
| Production 昇格 | スキーマ差分は **データのみ**（NFR-O-01）。本書のスキーマは PoC / 本番共通 |

#### 3.7.1 接続毎 PRAGMA（FD-M2）

`db/raw/connection.py` の `_apply_pragmas(conn, role)` で **接続オープン直後に必ず実行**。`role` は `'app' | 'audit_writer' | 'audit_reader'` の 3 種類。

```sql
-- すべての接続共通
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA cache_size   = -64000;   -- 64MB
PRAGMA temp_store   = MEMORY;
PRAGMA busy_timeout = 5000;     -- 既定 5 秒

-- audit_writer (role='audit_writer') の上書き
PRAGMA busy_timeout = 30000;    -- 30 秒。ロック競合時のリトライ猶予を長く取り、
                                -- §7.3 の DB ロックでバッチが落ちないようにする

-- audit_reader (role='audit_reader')
-- query_only モードで anchor sync ジョブが writer と独立に走る（FD-M5）
PRAGMA query_only = ON;
```

| PRAGMA | 値 | 理由 |
|---|---|---|
| `journal_mode=WAL` | - | 読み手と書き手の並列を許容 (NFR-P-01 温時 600ms) |
| `synchronous=NORMAL` | - | WAL 前提で fsync 緩和、`audit_log` の fsync は writer 側で BEGIN IMMEDIATE と COMMIT で担保 |
| `foreign_keys=ON` | - | FK 制約を有効化（SQLite 既定は OFF）。§3.1〜§3.4 の FK が機能するために必須 |
| `busy_timeout=5000` | app | NFR-P-01 範囲内のロック待ち |
| `busy_timeout=30000` | audit_writer | §7.3 graceful flush 中の長時間ロック許容 |
| `cache_size=-64000` | - | ページキャッシュ 64MB 確保。可視 Bitmap 構築の読み出しヒット率向上 (NFR-P-04) |
| `temp_store=MEMORY` | - | 中間結果のディスク書込を回避 |
| `query_only=ON` | audit_reader | anchor sync が writer を阻害しないため (FD-M5) |

クロスリファレンス: §7 audit writer は `role='audit_writer'`、anchor sync ジョブは `role='audit_reader'` で別接続を取る。

---

## 4. アルゴリズム詳細

### 4.1 ACL Hybrid 同期 (push on scan + pull verify)

**目的**: NTFS ACL を真実の源として、`file_acls` をオンラインで最新化しつつ、検索パスの遅延を 50ms (L2 ヒット) 以内に抑える。

**入力**: `target_root` 配下の対象ファイル群、現在の `acl_sync_state`
**出力**: 更新後の `file_acls` / `acl_cache` / `acl_invalidation_queue`

```
algorithm hybrid_sync_push(file: File):
    sd = NtfsAclProvider.get_security_descriptor(file.source_path)
    sd_hash = sha256(sd.serialize())
    prev = acl_sync_state.get(file.source_path)
    if prev is None or prev.ntfs_sd_hash != sd_hash:
        rights_per_sid = NtfsAclProvider.expand_effective_rights(sd)
        with transaction():
            file_acls.replace(file.file_id, rights_per_sid)
            acl_sync_state.upsert(file.source_path, sd_hash, now)
            acl_invalidation_queue.enqueue(
                sid=None, file_id=file.file_id, reason='ntfs_diff'
            )
    else:
        acl_sync_state.update_verified_at(file.source_path, now)

algorithm hybrid_sync_pull(file_id, sid):
    # クエリパスで L2 miss 時のみ実行
    cached = acl_sync_state.get(path_of(file_id))
    if cached.last_verified_at > now - ACL_TTL_SEC:   # ttl 内
        return acl_cache.get(sid, file_id) or evaluate_from_file_acls(sid, file_id)
    # 非同期で SD を再取得 (NFR-P-11: pull は非同期)
    enqueue_async_verify(file_id)
    # 同期パスは file_acls の現在値を信頼 (fail-closed: 未知なら deny)
    return file_acls.get(sid, file_id) ?? DENY
```

**整合性**: push と pull は `acl_sync_state.last_verified_at` で TTL 合流。Scanner の push 完了時に `acl_invalidation_queue` を enqueue、API は 5 秒間隔でポーリングして L1 Bitmap を破棄。

**TOCTOU**: 検索レスポンス送信直前に `final_access_check(sid, file_ids)` を実行（NFR-P-11 の 50ms 予算内）。

#### 4.1.1 invalidation queue ポーリング（部分 INDEX のクエリ例 / FD-C2）

API 側の `AclInvalidationPoller` は 5 秒間隔で以下のクエリを発行する。`idx_inval_unprocessed` 部分インデックス (§3.2) が使われることを `EXPLAIN QUERY PLAN` で確認した上で固定する。

```sql
-- ポーリングクエリ (5 秒間隔、最大 100 件取得)
SELECT queue_id, sid, file_id, reason, enqueued_at
  FROM acl_invalidation_queue
 WHERE processed_at IS NULL
 ORDER BY queue_id
 LIMIT 100;

-- 処理完了マーキング（同じ queue_id で UPDATE → 部分 INDEX から外れる）
UPDATE acl_invalidation_queue
   SET processed_at = :now
 WHERE queue_id IN (:queue_ids);
```

`EXPLAIN QUERY PLAN` 期待出力（CI で固定検証）:
```
SEARCH acl_invalidation_queue USING INDEX idx_inval_unprocessed
```

部分インデックスのキーは `queue_id` のみだが、`WHERE processed_at IS NULL` と完全一致する条件のため SQLite はインデックスを採用する。`processed_at` を更新するとレコードが部分インデックスから自動的に外れ、インデックスサイズが処理待ち件数のみで定常化する。

#### 4.1.2 drift 検知ジョブ（FR-20 / 要件カバレッジ補強）

push (オンライン同期) と pull (TTL 検証) では捕捉できない **scanner 不在期間の ACL 変更**（例: 監視外時間帯の NTFS 変更 + ファイル未変更）を、夜間 drift ジョブで補完する。

```
algorithm acl_drift_detection_job():
    # daily バッチの末尾で実行 (NFR-R-05 5 分 SLA の前段)
    stale = repo.fetch_acl_sync_state_older_than(now - DRIFT_TTL_SEC)  # 例: 24 時間
    for state in stale:
        current_sd = NtfsAclProvider.get_security_descriptor(state.path)
        current_hash = sha256(current_sd.serialize())
        if current_hash != state.ntfs_sd_hash:
            # drift 検出
            rights_per_sid = NtfsAclProvider.expand_effective_rights(current_sd)
            with transaction():
                file_acls.replace(file_id_of(state.path), rights_per_sid)
                acl_sync_state.upsert(
                    path=state.path, ntfs_sd_hash=current_hash,
                    last_synced_at=now, last_verified_at=now,
                    sync_source='drift_job',
                )
                acl_invalidation_queue.enqueue(
                    sid=None, file_id=file_id_of(state.path),
                    reason='drift_job',
                )
            metrics.acl_drift_detected_total.inc()
        else:
            acl_sync_state.update_verified_at(state.path, now)
```

- **頻度**: `acl.drift_job_interval_hours: 24` (`§9.3` で設定可)
- **入力上限**: 1 回あたり最大 5,000 件 (`acl.drift_job_batch_size`)、超過時は次回継続
- **メトリクス**: `acl.drift.detected_total` / `acl.drift.scanned_total` / `acl.drift.job_duration_sec`
- **ヘルスチェック**: `acl.drift.last_completed_at` が 36 時間以上経過していたら `/health` で警告

### 4.2 編集距離計算 + file_group 事前計算（bk-tree 採用 / FD-M4 / FD-C4）

**目的**: 同名・近似ファイル群を `file_group_id` でクラスタリングし、クエリ時 O(1) で代表選定。

**入力**: `files` 全件
**出力**: `file_groups`, `files.file_group_id`

**アルゴリズム選定（FD-M4 で v0.1 の素朴 O(N^2/B) を破棄）**:
- v0.1 では「先頭 2 文字 prefix バケット内で総当たり編集距離」を採用し O(N^2/B) だったが、N=10 万・B=数千で最悪ケース 100 万比較となり NFR-P-08 (1 万ファイル/15 分) のマージンが小さい。
- v0.2 では prefix バケット内で **BK-tree (Burkhard-Keller tree)** を構築し、`d(x, q) ≤ 3` のクエリを O(log N) に近似で解く（編集距離は離散メトリックなので三角不等式が成立）。
- 試算: N=10 万のファイル名集合に対し、**bk-tree 構築 ≤ 30 秒、各ファイルのルックアップ ≤ 10ms**、合計 N ルックアップで ≤ 17 分（マルチコア化で 1 万ファイル/15 分の NFR-P-08 と整合）。

**FD2-M2: bk-tree 30 秒の根拠を定量化**:

| 指標 | 値 | 根拠 |
|---|---|---|
| ノード追加コスト（平均） | O(log N) | bk-tree は親ノードから距離 = `edit_distance(parent, x)` の子に降りるため、バランス時の深さは `log_b(N)`（b は枝分かれ次数の中央値）|
| ノード追加コスト（最悪） | O(N) | 退化形（線形 chain）になる場合。`max_depth` を `log2(N) * C` でクランプし、超過時は再構築（既知の bk-tree 既知の限界）|
| シード分布（ベンチ前提） | ファイル名長 10〜30 文字、Unicode コードポイント分散度 80% | 業務ファイル名（`A機能_設計_v3.xlsx` 等）の実測サンプル 1,000 件から計測した分散度（`len(set(codepoints)) / len(codepoints)`）の中央値 |
| メモリ使用量 | ≈ 80 MB / 10 万件 | 各ノードに pyobject overhead + 子辞書 + バイト列、Python の dict overhead 込み |
| §11.6 合格基準 | **ノード追加 ≤ 0.3ms、ルックアップ ≤ 10ms** | 上記平均 O(log N) と CPython の文字列処理オーバヘッド込み。p95 値、CI 環境（4 vCPU / 16GB）で実測 |
| ベンチ実装 | `pybktree` または自前 + `Levenshtein` C 拡張 | C 拡張なし純 Python は約 5 倍遅く合格基準を満たさないため C 拡張必須 |
| プロファイリング閾値超過時 | 早期警告 | `metrics.bktree.add_duration_p95_ms` / `metrics.bktree.lookup_duration_p95_ms` を §11.6.1 ベンチで採取し、合格基準超過で CI fail |

```
algorithm precompute_file_groups():
    buckets: dict[str, list[File]] = {}
    for f in files:
        prefix = nfkc(f.basename)[:2]         # 先頭 2 文字 (AC-10.2 必須条件)
        buckets[prefix].append(f)

    for prefix, group in buckets.items():
        # (1) bk-tree 構築 O(N log N) に近似
        tree = BKTree(distance_fn=edit_distance_unicode)
        for f in group:
            tree.add(f.basename, payload=f)

        # (2) Union-Find でクラスタリング
        uf = UnionFind(len(group))
        index_map = {id(f): i for i, f in enumerate(group)}
        for i, f in enumerate(group):
            # bk-tree クエリで距離 ≤ 3 の近傍を取得 (期待 O(log N))
            for neighbor in tree.search(f.basename, max_distance=3):
                j = index_map[id(neighbor.payload)]
                if i != j:
                    uf.union(i, j)

        # (3) クラスタ → file_groups 二段書込み (FD-C4)
        for cluster in uf.clusters():
            sig = f"{prefix}|{sorted([group[idx].basename for idx in cluster])[0][:8]}"
            # 第 1 段: representative_file_id=NULL で INSERT（クラスタ確定）
            group_id = file_groups.insert(
                representative_file_id=None,        # FD-C4: NULL 可、UPDATE で確定
                group_signature=sig,
                member_count=len(cluster),
                computed_at=now,
            )
            for idx in cluster:
                files.update(group[idx].file_id, file_group_id=group_id)

    # 第 2 段: 代表選定計算と UPDATE
    for group_id in newly_created_group_ids:
        members = files.fetch_by_group_id(group_id)
        # §4.6 select_representative を visible=全件 (Bitmap.all()) で実行し暫定代表を確定
        provisional_rep = select_representative(members, visible=BitMap.all(), now=now)
        file_groups.update(group_id, representative_file_id=provisional_rep.file_id)
```

**FD-C4 二段手順の根拠**:
- v0.1 の DDL は `representative_file_id INTEGER NOT NULL` だったため、INSERT 時点で代表が確定している必要があり、クラスタ確定と代表選定を 1 トランザクションで終える設計を強要していた。
- v0.2 では NULL 可に変更（§3.4）し、**「クラスタ確定 → INSERT (representative_file_id=NULL) → 代表選定計算 → UPDATE」** の二段で処理。これにより:
  - クラスタリングと代表選定をそれぞれ並列化可能
  - 代表選定ロジックの変更が DDL に波及しない
  - クエリ時のユーザ可視 Bitmap での再選定 (§4.6) は引き続き別経路で実行
- 中間状態 (`representative_file_id IS NULL`) はインデックス時のみ存在し、クエリ時に観測される可能性はバッチ実行中の極短時間のみ。クエリ側は NULL なら `WHERE file_group_id = ?` のメンバから動的選定でフォールバック。

**計算量**:
- バケット分割 O(N)
- bk-tree 構築 O(N log N)（プレフィックスバケット内）
- 全 N ルックアップ O(N log N) ※ NFR-P-08 整合
- Union-Find O(N α(N))

**冪等性**: 同一入力なら `group_signature` は cluster 内最小 basename の先頭 8 文字で一意決定し、`UNIQUE` 制約（§3.4）で重複 INSERT が物理的に阻止される。再実行時は `INSERT OR REPLACE` ではなく `INSERT ... ON CONFLICT DO UPDATE` で member_count のみ更新。

### 4.3 分類器 (5 カテゴリ + 辞書バージョニング)

**目的**: ファイルを `requirements / design / implementation / test / other` に分類（F1 ≥ 0.7）。

**入力**: `File` + `ClassifierDictionary`（汎用層 + 業務固有層）
**出力**: `classifier_category` (0..4)

```
algorithm classify(file: File) -> int:
    score = [0, 0, 0, 0, 0]   # other/req/design/impl/test
    # (1) フォルダパスでの強シグナル
    for cat_id, rules in dictionary.general_layer.items():
        for pat in rules.folder_patterns:
            if pat in file.folder_path.lower():
                score[cat_id] += 3
    # (2) 拡張子シグナル
    if file.extension in {'.py', '.java', '.ts', '.cs'}:
        score[3] += 2                                  # implementation
    # (3) 命名規則
    for cat_id, rules in dictionary.general_layer.items():
        for pat in rules.name_patterns:
            if pat in file.basename:
                score[cat_id] += 2
    # (4) 業務固有層 (DPAPI 保護下) - 同様にスコアリング
    for cat_id, rules in dictionary.business_layer.items():
        ...
    # (5) 決定
    if max(score) == 0:
        return 0   # other
    return argmax(score)
```

**辞書バージョニング**: `dictionary_version` を `feature_mentions.classifier_version` と突合。一致しないエントリは `reclassify_stale_job` で再分類（夜間 cron、`daily` バッチ末尾）。

**監査**: 業務固有層の変更は `audit_log` に `action='dict_business_update'` で記録（NFR-O-05）。**v1.0 反映**: 業務固有層の語彙は **FR-35 AI 自動発見ジョブ**（Codex CLI / Azure OpenAI が `other` 多発フォルダから候補語を提案 → 管理者が step-up MFA 経由で承認）によって追加される。業務担当者ヒアリングは廃止。承認/拒否はいずれも `audit_log` に記録（`action='dict_business_update'`、提案ソースは `metadata.proposal_source='ai_auto_discovery'`）。

### 4.4 ランキング (TF-IDF + recency + folder_kind + project_relevance)

**目的**: `[0,1]` に正規化された重み加重平均で最終スコア算出（AC-10.3）。

**入力**: `Hit` 配列、`RankingWeights`（合計 1.0 に正規化）、`RankingContext`（query_intent / now）
**出力**: `RankedHit` 配列

```
algorithm rank(hits: list[Hit], ctx: RankingContext) -> list[RankedHit]:
    weights = normalize_to_sum_1(config.ranking_weights)
    corpus_stats = repository.get_corpus_stats()
    for hit in hits:
        s_tfidf = bm25_to_unit_range(hit.score, corpus_stats)        # BM25 を [0,1] に
        s_recency = exp(-(ctx.now - file.modified_at) / TAU_RECENCY) # τ = 90 日
        s_folder = config.folder_kind_prior[folder.folder_type]      # §9.4 で外出し (Minor)
        s_project = jaccard(ctx.query_intent_projects, file.target_root_label)
        final = (
            weights.tfidf * s_tfidf
            + weights.recency * s_recency
            + weights.folder_kind * s_folder
            + weights.project_relevance * s_project
        )
        if final < config.min_score_threshold:        # AC-10.4
            continue
        yield RankedHit(hit=hit, final_score=final, components=...)
    sort by final_score desc, then by file.source_path asc (tiebreak)
```

**シグナルの境界**:
- `s_tfidf`: BM25 raw を `tanh(score / 10)` 等で `[0,1]` に圧縮
- `s_recency`: `τ=90 日` を `config.recency_tau_days` で可変
- `s_folder`: `config.folder_kind_prior` で外出し（既定 `{design:1.0, requirements:0.95, impl:0.85, test:0.7, other:0.4}`、§9.4 参照）
- `s_project`: `query_intent.projects` 未指定時は 0.5（中立）

**重み合計検証**: 起動時に `sum(weights) != 1.0` ならログ警告 + 正規化（AC-10.3）。

### 4.5 共起事前計算 (feature_cooccurrence)

**目的**: AC-07.3 — 全機能ペアの共起を **インデックス時に事前計算** し、`/impact-analysis` を 150ms 予算内に収める。

```
algorithm precompute_cooccurrence():
    # (1) ファイル単位共起
    file_to_features: dict[int, set[int]] = group_by_file(feature_mentions)
    pair_counts: Counter = Counter()
    for file_id, features in file_to_features.items():
        for left, right in combinations(sorted(features), 2):
            pair_counts[(left, right)].same_file += 1
    # (2) フォルダ単位共起
    folder_to_features = group_by_folder(feature_mentions, files)
    for folder_id, features in folder_to_features.items():
        for left, right in combinations(sorted(features), 2):
            pair_counts[(left, right)].same_folder += 1
    # (3) スコア (PMI 風)
    for (left, right), counts in pair_counts.items():
        score = sigmoid(
            log((counts.same_file + 0.5 * counts.same_folder) /
                (mention_count[left] + mention_count[right]))
        )
        feature_cooccurrence.upsert(left, right, counts, score=score)
```

**計算量**: O(Σ |features_per_file|^2)。1 ファイルあたり機能 20 個まで・1 万ファイル前提で 200 万ペア → SQLite に 5 分で書込可能。

**ACL 適用**: クエリ時に `visible_bitmap` で AND（AC-07.3）。事前計算自体は ACL 非依存（DB 内部）。

### 4.6 代表ファイル選定

**目的**: `file_group_id` 単位で代表 1 件を選定（AC-10.2、AC-10.2b）。

```
algorithm select_representative(group_files: list[File], visible: BitMap, now: float) -> File:
    # variants 配列も可視範囲に閉じる
    visible_files = [f for f in group_files if f.file_id in visible]
    if not visible_files:
        return None       # この group は呼出ユーザに非可視
    for f in visible_files:
        s_recency = exp(-(now - f.modified_at) / TAU_RECENCY)
        s_naming = naming_score(f.basename)              # 下記参照
        f.score = 0.6 * s_recency + 0.4 * s_naming
    sorted_files = sorted(visible_files, key=lambda f: (-f.score, f.source_path))
    return sorted_files[0]                                # タイブレーク: source_path 辞書順

algorithm naming_score(basename: str) -> float:
    rank_table = config.naming_rank   # ["_最新","_latest","_v3","_v2","_v1","_old"]
    for i, token in enumerate(rank_table):
        if token in basename:
            return 1.0 - i / max(len(rank_table) - 1, 1)
    return 0.0                                            # 配列外
```

**インデックス時 vs クエリ時**: `file_groups.representative_file_id` には **可視性を考慮しない暫定代表** を書く。クエリ時は要求ユーザの可視 Bitmap で再選定（O(group size)、通常 < 10 ファイル）。

**二段手順 (FD-C4 補足)**: §3.4 で `representative_file_id` を NULL 可に変更したため、`precompute_file_groups()` (§4.2) は以下の二段で書き込む。
1. **第 1 段（クラスタ確定）**: `INSERT INTO file_groups(representative_file_id=NULL, group_signature, member_count, ...)` を発行。`UNIQUE(group_signature)` 制約で冪等。
2. **第 2 段（代表選定 → UPDATE）**: クラスタメンバ確定後に `select_representative(members, visible=BitMap.all())` で暫定代表を計算し、`UPDATE file_groups SET representative_file_id=? WHERE group_id=?` で確定。

中間状態（`representative_file_id IS NULL`）が観測された場合のクエリ側フォールバック:
```sql
-- 暫定代表が未確定でも file_group_id でメンバを集約してクライアントには返す
SELECT f.* FROM files f
 WHERE f.file_group_id = :gid
 ORDER BY f.modified_at DESC LIMIT 1;
```
代表選定 UPDATE は同一 daily バッチ内で必ず完了させ、長期間 NULL のまま残らないことを CI で検証（`tests/integration/test_file_groups_consistency.py`）。

### 4.7 staging 戦略（FD-M1 / NFR-R-09）

**目的**: UNC 上の Office 系ファイル (`.xlsx/.docx/.pptx`) を変換する際、共有上で開きながら処理すると排他競合・読み取りエラーが発生するため、ローカル `staging/` にコピーしてから変換する。

**入力**: `RemoteFile`（backend が UNC 系か判定可能）
**出力**: ローカル `Path` または直接バイト

```
algorithm prepare_for_conversion(file: RemoteFile, backend: StorageBackend) -> ConversionInput:
    ext = file.extension.lower()
    if ext in {'.md', '.txt', '.csv'}:
        # テキスト系: staging 不要、直接読込
        return ConversionInput(
            kind='in_memory',
            content=backend.read_bytes(file.path),
        )
    if ext in {'.xlsx', '.xlsm', '.docx', '.pptx'}:
        # Office 系: staging へストリームコピー
        with backend.open_read_stream(file.path) as src:
            staged = staging_manager.copy_to_staging(file.path, backend)
        try:
            return ConversionInput(kind='staged_path', path=staged)
        finally:
            register_cleanup(staged)        # convert 完了後に削除
    # 未知拡張子: 既定で staging しない（scan.include_extensions でフィルタ済前提）
    return ConversionInput(kind='in_memory', content=backend.read_bytes(file.path))
```

**判定ロジック**:
| 拡張子 | staging | 理由 |
|---|---|---|
| `.md` / `.txt` / `.csv` | ❌ | プレーンテキスト、メモリ常駐コスト < ディスク I/O |
| `.xlsx` / `.docx` / `.pptx` | ✅ | openpyxl/python-docx は file-like ではなく Path を要求するケースあり、UNC ハンドルの安定性懸念 |
| `.pdf` | ✅（>5MB のとき） | pdfminer はストリーム対応だが、大型 PDF の reseek 性能のため staging 推奨 |

**ライフサイクル**:
- 変換完了直後に `cleanup(staged_path)` で同期削除（成功・失敗とも）。
- バッチ中断時の取り残しは、起動時の `staging_orphan_sweeper` が `modified_at < now - 24h` のものを掃除。
- staging ディレクトリは §1.2.1 の表に従い `feature-locator-svc` の `F` 権限で隔離（一般ユーザは到達不能）。

### 4.8 /feature-projects アルゴリズム（FR-30 / 要件カバレッジ補強）

**目的**: 指定機能が「いつ・どの target_root（プロジェクト）に・どれだけの密度で言及されているか」の時系列ビューを返す。

**入力**: `feature_id`, `UserContext`
**出力**: `target_root_label` 単位の集約 + 月次ビン

```
algorithm get_feature_projects(feature_id, ctx) -> ProjectsResult:
    visible_files = repo.get_visible_file_ids(ctx.sid)
    # (1) 自分が対象機能を見られるか
    if not repo.has_feature_access(feature_id, ctx.sid):
        return forbidden(403)

    # (2) feature_mentions JOIN files で target_root 別に集約
    rows = repo.query("""
        SELECT f.target_root_label,
               strftime('%Y-%m', f.modified_at/1000, 'unixepoch') AS bin_month,
               COUNT(*) AS mention_count,
               MIN(f.modified_at) AS first_seen,
               MAX(f.modified_at) AS last_seen
          FROM feature_mentions m
          JOIN files f ON f.file_id = m.file_id
         WHERE m.feature_id = ?
           AND f.file_id IN (visible_bitmap)
         GROUP BY f.target_root_label, bin_month
         ORDER BY f.target_root_label, bin_month
    """, [feature_id])

    # (3) target_root 単位で時系列ソート + サマリ
    projects: dict[str, ProjectEntry] = {}
    for r in rows:
        p = projects.setdefault(r.target_root_label, ProjectEntry(
            target_root_label=r.target_root_label,
            timeline=[], first_seen=r.first_seen, last_seen=r.last_seen,
            total_mentions=0,
        ))
        p.timeline.append({'month': r.bin_month, 'count': r.mention_count})
        p.first_seen = min(p.first_seen, r.first_seen)
        p.last_seen  = max(p.last_seen,  r.last_seen)
        p.total_mentions += r.mention_count

    # (4) 全体時系列で last_seen 降順にソート（最新がトップ）
    return ProjectsResult(
        feature_id=feature_id,
        projects=sorted(projects.values(), key=lambda p: -p.last_seen),
    )
```

- 月次ビンは `strftime('%Y-%m', modified_at/1000, 'unixepoch')` で計算。タイムゾーンは固定 UTC（NFR-Q-04 と整合）。
- ACL 適用は visible_bitmap で AND（サイドチャネル無し、AC-02.3）。
- レスポンス形状は §6.4 `ProjectsResponse` を参照。

### 4.9 copy_event アルゴリズム（FR-28 / 要件カバレッジ補強）

**目的**: 検索結果のファイル行から「パスコピー」を押下した際の 3 形式変換と監査記録。

**入力**: `file_id`, `format`（`unc | mapped_drive | hyperlink_md`）, `UserContext`
**出力**: 監査ログ enqueue + 文字列ペイロード（クライアント側でクリップボードへ）

```
algorithm copy_event(file_id, format, ctx) -> CopyPayload:
    # (1) ACL チェック
    visible = repo.get_visible_file_ids(ctx.sid)
    if file_id not in visible:
        audit_log.enqueue(action='copy', allowed=False, error_code='access_denied')
        return forbidden(403)

    file = repo.get_file(file_id)
    src = file.source_path                            # UNC: \\10.x.x.x\share\dir\file.xlsx

    # (2) 3 形式変換
    if format == 'unc':
        payload = src                                  # そのまま
    elif format == 'mapped_drive':
        # 設定値 config.copy_event.drive_map を参照
        # 例: \\10.100.100.100\work → Z:\
        payload = apply_drive_map(src, config.copy_event.drive_map)
        if payload == src:
            # マップ未定義 → unc に fallback + warning
            payload = src
            warnings.append('drive_map_not_configured')
    elif format == 'hyperlink_md':
        basename = path.basename(src)
        payload = f"[{basename}]({encode_uri(src)})"
    else:
        return bad_request('invalid_format')

    # (3) 監査記録
    audit_log.enqueue(
        action='copy', allowed=True,
        resource_type='file', resource_id=file_id,
        query_hash=sha256(format),
    )
    # (4) 副作用 Explorer 起動は best-effort（Q-11、本書では実装しない）
    return CopyPayload(payload=payload, format=format, warnings=warnings)
```

**3 形式の用途**:
| format | 出力例 | 用途 |
|---|---|---|
| `unc` | `\\10.100.100.100\work\design\A機能_v3.xlsx` | エクスプローラ直貼り |
| `mapped_drive` | `Z:\design\A機能_v3.xlsx` | 共有がドライブマップ済みの環境 |
| `hyperlink_md` | `[A機能_v3.xlsx](\\10.100.100.100\work\design\A%E6%A9%9F%E8%83%BD_v3.xlsx)` | Wiki / Markdown 貼付け |

**サイドチャネル**: `format` の値そのものは秘匿不要だが、`access_denied` 時のレスポンスは §10.3 のテンプレート統一に従う。`drive_map` 設定は §9.x で外出し。

### 4.10 step-up MFA 検証（FR-34 / NFR-S-26 / AC-45 / AC-46 / FD2-C1）

**目的**: 管理者の権限操作（ユーザ追加 / 無効化 / TOTP リセット / 業務固有辞書編集 / **監査ログ閲覧**）の直前に、最後の TOTP 入力から 5 分以内であることを保証する。

**入力**: `user_id`, `action`, `now`
**出力**: 通過 OR `401 step_up_mfa_required` + UI に step-up モーダル表示指示

```
algorithm enforce_step_up(user_id, action, ctx, now) -> None:
    # (1) 管理者でなければ no-op（一般ユーザの API は step-up 対象外）
    if not ctx.is_admin:
        return

    # (2) 対象 action か判定（設定値 auth.step_up_required_actions を参照）
    if not step_up_service.is_required_action(action):
        return

    # (3) grace 内か判定
    if step_up_service.verify_grace(user_id, now):
        return    # 通過

    # (4) grace 外 → 401 step_up_mfa_required
    audit_log.enqueue(
        action='step_up_mfa_required', user_id=user_id,
        resource_type=resource_type_of(action), allowed=False,
    )
    raise StepUpRequired(action=action)
```

**API レスポンス例（grace 外）**:

```json
HTTP/1.1 401 Unauthorized
Content-Type: application/json
{
  "error": "step_up_mfa_required",
  "action": "admin_user_add",
  "retry_after": 0
}
```

`retry_after: 0` は **即座に再入力可** の意。UI はこのレスポンスを受けて step-up モーダルを表示。

**POST /auth/step-up の処理**:

```
algorithm post_step_up(user_id, totp_code, ctx, now) -> StepUpResult:
    user = users.get(user_id)

    # (1) ロックアウトチェック（NFR-S-26 + lockout_threshold）
    if user.status == 'locked':
        return forbidden(403, 'locked_out')

    # (2) TOTP 検証
    if not totp.verify(user.totp_secret, totp_code, now):
        # 失敗カウントを増やす（lockout_threshold で users.status='locked' に遷移）
        users.increment_failed_login(user_id)
        if users.failed_login_count(user_id) >= config.auth.lockout_threshold:
            users.lock(user_id, until=now + config.auth.lockout_duration_seconds)
            audit_log.enqueue(action='step_up_locked', user_id=user_id, allowed=False)
        return unauthorized(401, 'invalid_totp')

    # (3) 成功: failed_login_count リセット、last_totp_at / step_up_verified_at 更新
    users.reset_failed_login(user_id)
    step_up_service.record_totp_verification(user_id, ts=now)

    return StepUpResult(granted=True, remaining_seconds=config.auth.step_up_ttl_seconds, last_totp_at=now)
```

**境界条件**:
| 経過秒 | last_totp_at - now | grace 判定 | 期待動作 |
|---|---|---|---|
| 0:00:00 | 0 | 通過 | 操作実行 |
| 4:59:59 | 299.999 | 通過 | 操作実行 |
| 5:00:00 | 300.000 | **通過**（境界） | 操作実行（AC-46 で確認） |
| 5:00:01 | 300.001 | 拒否 | `401 step_up_mfa_required` |
| 24h 経過 | 86400 | 拒否 | 同上 |

- `<=` 比較なので **境界 300 秒ちょうどは grace 内**（要件 AC-45 / AC-46 と整合）。
- 並行操作時の TTL 共有: `last_totp_at` は user 単位（session 単位ではない）。同一ユーザの複数操作で 1 つの TTL を共有する。
- Cancel 動作: モーダルを閉じても failed_login_count は不変、grace タイマーも不変（最後の `last_totp_at` のまま）。元 dialog（ユーザ追加モーダル等）は閉じる。

**並行操作（同一 user × 複数タブ）**:
- タブ A で TOTP 入力 → `last_totp_at` 更新
- タブ B でその後 4 分以内に admin 操作 → grace 内、通過
- タブ B でも別途 TOTP を要求しない（user 単位 TTL 共有）

**audit 連鎖**:
1. `action='totp_verified'` を `record_totp_verification` 内で enqueue
2. step-up 通過した管理操作は `action='admin_user_add'` 等で enqueue（`step_up_verified_at` も拡張フィールドで記録、hash chain）
3. 失敗時は `step_up_mfa_required` / `invalid_totp` / `step_up_locked` を順次 enqueue

---

## 5. データフロー詳細

### 5.1 日次バッチ (scan / convert / index / extract / similarity / wiki)

```mermaid
sequenceDiagram
  participant CRON as Scheduler
  participant SCAN as Scanner
  participant ST as Staging
  participant CONV as Converter
  participant IDX as Indexer
  participant EXT as Extractor
  participant CLS as ClassifierRunner
  participant PRE as Precompute
  participant WIKI as WikiRenderer
  participant DB as SQLite

  CRON->>SCAN: daily トリガ
  loop 各 target_root
    SCAN->>SCAN: iter_files() + ACL push (4.1)
    SCAN->>DB: file_acls / acl_sync_state upsert
    SCAN->>DB: files (差分のみ) upsert
  end
  SCAN->>ST: 変更ファイルをローカルへコピー
  ST->>CONV: convert(local_path)
  CONV->>DB: files.converted_path / conversion_status 更新
  CONV->>IDX: index_document(file_id, content)
  IDX->>DB: raw_fts INSERT
  IDX->>EXT: extract_features(file_id)
  EXT->>DB: features / feature_aliases / feature_mentions
  EXT->>CLS: classify(file)
  CLS->>DB: classifier_category 更新
  EXT->>PRE: notify_indexed(file_id)
  PRE->>DB: feature_cooccurrence 事前計算
  PRE->>DB: file_groups 事前計算
  PRE->>DB: feature_similarity 上位 K
  CRON->>WIKI: スキャン完了 sentinel
  WIKI->>DB: 読み出し
  WIKI->>WIKI: atomic_write (wiki/.tmp/*.md → os.replace)
```

**バッチ TX 戦略**: Scanner は機能 100 件ずつ `BEGIN IMMEDIATE` / `COMMIT`、ロック時間 ≤ 1 秒（§13.4）。

### 5.2 リアルタイムクエリ (search / similar / impact / projects / folder / evidence / ask)

#### `/search-feature` の段階別予算 (NFR-P-11)

```
[1] AuthN + AuthZ + Audit enqueue       ≤ 10ms
[2] AccessControlledRepository.get_visible_file_ids(sid)
    L1 hit                              ≤ 5ms
    L1 miss → L2                        ≤ 50ms
    L2 miss → 非同期 pull               別パス
[3] SearchEngine.match(query, visible)  ≤ 200ms     (FTS5 + Bitmap AND)
[4] RankingService.rank(hits)           ≤ 150ms
[5] RepresentativeFileSelector.select   ≤ 50ms      (file_groups は O(1))
[6] FacetAggregator.aggregate           ≤ 100ms     (NFR-P-09)
[7] final_access_check (TOCTOU)         ≤ 50ms
[8] Response serialize                  ≤ 50ms      (マージン)
                                        計 ≤ 600ms (温時)
```

#### `/similar-features` の認可順序 (NFR-S-10 / AC-02.2 / FD-C5)

v0.1 では `visible = repo.get_visible_file_ids(...)` を取得していたが後段で未使用だった。v0.2 では候補集合の絞り込みに **明示的に visible を渡す** ようにして、候補生成段階でサイドチャネルを根絶する。

```python
def get_similar(feature_id: int, ctx: UserContext, limit: int = 50) -> list[SimilarEntry]:
    # (1) 自分が対象機能を見られるか（先にチェック、エラー応答時間は §10.3 で正規化）
    if not repo.has_feature_access(feature_id, ctx.sid):
        return forbidden(403)

    # (2) ACL を先に解決し、候補生成のスコープを可視集合に制限（FD-C5）
    visible_files = repo.get_visible_file_ids(ctx.sid)
    visible_features = repo.get_visible_feature_ids(ctx.sid, visible_files)

    # (3) feature_similarity から候補取得（スコープを visible_features に閉じる）
    candidates = repo.get_similar_candidates(
        feature_id=feature_id,
        scope_features=visible_features,        # 可視機能のみ
        limit=200,
    )

    # (4) ランキング（フィルタ済集合の中だけで完結 → サイドチャネル無し）
    ranked = ranking_service.rank_similarity(candidates)

    return ranked[:limit]
```

**サイドチャネル禁止 (AC-02.3)**:
- 機密追加（visible に含まれない機能の追加・削除）でレスポンスの **総件数・順序・スコア値** が変化しないことを保証。
- これは「候補生成段階で visible_features に絞る」ことで構造的に担保される（v0.1 のような後段フィルタは件数や score 分布の漏洩源となる）。
- 検証手順は §11.5 サイドチャネル検証ケース（AC-02.3 専用）を参照。

**Repository 側の責務追加**:
- `get_visible_feature_ids(sid, visible_files) -> RoaringBitmap`: `feature_acls` ∩ `visible_files` の積集合を Bitmap で返す。L1 キャッシュ対象。
- `get_similar_candidates(feature_id, scope_features, limit)`: `feature_similarity` を `WHERE feature_right IN (scope_features)` で絞り、`ORDER BY similarity DESC LIMIT :limit`。

#### `/impact-analysis`

```
algorithm get_impact(feature_id, ctx):
    visible = repo.get_visible_file_ids(ctx.sid)
    co_pairs = repo.get_cooccurrence_for(feature_id)     # 事前計算
    co_features_visible = []
    for pair in co_pairs:
        other = pair.feature_left if pair.feature_right == feature_id else pair.feature_right
        if repo.has_feature_access(other, ctx.sid):
            co_features_visible.append(pair)
    # 関連ファイル (要求機能 + 共起機能)
    related_files = repo.files_for_features([feature_id] + [p.other for p in co_pairs])
    visible_files = related_files & visible
    # カテゴリ別分類
    categorized = {0:[], 1:[], 2:[], 3:[], 4:[]}
    archived = []
    for f in visible_files:
        if f.folder.is_old_archive:
            archived.append(f)
        else:
            categorized[f.classifier_category].append(f)
    # ページング
    return ImpactResult(
        co_occurring_features=co_features_visible,
        categorized={
            'requirements': categorized[1][:limit],
            'design':       categorized[2][:limit],
            'implementation': categorized[3][:limit],
            'test':         categorized[4][:limit],
            'other':        categorized[0][:limit],
        },
        archived=archived,
        has_more=any_more,
        cursor=opaque_cursor(),
    )
```

### 5.3 LLM 2 モード (external / embedded)

```
algorithm ask(question, ctx, mode):
    # 共通: 内部検索を先に実施 (Repository 経由、ACL 済)
    summary = search_app.search(question, ctx, opts=SUMMARY_OPTS)

    if mode == 'external':
        return AskResponse(
            answer_template=render_template(summary),   # LLM 非経由のテンプレ
            sources=summary.hits,
        )

    if mode == 'embedded':
        # (1) pre-condition: 送信ペイロード全件が可視か
        assert all(f in visible for f in summary.file_ids), \
            audit_and_500('answer_validation_failed')
        # (2) egress 検証 (WFP は OS 層、ここはアプリ層補助)
        assert egress.validate_destination(llm.endpoint_host, ...)
        # (3) LLM 呼出
        answer = llm.complete(prompt=PROMPT_TPL, context=summary)
        # (4) post-condition: 回答中のエンティティ全件が可視か
        if not validator.verify(answer, visible_features, visible_paths, visible_aliases):
            audit_log.enqueue(action='answer_validation_failed', allowed=False)
            return Response(500, body={'error':'answer_validation_failed'})
            # ★リトライ禁止 (AC-05b.3)
        return AskResponse(answer=answer, sources=summary.hits)
```

---

## 6. 画面遷移シーケンス（5 画面 + サブ画面）

ワイヤフレームは Stitch に委譲。本章は **API 呼出順とレスポンス形状のみ** を規定する。

**画面数の数え方 (Minor 対応)**: 主要画面は 5 つ（①ログイン/検索ホーム、②結果一覧、③影響範囲調査、④フォルダ詳細、⑤管理者画面）。各主要画面に紐づくサブ画面（ファイル詳細 evidence、TOTP 入力、ユーザ作成モーダル、audit-log ビュー等）は §6.x 内で同列に扱う。Stitch には「5 主要画面 + サブ画面」と表記する。

### 6.1 ログイン → 検索ホーム

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as API Server
  participant DB as SQLite

  B->>API: GET / (未認証)
  API-->>B: 302 → /login
  B->>API: GET /login
  API-->>B: 200 (login page, CSRF token in cookie)
  B->>API: POST /auth/login {username, password, csrf_token}
  API->>DB: users + Argon2id 検証
  alt admin
    API-->>B: 200 {next: 'totp_required'}
    B->>API: POST /auth/totp {code}
  end
  API->>DB: sessions INSERT
  API-->>B: 200 Set-Cookie: session_id, Location: /
  B->>API: GET / (認証済)
  API-->>B: 200 (search home, empty results)
```

**レスポンス形状**:
```json
// POST /auth/login OK
{"user_id": 42, "display_name": "Alice", "is_admin": false, "next": null}
// POST /auth/login NG
{"error": "invalid_credentials", "retry_after_ms": null}
```

### 6.2 検索ホーム → 結果一覧 → ファイル詳細

```mermaid
sequenceDiagram
  participant B as Browser
  participant API
  B->>API: GET /search-feature?query=A機能&facet[]=project_label
  API-->>B: 200 SearchResponse
  Note over B: 一覧画面表示
  B->>API: GET /search-feature?...&cursor=<opaque>
  API-->>B: 200 SearchResponse (次ページ)
  B->>API: GET /evidence?file_id=123
  API-->>B: 200 EvidenceResponse
```

**SearchResponse 形状**:
```json
{
  "files": [
    {
      "file_id": 123,
      "source_path": "\\\\10.100.100.100\\work\\design\\A機能_設計_v3.xlsx",
      "target_root_label": "team-A",
      "representative_file": true,
      "variants": [{"file_id": 122, "source_path": "..._v2.xlsx"}],
      "variants_total": 2,
      "score": 0.82,
      "score_components": {"tfidf": 0.7, "recency": 0.9, "folder_kind": 1.0, "project_relevance": 0.5},
      "snippet": "...A機能の処理は...",
      "matched_via": "canonical",
      "modified_at": 1700000000000,
      "classifier_category": "design",
      "warnings": []
    }
  ],
  "total": 200,
  "has_more": true,
  "cursor": "opaque-token-xxxx",
  "facets": {
    "project_label": {"team-A": 80, "team-B": 50, "archive-2025": 70},
    "period": {"2024": 30, "2025": 170},
    "file_type": {".xlsx": 100, ".md": 100},
    "feature_category": {"requirements": 40, "design": 80, "implementation": 50, "test": 30, "other": 0}
  }
}
```

### 6.3 結果一覧 → 影響範囲調査

```mermaid
sequenceDiagram
  participant B as Browser
  participant API
  B->>API: GET /impact-analysis?feature=42
  API-->>B: 200 ImpactResponse
  Note over B: タブ切替で詳細ファイル表示
  B->>API: GET /evidence?file_id=234
  API-->>B: 200 EvidenceResponse
```

**ImpactResponse 形状**:
```json
{
  "feature_id": 42,
  "canonical_name": "A機能",
  "co_occurring_features": [
    {"feature_id": 47, "canonical_name": "B機能", "score": 0.81,
     "reason": "same_file:5, same_folder:3"}
  ],
  "categorized": {
    "requirements": [...],
    "design": [...],
    "implementation": [...],
    "test": [...],
    "other": []
  },
  "archived": [...],
  "has_more": false,
  "cursor": null
}
```

### 6.4 結果一覧 → フォルダ詳細

```mermaid
sequenceDiagram
  participant B as Browser
  participant API
  B->>API: GET /folder-profile?folder_id=9
  API-->>B: 200 FolderProfileResponse
  B->>API: GET /feature-projects?feature=42
  API-->>B: 200 ProjectsResponse
```

**FolderProfileResponse**:
```json
{
  "folder_id": 9,
  "folder_path": "\\\\10.100.100.100\\work\\design",
  "folder_type": "design",
  "is_old_archive": false,
  "representative_file": {"file_id": 123, "source_path": "..."},
  "feature_summary": [{"feature_id": 42, "mention_count": 12}],
  "warnings": []
}
```

### 6.5 管理者ログイン → ユーザ管理（step-up MFA 経路を含む / FD2-C1）

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as API + AuthNMiddleware
  participant SU as StepUpService
  participant DB as SQLite
  participant AUD as AuditQueue

  Note over B,DB: フェーズ 1: 初回ログイン + TOTP（last_totp_at セット）
  B->>API: POST /auth/login {admin creds}
  API-->>B: 200 {next:'totp_required'}
  B->>API: POST /auth/totp {code}
  API->>SU: record_totp_verification(user_id, now)
  SU->>DB: UPDATE sessions SET last_totp_at=now, step_up_verified_at=now
  SU->>AUD: enqueue(action='totp_verified')
  API-->>B: 200 Set-Cookie

  Note over B,DB: フェーズ 2: ユーザ管理画面（参照は step-up 不要）
  B->>API: GET /admin/users
  API-->>B: 200 UserListResponse

  Note over B,DB: フェーズ 3a: 5 分以内の操作 → そのまま通過（AC-46 ポジティブ）
  B->>API: POST /admin/users {sid, username, ...}
  API->>SU: verify_grace(user_id, now)
  SU->>DB: SELECT last_totp_at FROM sessions ...
  SU-->>API: True (例: 経過 4 分)
  API->>DB: users INSERT + acl_warmup_job enqueue
  API->>AUD: enqueue(action='admin_user_add', allowed=true)
  API-->>B: 201 UserResponse

  Note over B,DB: フェーズ 3b: 5 分超過 → 401 step_up_mfa_required（AC-45 ネガティブ）
  B->>API: POST /admin/users (5 分超過後)
  API->>SU: verify_grace(user_id, now)
  SU-->>API: False
  API->>AUD: enqueue(action='step_up_mfa_required', allowed=false)
  API-->>B: 401 {"error":"step_up_mfa_required","action":"admin_user_add","retry_after":0}

  Note over B,DB: フェーズ 4: step-up モーダル → TOTP 再入力 → 元操作再試行
  B->>B: step-up モーダル表示（モーダル上で TOTP 入力）
  B->>API: POST /auth/step-up {code}
  API->>SU: TOTP 検証 + record_totp_verification(user_id, now)
  SU->>DB: UPDATE sessions SET last_totp_at=now, step_up_verified_at=now
  SU->>AUD: enqueue(action='totp_verified')
  API-->>B: 200 {granted:true, remaining_seconds:300}
  B->>API: POST /admin/users {sid, username, ...} (再試行)
  API->>SU: verify_grace(user_id, now)
  SU-->>API: True
  API->>DB: users INSERT
  API-->>B: 201 UserResponse

  Note over B,DB: フェーズ 5: 監査ログ閲覧も step-up 必須（FR-34 v0.9 拡張）
  B->>API: GET /admin/audit-log?cursor=...
  API->>SU: verify_grace(user_id, now)
  alt grace 内
    SU-->>API: True
    API-->>B: 200 AuditLogResponse
  else grace 外
    SU-->>API: False
    API-->>B: 401 {"error":"step_up_mfa_required","action":"admin_audit_view"}
  end
```

**`POST /admin/users` 形状**:
```json
// Request
{"username":"bob", "display_name":"Bob", "sid":"S-1-5-21-...", "password":"<initial>", "is_admin": false}
// Response 201
{"user_id":99, "status":"active", "acl_warmup_eta_ms": 30000}
```

**`POST /auth/step-up` 形状（FD2-C1 新規）**:
```json
// Request
{"code": "123456"}
// Response 200 (成功)
{"granted": true, "remaining_seconds": 300, "last_totp_at": 1715670000000}
// Response 401 (TOTP 不一致)
{"error": "invalid_totp", "remaining_attempts": 2}
// Response 403 (3 回連続失敗でロック)
{"error": "locked_out", "locked_until": 1715670900000}
```

**Cancel 時の状態保証（FD2-C1 / AC-45 / §11.5.2）**:
- step-up モーダルの Cancel ボタン押下時、`/auth/step-up` には POST しない（クライアント側で閉じるのみ）。
- `failed_login_count` 不変、`last_totp_at` 不変。元 dialog（ユーザ追加モーダル等）は閉じる。
- 元操作の API レスポンス `401 step_up_mfa_required` は既に返却済（再試行は次のクリックから）。

---

## 7. audit_log 非同期キュー設計

### 7.1 設計目標

- API レスポンス前に「キューに乗ったこと」を保証
- 永続化は 100ms 遅延を許容（hash chain は writer 側で直列）
- 100 同時 `/ask` でも hash chain 計算がレスポンスを阻害しない
- サービス停止時の graceful flush

### 7.2 コンポーネント

```mermaid
graph LR
  H[API Handler] -->|enqueue| Q[asyncio.Queue maxsize=10000]
  Q -->|drain 100ms| W[AuditWriter Task]
  W -->|BEGIN IMMEDIATE| DB[(audit_log)]
  W -->|hash chain| Anchor[anchor sync 60s]
```

```python
# src/feature_locator/audit/queue.py
import asyncio
from dataclasses import dataclass

@dataclass(frozen=True)
class AuditEvent:
    user_id: int | None
    sid: str | None
    action: str
    resource_type: str | None
    resource_id: int | None
    allowed: bool
    via_obo: bool
    query_hash: str | None
    ip_address: str | None
    ts_enqueued: int
    error_code: str | None

class AuditWriterQueue:
    def __init__(self, maxsize: int = 10_000):
        self._q: asyncio.Queue[AuditEvent] = asyncio.Queue(maxsize=maxsize)

    def enqueue(self, ev: AuditEvent) -> None:
        try:
            self._q.put_nowait(ev)
        except asyncio.QueueFull:
            # NFR-S-12 fail-closed: 監査欠落を防ぐため呼出元で 503 を返す
            raise AuditQueueFull("audit queue full")

    async def drain(self, max_batch: int = 500) -> list[AuditEvent]:
        items = []
        try:
            for _ in range(max_batch):
                items.append(self._q.get_nowait())
        except asyncio.QueueEmpty:
            pass
        return items
```

```python
# src/feature_locator/audit/writer.py
class AuditWriter:
    """単一タスク writer。last_row_hash を in-memory にキャッシュし、毎バッチで DB を叩かない (FD-M5)。

    DB 接続は role='audit_writer' で busy_timeout=30000、本 writer 専用。
    anchor sync ジョブは role='audit_reader' (query_only=ON) で別接続を取り、本 writer と並走可能。

    **FD2-M5: 単一起動の物理担保**
    - `state/audit/writer.lock` を msvcrt.locking (Windows) もしくは fcntl.flock (cross-platform) で排他取得
    - supervisor 二重起動時は 2 番目を起動拒否（exit code 75 / EX_TEMPFAIL）
    - 起動時に既存 lock を検証、stale lock（PID 不在 + mtime > 30 秒経過）はクリーンアップ後に再取得
    - これにより `_last_row_hash` in-memory キャッシュの「writer 単一」前提を OS レベルで担保
    """
    LOCK_PATH = 'state/audit/writer.lock'
    STALE_LOCK_TIMEOUT_SEC = 30

    def __init__(self, queue: AuditWriterQueue, db_conn, clock: Clock, hash_key: bytes,
                 fs: FileSystem):
        self.queue = queue
        self.db = db_conn                   # role='audit_writer'
        self.clock = clock
        self.hash_key = hash_key
        self.fs = fs
        self._last_row_hash: str | None = None    # FD-M5: in-memory キャッシュ
        self._stopping = False
        self._lock_handle = None                  # FD2-M5: ファイルロックハンドル

    def _acquire_writer_lock(self) -> None:
        """FD2-M5: AuditWriter 単一起動を OS レベルで物理担保。"""
        # (1) stale lock 検証
        if self.fs.exists(self.LOCK_PATH):
            lock_age = self.clock.now() - self.fs.stat(self.LOCK_PATH).modified_at
            holder_pid = int(self.fs.read_bytes(self.LOCK_PATH).decode() or '0')
            if lock_age > self.STALE_LOCK_TIMEOUT_SEC and not pid_alive(holder_pid):
                logger.warning('stale_audit_writer_lock', age=lock_age, pid=holder_pid)
                self.fs.atomic_write(self.LOCK_PATH, b'')  # truncate
            else:
                # 別プロセスが活きている → 起動拒否
                raise AuditWriterAlreadyRunning(pid=holder_pid)
        # (2) 自プロセスの PID を書き込み + 排他ロック
        self._lock_handle = open(self.LOCK_PATH, 'w')
        try:
            if sys.platform == 'win32':
                import msvcrt
                msvcrt.locking(self._lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as e:
            raise AuditWriterAlreadyRunning() from e
        self._lock_handle.write(str(os.getpid()))
        self._lock_handle.flush()

    def _release_writer_lock(self) -> None:
        if self._lock_handle:
            try:
                if sys.platform == 'win32':
                    import msvcrt
                    msvcrt.locking(self._lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self._lock_handle.close()
                self._lock_handle = None

    async def run_forever(self, interval_ms: int = 100):
        # FD2-M5: 排他ロック取得（失敗時は AuditWriterAlreadyRunning で exit 75）
        self._acquire_writer_lock()
        try:
            # FD-M5: 起動時のみ DB から last_row_hash を取得（writer は単一タスクなので以降キャッシュ可）
            self._last_row_hash = self.db.fetch_last_row_hash() or '0' * 64

            while not self._stopping:
                batch = await self.queue.drain()
                if batch:
                    self._write_batch(batch)
                await asyncio.sleep(interval_ms / 1000)
            # graceful shutdown: 残りを flush
            await self._final_flush()
        finally:
            self._release_writer_lock()

    def _write_batch(self, batch: list[AuditEvent]):
        with self.db.begin_immediate():
            prev_hash = self._last_row_hash                 # FD-M5: DB ではなくキャッシュ参照
            for ev in batch:
                canonical = self._canonical(ev)
                row_hash = sha256(
                    self.hash_key + prev_hash.encode() + canonical.encode()
                ).hexdigest()
                self.db.execute(
                    "INSERT INTO audit_log(...,prev_hash,row_hash,ts) VALUES (...,?,?,?)",
                    (..., prev_hash, row_hash, self.clock.now())
                )
                prev_hash = row_hash
            # COMMIT 成功後にキャッシュ更新
            self._last_row_hash = prev_hash

    def _on_db_error_invalidate_cache(self):
        # 書込失敗時は次回 run_forever 起動時に DB から再読込
        self._last_row_hash = None
```

#### 7.2.1 anchor sync の接続分離（FD-M5）

`AnchorSyncJob` は AuditWriter とは **別の DB 接続**（`role='audit_reader'`、`PRAGMA query_only=ON`）で動作し、`SELECT audit_id, row_hash FROM audit_log ORDER BY audit_id DESC LIMIT 1` を 60 秒毎に発行して外部 anchor に同期する。

接続分離のメリット:
- writer の `BEGIN IMMEDIATE` 中も anchor sync の SELECT が WAL モードで並走可能。
- writer のロック競合に anchor sync が巻き込まれない（busy_timeout=30s 内で完結）。
- anchor sync が外部 API 失敗で長時間ブロックされても writer は無影響。
- PRAGMA 設定は §3.7.1 を参照。

### 7.3 失敗時挙動

| 状態 | 動作 |
|---|---|
| キュー full | `enqueue` で例外 → ハンドラが 503 を返す（NFR-S-12） |
| DB ロック | `begin_immediate` で `busy_timeout=5s` 待機、超過時はバッチ保持し次回再試行 |
| プロセス停止 | `run_forever` ループ中断時、残バッチを同期 flush。flush 失敗時は `state/audit/.pending.jsonl` に退避し、次回起動時に読み戻し |
| anchor sync 失敗 | リトライ、3 回失敗で警告ログ + `audit_meta_log.status='fail'` |

---

## 8. ACL コールドスタート対策（thundering herd 回避）

### 8.1 問題定義

サーバ再起動直後、L1 Bitmap は空。100 ユーザが同時にログインしてクエリを叩くと、同一 SID の Bitmap を 100 並列で再構築しに行き、L2/SQLite に過負荷がかかる（thundering herd）。

**ADR-015 (snapshot 非採用) との関係**: 起動高速化のために L1 Bitmap のディスクスナップショットを採用する案は ADR-015 で却下している（理由: ACL 変更との整合性維持コスト > 起動時間短縮メリット）。したがって本章のコールドスタート対策は「snapshot に頼らず冷時 NFR-P-01 ≤ 2,000ms を達成する」ことが必須要件となる。§11.6.1 のベンチもこの前提で実施する。

### 8.2 対策アルゴリズム

```python
# domain/repositories/access_controlled_repo.py
class AccessControlledRepository:
    def __init__(self, ...):
        self._l1_cache: dict[str, BitMap] = {}
        self._l1_locks: dict[str, asyncio.Lock] = {}
        self._l1_inflight: dict[str, asyncio.Future] = {}
        # FD-M6 + FD2-M4: Semaphore(8) と sync/async mix の根拠
        # - 単一 Bitmap 構築の典型時間 ≈ 200ms (NFR-P-04)
        # - 8 並列で連続 100 件捌くと 100/8 * 200ms = 2,500ms 内に投入完了
        # - 8 並列 × 平均 25ms/件 = 200ms 上限 (NFR-P-04 と整合する別観点の試算)
        # - § 11.6.1 ベンチで p95 ≤ 2,000ms (NFR-P-01 冷時) を実証
        # - SQLite I/O は同期ブロッキングのため、_build_from_l2 内で asyncio.to_thread() で wrap
        #   （イベントループの GIL ブロックを回避、§8.2.1 参照）
        self._global_sem = asyncio.Semaphore(8)   # L2 並列度上限

    async def get_visible_file_ids(self, sid: str) -> BitMap:
        # (1) L1 hit
        bm = self._l1_cache.get(sid)
        if bm is not None and not self._is_expired(sid):
            return bm

        # (2) inflight 統合: 同一 SID 構築中なら結果を待ち合わせ
        inflight = self._l1_inflight.get(sid)
        if inflight is not None:
            return await inflight

        # (3) 自分が構築する側
        fut = asyncio.get_event_loop().create_future()
        self._l1_inflight[sid] = fut
        try:
            async with self._global_sem:           # L2 並列度 8 で制限
                bm = await self._build_from_l2(sid)
            self._l1_cache[sid] = bm
            fut.set_result(bm)
            return bm
        except Exception as e:
            fut.set_exception(e)
            raise
        finally:
            self._l1_inflight.pop(sid, None)
```

### 8.2.1 sync/async mix の整理（FD2-M4）

`AccessControlledRepository` は `async def` メソッドだが、SQLite ドライバ（pysqlite3）は同期ブロッキング I/O。これを正しくイベントループに乗せる方針:

```python
async def _build_from_l2(self, sid: str) -> BitMap:
    # SQLite 同期 I/O は asyncio.to_thread でスレッドプール委譲
    rows = await asyncio.to_thread(self._fetch_l2_rows_sync, sid)
    # CPU バウンド処理 (Bitmap マージ) は in-thread で OK（10ms 程度）
    return BitMap.from_rows(rows)

def _fetch_l2_rows_sync(self, sid: str) -> list[Row]:
    # 同期 SQLite 呼出
    return self.db.execute("SELECT file_id FROM acl_cache WHERE sid=? AND can_read=1", (sid,)).fetchall()
```

| パス | sync / async | 理由 |
|---|---|---|
| API ハンドラ | async | FastAPI / starlette のイベントループ |
| `get_visible_file_ids` | async | 上記 `_build_from_l2` を await |
| SQLite I/O (`execute` 等) | **sync**（`asyncio.to_thread` で wrap） | pysqlite3 は同期ドライバ。直接 await すると loop block |
| Bitmap マージ・スコアリング | sync (in-thread) | CPU バウンド、10ms 程度なので loop block 無視可 |
| LLM API 呼出 | async | httpx の async client |
| WFP / DPAPI 呼出 | sync (`asyncio.to_thread`) | pywin32 は同期 |

**性能予算**:
- 8 並列 × 平均 25ms/件 = **200ms 上限**（NFR-P-04 と整合）
- `asyncio.to_thread` のスレッドプールサイズは既定 (`min(32, cpu_count+4)`)、SQLite の `busy_timeout=5s` と併用で安全
- ベンチ §11.6.1 で「冷時 100 SID 同時 → p95 ≤ 2,000ms」を実証

### 8.3 雪崩対策の検証

| シナリオ | 期待挙動 |
|---|---|
| 同一 SID × 100 並列クエリ | 1 件のみが L2 を読みに行き、99 件は inflight Future を await（NFR-P-01 冷時 ≤ 2,000ms 内） |
| 100 個の異なる SID × 同時 | `_global_sem` で L2 並列度 8 に制限、残り 92 件は queue 待ち、最遅でも 2,000ms 内 |
| L2 自体が miss | `acl_cache` 再計算は **非同期** (NFR-P-11)、同期パスは `file_acls` 現在値で fallback、未知なら deny |
| L1 容量上限 1GB 超過 | LRU で破棄、新規構築要求も同じ inflight 統合経路を通る |

### 8.4 メトリクス

- `acl.l1.inflight_dedupes` (counter): inflight 統合で削減できた重複構築数
- `acl.l1.build_duration_ms` (histogram): 構築時間分布
- `acl.l2.semaphore_wait_ms` (histogram): セマフォ待機時間

---

## 9. 設定値詳細 (`config/default.yaml`)

各キーの **意味 / 型 / デフォルト / 妥当範囲 / 変更影響** を一覧化する。

### 9.1 `scan.*`

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `scan.target_roots[].path` | str | (必須) | 絶対パス / UNC | スキャン対象。書込権限を持たないこと |
| `scan.target_roots[].label` | str | (必須) | 1〜32 文字 | FR-30 プロジェクト識別。レスポンスに露出 |
| `scan.target_roots[].backend` | enum | (必須) | `local_fs / unc / sharepoint(将来)` | StorageBackend 種別 |
| `scan.network.timeout_seconds` | int | 30 | 5〜300 | UNC アクセス 1 ファイルあたりのタイムアウト |
| `scan.network.retry_count` | int | 3 | 0〜10 | リトライ回数 |
| `scan.network.on_unreachable` | enum | `skip_and_log` | `skip_and_log / fail` | 不到達ルートの扱い |
| `scan.network.circuit_breaker_threshold` | int | 10 | 1〜100 | 連続失敗数の閾値 |
| `scan.include_extensions` | list[str] | `[".xlsx",...]` | - | 対象拡張子。これ以外はスキップ |
| `scan.exclude_dirs` | list[str] | `[".git",...]` | - | 除外ディレクトリ名 |
| `scan.old_archive_keywords` | list[str] | `["old",...]` | - | `is_old_archive=1` を立てるキーワード |
| `scan.max_file_mb` | int | 50 | 1〜500 | これを超えるファイルは変換スキップ |

### 9.2 `auth.*`

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `auth.mode` | enum | `self_hosted` | `self_hosted` のみ (PoC) | IdP 連携は将来 |
| `auth.password_hash` | enum | `argon2id` | `argon2id` のみ | 他は禁止 |
| `auth.session_ttl_minutes` | int | 60 | 5〜480 | セッション有効期間 |
| `auth.totp_required_for_admin` | bool | true | - | false 化は監査却下リスク |
| `auth.lockout_threshold` | int | 5 | 3〜20 | 連続失敗でロック |
| `auth.lockout_duration_seconds` | int | 900 | 60〜3600 | ロック解除までの待機 |
| `auth.step_up_ttl_seconds` | int | 300 | **300 固定** | **FD2-C1 / FR-34 / NFR-S-26**: step-up MFA セッション TTL（5 分）。NFR-S-26 で固定値、rolling 非採用 |
| `auth.step_up_required_actions` | list[str] | `["admin_user_add","admin_user_disable","admin_totp_reset","admin_audit_view","dict_business_edit"]` | 同左 (FR-34 v0.9 拡張) | **FD2-C1**: step-up 必須の管理操作リスト。FR-34 v0.9 で `admin_audit_view`（監査ログ閲覧）が追加。本リストは StepUpService.is_required_action(action) で参照 |
| `auth.step_up_max_attempts` | int | 3 | 1〜5 | step-up モーダル内 TOTP 入力の連続失敗許容回数。超過で `users.status='locked'` + `step_up_locked` audit |

### 9.3 `acl.*`

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `acl.source` | enum | `ntfs` | `ntfs` のみ (PoC) | AclProvider 種別 |
| `acl.granularity` | list[str] | `["file","feature"]` | 同左 | 変更不可 |
| `acl.sync_strategy` | enum | `hybrid` | `hybrid` のみ | push + pull verify |
| `acl.l1_cache_ttl_seconds` | int | 300 | 60〜600 | L1 Bitmap TTL。NFR-R-05 と一致 |
| `acl.l2_cache_ttl_seconds` | int | 900 | 300〜3600 | L2 acl_cache TTL |
| `acl.fail_mode` | enum | `closed` | `closed` のみ | NFR-S-12 |
| `acl.dpapi_scope` | enum | `machine` | `machine` のみ | NFR-S-23 |
| `acl.pull_verify_mode` | enum | `async` | `sync / async` | NFR-P-11 |
| `acl.sid_reuse_purge_sla_seconds` | int | 30 | 5〜60 | NFR-S-22 |
| `acl.drift_job_interval_hours` | int | 24 | 1〜168 | §4.1.2 drift 検知ジョブ間隔（FR-20）|
| `acl.drift_job_batch_size` | int | 5000 | 100〜50000 | §4.1.2 1 回あたり最大件数 |
| `acl.svc_account_sid` | str | (必須) | Windows SID 形式 | feature-locator-svc サービスアカウントの SID（§1.2.1 / NFR-S-16）|
| `acl.pragma_settings.journal_mode` | str | `WAL` | `WAL` のみ | §3.7.1（NFR-S-16 物理隔離と整合）|
| `acl.pragma_settings.foreign_keys` | str | `ON` | `ON` のみ | §3.7.1 |
| `acl.pragma_settings.busy_timeout_app_ms` | int | 5000 | 1000〜30000 | §3.7.1 app 接続 |
| `acl.pragma_settings.busy_timeout_audit_ms` | int | 30000 | 5000〜120000 | §3.7.1 audit_writer 接続 |
| `acl.pragma_settings.cache_size_kb` | int | -64000 | -1000〜-1048576 | §3.7.1（負値で KB 単位）|

### 9.4 `search.*`

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `search.default_limit` | int | 20 | 5〜100 | NFR-Q-01 |
| `search.max_limit` | int | 100 | 20〜500 | 1 レスポンス上限 |
| `search.min_score_threshold` | float | 0.3 | 0.0〜1.0 | AC-10.4 |
| `search.ranking_weights.tfidf` | float | 0.5 | 0.0〜1.0 | 合計 1.0 に正規化 |
| `search.ranking_weights.recency` | float | 0.2 | 同上 | - |
| `search.ranking_weights.folder_kind` | float | 0.15 | 同上 | - |
| `search.ranking_weights.project_relevance` | float | 0.15 | 同上 | - |
| `search.ranking_auto_normalize` | bool | true | - | false で警告ログ |
| `search.recency_tau_days` | int | 90 | 7〜365 | s_recency の τ |
| `search.facets` | list[str] | 4 件 | NFR-Q-06 4 種 | - |
| `search.folder_kind_prior` | dict[str,float] | `{design:1.0, requirements:0.95, impl:0.85, test:0.7, other:0.4}` | 各値 0.0〜1.0 | §4.4 で参照。値変更時は再ランクが必要だが DDL 変更不要 (Minor 対応) |

### 9.5 `representative_file.*`

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `edit_distance_threshold` | int | 3 | 1〜5 | AC-10.2 |
| `prefix_match_chars` | int | 2 | 1〜5 | AC-10.2 補正 |
| `weight_recency` | float | 0.6 | 0.0〜1.0 | + weight_naming = 1.0 |
| `weight_naming` | float | 0.4 | 同上 | - |
| `naming_rank` | list[str] | `["_最新",...]` | - | 配列順がランクスコアに反映 |

### 9.6 `classifier.*`

| キー | 型 | デフォルト | 意味 / 影響 |
|---|---|---|---|
| `classifier.enabled` | bool | true | false 時は all `other` |
| `classifier.dictionary_version` | int | 1 | 変更時 `feature_mentions.classifier_version` 突合 + 再分類ジョブ |
| `classifier.rebuild_on_version_change` | bool | true | NFR-O-05 |
| `classifier.general_layer.*` | dict | (省略) | リポジトリ管理 |
| `classifier.business_layer_store` | path | `state/dict/business.dpapi` | DPAPI 保護下、管理者操作 + 監査記録。**v1.0**: 書込トリガは FR-35 AI 自動発見ジョブ + 管理者承認（step-up MFA 必須）。業務担当者ヒアリングは廃止 |

### 9.7 `llm.*` / `egress.*`

| キー | 型 | デフォルト | 意味 / 影響 |
|---|---|---|---|
| `llm.mode` | enum | `external` | `external / embedded / none` |
| `llm.adapter` | str | `azure_openai` | LLMAdapter 種別 |
| `llm.endpoint_env` | str | `AZURE_OPENAI_ENDPOINT` | 環境変数名（値はランタイム解決） |
| `llm.api_key_env` | str | `AZURE_OPENAI_API_KEY` | DPAPI 保護下に置く想定 |
| `llm.deployment` | str | `gpt-4o` | Azure deployment name |
| `egress.enforcement` | enum | `wfp_strict` | `wfp_strict` 以外は本番で却下 |
| `egress.allowed_fqdns` | list[str] | tenant 別 | ワイルドカード禁止 |
| `egress.allowed_ip_ranges` | list[str] | CIDR | Azure 公開 IP |
| `egress.certificate_pinning` | bool | true | **false は起動時にエラーで拒否**（FD-M8、§9.7.1 参照）|
| `egress.fail_closed` | bool | true | false は本番非推奨。FD-M8 と組み合わせ起動時拒否対象 |

#### 9.7.1 起動時 egress 検証（FD-M8）

`api/lifespan.py` の startup イベントで以下 5 項目を順に検証し、いずれか失敗で **プロセス起動を拒否**（exit code 78 / EX_CONFIG）。WFP プリフライト（アーキ §2.3）と同等の早期失敗を機能設計層でも保証する。

1. `egress.certificate_pinning == true`（**false なら起動拒否、FD-M8 主目的**）
2. `egress.fail_closed == true`
3. `egress.enforcement == 'wfp_strict'`
4. `egress.allowed_fqdns` 非空、ワイルドカード `*` 含まない
5. WFP プリフライト OK（OS 層との二重防御、アーキ §2.3）

`StartupRejected` 例外で `logging_setup` が CRITICAL ログを出力し、プロセスは exit code 78 で終了。systemd / Windows サービス側は再起動ループに入らないよう backoff を構成。

クロスリファレンス: §11.5 障害注入シナリオ #3「DPAPI 復号失敗 → 起動拒否」と同じ fail-fast パターン。

### 9.8 `audit.*`

| キー | 型 | デフォルト | 意味 / 影響 |
|---|---|---|---|
| `audit.enabled` | bool | true | false 化は監査却下 |
| `audit.hash_chain` | bool | true | NFR-S-13 |
| `audit.queue_max_size` | int | 10000 | §7、超過時 503 |
| `audit.writer_interval_ms` | int | 100 | §7 |
| `audit.anchor_sync_interval_seconds` | int | 60 | 外部 anchor 周期 |
| `audit.retention_days` | int | 365 | - |
| `audit.hmac_key_store` | path | `state/audit/.hmac_key.dpapi` | DPAPI 保護下に HMAC 鍵を保管 (Minor 対応)。Genesis prev_hash `'0' * 64` の hash chain 起点を改竄不能にする。鍵ローテーション時は audit_meta_log に `action='hmac_key_rotated'` を記録 |
| `audit.hmac_key_dpapi_scope` | enum | `machine` | `machine` のみ | DPAPI スコープ（NFR-S-23 と整合）|

### 9.9 `copy_event.*`（FR-28）

| キー | 型 | デフォルト | 妥当範囲 | 意味 / 影響 |
|---|---|---|---|---|
| `copy_event.drive_map` | dict[str,str] | `{}` | UNC prefix → ドライブレター | §4.9 mapped_drive 形式の変換ルール（例: `{"\\\\10.100.100.100\\work": "Z:\\"}`）|
| `copy_event.explorer_launch_enabled` | bool | false | - | Q-11 best-effort、Phase 2 |

---

## 10. エラーハンドリング戦略

### 10.1 エラー分類

| HTTP | エラーコード | 発生条件 | 内部情報露出 |
|---|---|---|---|
| 400 | `invalid_request` | バリデーション失敗 | 安全範囲（フィールド名のみ） |
| 401 | `unauthenticated` / `mfa_required` / **`step_up_mfa_required`** | セッション無し / TOTP 未入力 / **step-up TTL 超過 (FD2-C1)** | なし（action 名は露出可）|
| 403 | `access_denied` | ACL 拒否 / SID 未マップ / OBO 不正（**単一コード**に統一、Minor 対応） | **絶対なし**（404 と区別しない） |
| 404 | `not_found` | リソース不在（可視ユーザのみ） | 安全範囲 |
| 429 | `rate_limited` | レート超過 | retry-after のみ |
| 500 | `internal_error` / `answer_validation_failed` | LLM 検証失敗等 | なし |
| 503 | `service_unavailable` | ACL ストア障害 / audit queue full | なし |

### 10.2 例外マッピング

```python
# api/middleware/error_handler.py
ERROR_MAP = {
    AclStoreUnavailable: (503, 'service_unavailable'),
    AuditQueueFull:      (503, 'service_unavailable'),
    # Minor 対応: SidUnmapped / AccessDenied / InvalidObo を access_denied 単一に集約
    SidUnmapped:         (403, 'access_denied'),
    AccessDenied:        (403, 'access_denied'),
    AnswerValidationFailed: (500, 'answer_validation_failed'),
    InvalidObo:          (401, 'unauthenticated'),
    LockedOut:           (401, 'unauthenticated'),
    SessionExpired:      (401, 'unauthenticated'),
    InvalidQuery:        (400, 'invalid_request'),
    # FD2-C1: step-up MFA 専用
    StepUpRequired:      (401, 'step_up_mfa_required'),
}

# FD2-C1: step_up_mfa_required は body に action と retry_after を含める（特殊形）
def serialize_step_up_required(exc: StepUpRequired) -> dict:
    return {
        "error": "step_up_mfa_required",
        "action": exc.action,
        "retry_after": 0,           # 即座に再入力可
    }
```

### 10.3 サイドチャネル抑制

| 観点 | 実装 |
|---|---|
| エラーボディ統一 | テンプレート `{"error":"<code>"}` のみ。フィールド数固定 |
| 応答時間 | NFR-S-17 50ms 内に正規化（dummy delay、§10.3.1） |
| ヘッダ | `X-Total-Count` / `Server` 等を含めない |
| ログ | エラー詳細は内部ログのみ、レスポンスに転載しない |

#### 10.3.1 dummy delay の実装パターン（FD2-M6 / NFR-S-17 / AC-02.3）

| 項目 | 値 / 方式 |
|---|---|
| **方式** | 正常系応答時間の **p50 を起点に、可視率に依存しない固定遅延 50ms を加算**。可視率に依存して時間配分を変えると逆にサイドチャネルを生むため、**応答時間が p50+50ms より短ければ pad、長ければそのまま** の片側パディング |
| **計測タイマー** | Windows `QueryPerformanceCounter`（高分解能 ≤ 1μs）を C 拡張ラッパ `time.perf_counter_ns` 経由で取得 |
| **計測オーバヘッド** | **rdtsc/QPC 自体は 1μs 以下**。計測 100 回の標準偏差 < 0.5μs（測定誤差は無視可） |
| **pad アルゴリズム** | `target_ms = p50_ms + 50`; `delay_ms = max(0, target_ms - elapsed_ms)`; `await asyncio.sleep(delay_ms / 1000)` |
| **p50 の更新頻度** | 起動時に `acl.p50_cache.warm` で初期化、以降 60 秒ごとに `metrics.search.p50` ヒストグラムから更新 |
| **検証方式** | AC-02.3 / §11.5.1 で **3 母集団（可視率 0/50/100%）× 各 100 サンプル × p95 差 ≤ 50ms** |
| **境界条件** | `elapsed_ms > target_ms` の場合は pad 0。これにより遅延上限が暴走しない（NFR-P-01 600ms 内維持）|
| **タイマー精度劣化時** | Windows でタスクマネージャの「タイマー解像度」が荒い場合、`timeBeginPeriod(1)` で 1ms 精度を確保（プロセス起動時に一度だけ）|

```python
# api/middleware/sidechannel_pad.py
class SideChannelPadMiddleware:
    def __init__(self, p50_ms_provider, fixed_pad_ms: int = 50):
        self._p50_ms = p50_ms_provider     # 60 秒ごとに更新
        self._fixed_pad_ms = fixed_pad_ms

    async def __call__(self, req, call_next):
        t0 = time.perf_counter_ns()
        resp = await call_next(req)
        elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000
        target_ms = self._p50_ms() + self._fixed_pad_ms
        delay_ms = max(0.0, target_ms - elapsed_ms)
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000)
        return resp
```

クロスリファレンス: §11.5.1 サイドチャネル検証ケース（AC-02.3 専用）で本実装の効果を検証。

---

## 11. テスト戦略

### 11.1 テストレイヤ

| レイヤ | 対象 | フレームワーク | 目標カバレッジ |
|---|---|---|---|
| 単体 | `AccessControlledRepository` / Domain Services | pytest + hypothesis | 行 95% / 分岐 90% (NFR-M-05) |
| 単体 | Application Layer | pytest | 行 80% |
| 結合 | Repository + SQLite (in-memory) | pytest | - |
| 認可ネガティブ | API ハンドラ × 認可 **58** ケース（50 + step-up 8、FD2-C1） | pytest | 100% pass (NFR-M-06) |
| E2E | pairwise マトリクス | pytest + httpx | PR 毎 30 分 (NFR-M-07) |
| E2E 全網羅 | フル ACL マトリクス | pytest 夜間 | nightly cron |
| 障害注入 | 8 シナリオ | pytest monkeypatch | 月次 CI (NFR-M-09) |

### 11.2 Port のモック化（テストフック契約 NFR-M-11）

```python
# tests/fakes/fake_storage_backend.py
class FakeStorageBackend(StorageBackend):
    label = 'fake'
    def __init__(self, files: list[RemoteFile]):
        self._files = files
        self._fail_mode: str | None = None
    def iter_files(self, root: str):
        if self._fail_mode == 'unreachable':
            raise NetworkUnreachable()
        return iter(self._files)
    def simulate_failure(self, mode: str) -> None:
        self._fail_mode = mode
```

同様に `FakeSearchEngine` / `FakeLLMAdapter` / `FakeNtfsAclProvider`（具象だが pywin32 を呼ばない実装）を用意。

### 11.3 決定論性の確保（Clock / Random / FileSystem Port）

```python
# tests/fakes/fake_clock.py
class FakeClock(Clock):
    def __init__(self, initial: float):
        self._t = initial
    def now(self) -> float: return self._t
    def advance(self, sec: float): self._t += sec
```

レスポンスの `cursor` / `session_id` 値はテストで決定論的に再現可能。

### 11.3.1 分類器 gold-set 運用（F1 ≥ 0.7 / FD-M3）

| 項目 | 内容 |
|---|---|
| 格納場所 | `tests/fixtures/classifier_goldset.yaml`（1 件 = `{path, expected_category, source: "manual"|"reviewed_log"}`）|
| サイズ | 初期 500 件、半年ごとに 200 件追加 |
| split | train 80% / eval 20%（`random.Random(seed=20260514).shuffle` で決定論的）|
| F1 算出 | `scripts/eval_classifier.py --goldset tests/fixtures/classifier_goldset.yaml --split eval` がマクロ F1 / カテゴリ別 F1 を出力 |
| CI 必須通過 | `pytest tests/classifier_test.py::test_f1_threshold` が `macro_f1 >= 0.7` を assert |
| 辞書更新時 | `classifier.dictionary_version` を上げる PR では F1 が前バージョンを下回らないことも追加検証（`test_f1_no_regression`）|
| gold-set 更新 | 監査ログから誤分類サンプルを抽出 → 人手レビュー → PR で追加（`source: reviewed_log`）|

### 11.4 認可ネガティブテスト 58 ケースの分類（50 + step-up 8 / FD2-C1）

| カテゴリ | 件数目安 | 代表ケース |
|---|---|---|
| 未認証 | 8 | 全エンドポイントで 401 |
| 不可視 file_id 直叩き | 8 | 403 統一、404 と区別なし |
| 不可視 feature_id | 6 | similar/impact での漏洩なし |
| OBO 改ざん | 6 | サービストークン単独で 401 |
| SID 未マップ | 4 | 全 API で 403 |
| サイドチャネル | 8 | 応答時間 / ボディサイズ / cursor |
| LLM 経路 | 6 | embedded pre/post-condition |
| 管理者専用 | 4 | TOTP 未入力 / 一般ユーザの admin API 拒否 |
| **step-up MFA（FD2-C1）** | **8** | **§11.5.2 参照: TTL 境界 / Cancel / lockout / 並行操作 / audit / clock モック** |

### 11.5 障害注入 8 シナリオ (NFR-M-09)

| # | シナリオ | 期待振る舞い | pytest フィクスチャ（仮）|
|---|---|---|---|
| 1 | UNC 断 | 該当ルートのみ skip、他継続、ヘルスチェックに反映 | `fixture_unc_disconnect` |
| 2 | ACL ストア障害 | 全クエリ 503 (Fail Closed) | `fixture_acl_store_failure` |
| 3 | DPAPI 復号失敗 | サービス起動拒否 (fail-closed) | `fixture_dpapi_decrypt_fail` |
| 4 | OBO 改ざん | 401、ハンドラ未到達 | `fixture_tampered_obo` |
| 5 | TOCTOU | final_access_check で除外、レスポンスに含まれない | `fixture_toctou_revoke_mid_flight` |
| 6 | L1 Bitmap 汚染 | inflight 統合で他 SID への漏洩なし、定期 invalidate | `fixture_l1_bitmap_poison` |
| 7 | SID 再利用 | 30 秒以内に Bitmap purge、新規可視集合反映 | `fixture_sid_reuse_purge` |
| 8 | NTFS 評価例外 + DB ロック競合 | busy_timeout → fail-closed 503 | `fixture_ntfs_exc_with_db_lock` |

#### 11.5.1 /similar-features サイドチャネル検証（AC-02.3 / FD-C5）

```
test_similar_features_no_sidechannel():
    # baseline: 公開機能のみで構成された world
    response_a = call('/similar-features?feature=42', user='alice')

    # 機密追加: alice に見えない機能 999 を similarity 上位に挿入
    seed_feature_similarity(left=42, right=999, similarity=0.95)

    response_b = call('/similar-features?feature=42', user='alice')

    # 件数・順序・スコアが完全一致することを assert
    assert response_a.total == response_b.total
    assert [(e.feature_id, e.score) for e in response_a.entries] == \
           [(e.feature_id, e.score) for e in response_b.entries]
    # 応答時間差 ≤ 50ms (NFR-S-17)
    assert abs(response_a.elapsed_ms - response_b.elapsed_ms) <= 50
```

検証観点:
- (1) 機密追加で `total` が変化しない（候補生成段階で visible_features に絞っているため）
- (2) `entries[]` の `feature_id` 順序と `score` 値が完全一致
- (3) 応答時間差 ≤ 50ms（NFR-S-17）
- (4) FacetAggregator 経由でも同様（§4 / 別ケース `test_search_feature_no_sidechannel`）

#### 11.5.2 step-up MFA テスト 8 件（FD2-C1 / FR-34 / NFR-S-26 / AC-45 / AC-46）

新規ケース 8 件を `tests/integration/test_step_up_mfa.py` に追加。

| # | テスト名 | Given / When / Then | 主要 assert |
|---|---|---|---|
| 1 | `test_step_up_grace_within_ttl` | Eve が 4 分前 TOTP 入力済 → `POST /admin/users` | 200 OK、TOTP 再入力要求なし（AC-46 ポジティブ）|
| 2 | `test_step_up_grace_exceeded` | 5:00:01 経過 → `POST /admin/users` | 401 `step_up_mfa_required`、body に `action="admin_user_add"`（AC-45 ネガティブ）|
| 3 | `test_step_up_boundary_exactly_5min` | `FakeClock` で経過 ちょうど 300.000 秒 → 操作 | **200 OK（境界 300 秒は grace 内、`<=` 比較）** |
| 4 | `test_step_up_lockout_after_3_fails` | step-up モーダルで TOTP 3 連続失敗 | 3 回目で `users.status='locked'`、`audit_log.action='step_up_locked'` 記録、4 回目以降は 403 `locked_out`|
| 5 | `test_step_up_cancel_keeps_state` | step-up モーダル Cancel | `failed_login_count` 不変、`last_totp_at` 不変、元 dialog（ユーザ追加モーダル）が閉じる |
| 6 | `test_step_up_audit_records_totp_verified` | step-up 成功 | `audit_log` に `action='totp_verified'`、`ts` が現在時刻、hash chain 正常 |
| 7 | `test_step_up_clock_mock_boundary` | `FakeClock` で `last_totp_at + 299.999s` → 操作、その後 `+ 300.001s` → 操作 | 1 回目 200、2 回目 401（clock モックによる境界テスト）|
| 8 | `test_step_up_concurrent_operations_share_ttl` | タブ A で TOTP 入力 → タブ B / C から同時に admin 操作 | 両方 200、`last_totp_at` は user 単位（並行操作で TTL 共有）|

```python
# tests/integration/test_step_up_mfa.py の代表例
def test_step_up_boundary_exactly_5min(fake_clock, admin_session):
    # 4:59:59 → 通過
    fake_clock.advance(299)
    r1 = client.post('/admin/users', json=USER_PAYLOAD, cookies=admin_session)
    assert r1.status_code == 201

    # 5:00:00 → 境界、通過
    fake_clock.advance(1)
    r2 = client.post('/admin/users', json=USER_PAYLOAD_2, cookies=admin_session)
    assert r2.status_code == 201    # <= 300 秒は grace 内

    # 5:00:01 → grace 外
    fake_clock.advance(1)
    r3 = client.post('/admin/users', json=USER_PAYLOAD_3, cookies=admin_session)
    assert r3.status_code == 401
    assert r3.json()['error'] == 'step_up_mfa_required'
    assert r3.json()['action'] == 'admin_user_add'
```

これら 8 件は §11.1 認可ネガティブテストの合計を **50 → 58 ケース** に増やす。NFR-M-06 100% pass を維持。

### 11.6 性能テスト

| ベンチ | 規模 | 合格基準 |
|---|---|---|
| 検索 p95 温時 | 1 万ファイル × 100 ユーザ × 可視率 50% | ≤ 600ms (NFR-P-01) |
| 検索 p95 冷時 | 同上 (再起動直後) | ≤ 2,000ms |
| **冷時 thundering herd** | 100 SID 同時アクセス、snapshot 削除済（ADR-015）| **p95 ≤ 2,000ms (NFR-P-01)、`acl.l2.semaphore_wait_ms` p95 ≤ 1,500ms (FD-M6)** |
| 可視 Bitmap 構築 | 10 万ファイル × 1 ユーザ | ≤ 200ms (NFR-P-04) |
| UNC スキャン | 1 万ファイル / 1 ルート | ≤ 15 分 (NFR-P-08) |
| bk-tree 構築 + ルックアップ | 10 万ファイル名 | 構築 ≤ 30 秒、ルックアップ p95 ≤ 10ms (FD-M4) |
| サイドチャネル | 可視率 0/50/100% × 100 サンプル | p95 差 ≤ 50ms (NFR-S-17) |

#### 11.6.1 冷時 thundering herd ベンチ手順（FD-M6）

NFR-P-04 (200ms) と §8.2 `_global_sem = Semaphore(8)` の根拠を測定で結びつける。

```
setup:
  1. 1 万ファイル × 100 ユーザ × 可視率 50% のシードデータを投入
  2. ADR-015 に従い snapshot は採用していないため、サーバを停止
  3. state/cache/* を削除（L1/L2 とも空状態）

execute:
  4. サーバ起動直後（warmup ジョブ完了前）に 100 SID から同時に
     /search-feature?query=A機能 を発射（locust または asyncio.gather）
  5. 30 秒間 RPS 一定で継続

measure:
  - 各リクエストの応答時間（p50/p95/p99）
  - `acl.l1.inflight_dedupes` カウンタ（§8.4）
  - `acl.l2.semaphore_wait_ms` ヒストグラム（§8.4）

assert (合格基準):
  - 全リクエスト p95 ≤ 2,000ms (NFR-P-01 冷時 SLA)
  - inflight_dedupes ≥ 0（同一 SID への重複構築が削減されている）
  - semaphore_wait_ms p95 ≤ 1,500ms（Semaphore(8) で適切に直列化）
  - エラー率 < 0.1%
```

`acl.warmup_job` を有効化した場合は別ベンチ `11.6.2 warmed thundering herd` として p95 ≤ 600ms を狙うが、本ベンチは **意図的に warmup 完了前** に発射することで生 SLA を測る。

### 11.7 アーキテクチャ契約テスト（NFR-S-24/25 / NFR-C-06,07,08）

#### 11.7.1 import-linter ルール

`.importlinter` で以下を強制し、`pytest tests/architecture_test.py::test_import_linter` で CI 実行:

```ini
[importlinter:contract:no_raw_db_from_handlers]
type = forbidden
source_modules = feature_locator.api.handlers
forbidden_modules = feature_locator.db.raw, sqlite3

[importlinter:contract:domain_purity]
type = forbidden
source_modules = feature_locator.domain
forbidden_modules = feature_locator.infrastructure, feature_locator.db, pywin32, win32security

[importlinter:contract:scanner_readonly]
type = forbidden
source_modules = feature_locator.scanner
forbidden_modules = feature_locator.infrastructure.storage.local_fs_backend.write_bytes, \
                    feature_locator.infrastructure.storage.unc_backend.write_bytes
```

#### 11.7.2 AST custom lint（Read-Only 契約: NFR-S-24/25）

`scripts/lint_storage_readonly.py` で AST 走査し、以下を **NG 検出**:
- `StorageBackend` Protocol および全 backend 具象クラス内に `write_*` / `delete` / `mkdir` / `unlink` 等の書込メソッドが定義されていないこと
- `Scanner` パッケージ内のコードが `open(path, 'w')` / `open(path, 'wb')` / `os.remove` / `shutil.copy*` を呼んでいないこと（`staging/` `state/` `raw/converted/` `wiki/` を除く）
- `target_root` の path 文字列に対する `os.access(path, os.W_OK)` 呼出が存在しないこと

検査対象: `feature_locator/scanner/` および `feature_locator/infrastructure/storage/`
許可される書込先: `staging/` `state/` `raw/converted/` `wiki/`

CI ジョブ `storage-readonly-lint` で `python scripts/lint_storage_readonly.py --fail-on-violation` を実行し、違反検出時は PR をブロック。本 lint は NFR-S-24（Scanner の target_root へのアクセスは読込専用）と NFR-S-25（Renderer の生成先は `wiki/` のみ）の機械的検証点。

---

## 12. 次フェーズ引き継ぎ

| 項目 | 引き継ぎ先 | 内容 |
|---|---|---|
| OpenAPI 仕様 | `03_api_design.md` | §6 のレスポンス形状を OpenAPI に展開。エラーコード ENUM 化 |
| UI ワイヤフレーム | Stitch | §6 の 5 画面 + フォーム要素。状態遷移は本書 §6 に従う |
| 配備手順 | 運用設計書 | §9 設定値を本番用にオーバライド。WFP / DPAPI 初期セットアップ |
| パフォーマンスベンチ | スパイク | 要件 §12「設計着手前に実施すべきスパイク」5 項目を本設計で必須化 |
| import-linter 契約 | `pyproject.toml` | アーキ v0.3 §7.2 を `.importlinter` として実体化 |
| Alembic | `migrations/` | 本書 §3 の DDL を初期リビジョンとして登録 |
| FakeAdapter | `tests/fakes/` | §11.2 を実装、本番コードに混入しない `__test_only__` パッケージ配置 |
| サイドチャネル測定基盤 | 別 PR | §10.3 のレスポンスサイズ / ヘッダ統一 / cursor 化を CI に組込 |
| Storage Read-Only lint | `scripts/lint_storage_readonly.py` | §11.7.2 を実装。CI ジョブ `storage-readonly-lint` を `.github/workflows/ci.yml` に追加 |
| F1 gold-set | `tests/fixtures/classifier_goldset.yaml` | §11.3.1 を実装。初期 500 件は別タスクで収集 |
| bk-tree 実装 | `scanner/precompute/file_groups.py` | §4.2 を pybktree もしくは自前実装で導入。N=10 万でベンチ |
| audit writer in-memory cache | `audit/writer.py` | §7.2 / FD-M5 の `_last_row_hash` キャッシュ + RO 接続分離 |
| egress 起動拒否 | `api/lifespan.py` | §9.7.1 / FD-M8 を実装。CI でも fail-fast 確認 |
| acl drift job | `scanner/acl_sync.py` | §4.1.2 / FR-20 を daily バッチ末尾に追加 |
| **StepUpService** | `domain/services/step_up_service.py` | **FD2-C1 / FR-34 / NFR-S-26**: §2.4.1 / §4.10 / §6.5 / §11.5.2 を実装。`POST /auth/step-up` ハンドラ + AdminApplication.ensure_step_up を組み込む |
| **AuditWriter file lock** | `audit/writer.py` | **FD2-M5**: `state/audit/writer.lock` + stale lock cleanup を実装 |
| **PostConditionValidator** | `application/ask/validator.py` | **FD2-M7**: §2.5.2 を実装。NFC + 全角/半角正規化 + cache key (sha256 + TTL 60s) |
| **SideChannelPadMiddleware** | `api/middleware/sidechannel_pad.py` | **FD2-M6**: §10.3.1 を実装。p50 メトリクス取得 + asyncio.sleep ベース pad |
| **step-up integration tests** | `tests/integration/test_step_up_mfa.py` | **FD2-C1**: §11.5.2 の 8 件を実装。`FakeClock` 駆動 |

### 12.1 残オープン論点（設計で確定したもの / 持ち越し）

| ID | 状態 | 結論 |
|---|---|---|
| Q-08 スケジューラ | 確定 | Windows タスクスケジューラ + `cli daily`、設定 §9.1 で外出し |
| Q-10 TOTP 範囲 | 持ち越し | 管理者必須（NFR-S-05）、一般ユーザは Phase 2 |
| Q-11 Explorer 起動 | 持ち越し | best-effort（FR-28）、パスコピー優先実装。`copy_event.explorer_launch_enabled` で feature flag 化 (§9.9) |
| Q-14 ファセット件数単位 | 持ち越し | UX 検証後 `03_api_design.md` で確定 |
| FTS5 同期方式 | 確定 (v0.2) | トリガ同期（contentless モード非採用）。§3.3 / FD-C3 |
| representative_file_id NULL 許容 | 確定 (v0.2) | NULL 可、二段手順で運用。§3.4 / §4.2 / §4.6 / FD-C4 |
| 編集距離アルゴリズム | 確定 (v0.2) | bk-tree。§4.2 / FD-M4 |
| audit anchor sync 接続 | 確定 (v0.2) | 読込専用接続で分離。§7.2.1 / FD-M5 |
| egress certificate_pinning | 確定 (v0.2) | false は起動拒否。§9.7.1 / FD-M8 |
| ADR-015 snapshot | 確定 | 非採用。§8.1 に明示、§11.6.1 ベンチで cold ≤ 2,000ms を実証 |
| **step-up MFA TTL** | **確定 (v0.3)** | **5 分固定、rolling 非採用。FR-34 / NFR-S-26 / AC-45 / AC-46。§2.4.1 / §4.10 / §6.5 / §9.2 / §11.5.2** |
| **AuditWriter 単一起動** | **確定 (v0.3)** | **ファイルロックで物理担保。FD2-M5 / §7.2** |
| **bk-tree 30 秒の根拠** | **確定 (v0.3)** | **平均 O(log N)、最悪 O(N)、N=10 万 / Unicode 分散度 80%。§4.2 / FD2-M2** |
| **dummy delay 方式** | **確定 (v0.3)** | **p50 + 50ms 片側 pad、QPC 計測（1μs 以下）。§10.3.1 / FD2-M6** |
| **AccessControlledRepository feature ACL** | **確定 (v0.3)** | **`has_feature_access` / `get_visible_feature_ids` メソッド明記。§2.5.1 / FD2-M3** |
| **PostConditionValidator 仕様** | **確定 (v0.3)** | **クラス図 + cache key + NFC 正規化を確定。§2.5.2 / FD2-M7** |

---

## 付録 A: 主要シーケンスのトレース例

### A.1 検索 p95 トレース（NFR-P-11 予算検証用）

```
TraceID=abc123
[0ms]    POST /search-feature?query=A機能
[2ms]    AuthN middleware: session_id 検証 OK
[5ms]    AuthZ middleware: OBO 解決 → sid=S-1-5-21-...
[7ms]    Audit middleware: enqueue (action=search, allowed=null)
[10ms]   SearchApplication.search 開始
[12ms]   Repository.get_visible_file_ids(sid)
[15ms]    └ L1 hit (Bitmap size=4892)
[18ms]   SearchEngine.match("A機能", visible_bm, limit=200)
[210ms]   └ FTS5 raw_fts MATCH + Bitmap AND, hits=87
[220ms]  RankingService.rank(hits)
[365ms]   └ TF-IDF + recency + folder_kind + project_relevance, 87→62 (threshold cut)
[370ms]  RepresentativeFileSelector.select(62 hits, file_groups join)
[418ms]   └ 62 → 24 representatives + 38 variants
[420ms]  FacetAggregator.aggregate(facets=[...])
[515ms]   └ 4 ファセット件数算出
[520ms]  Repository.final_access_check(sid, top_24)
[568ms]   └ TOCTOU 再検査、24 → 23 (1 件権限剥奪済)
[572ms]  serialize JSON
[585ms]  Audit middleware: enqueue (action=search, allowed=true, hit_count=23)
[590ms]  Response (合算 590ms ≤ 600ms)
```

### A.2 ACL 権限剥奪反映トレース（NFR-R-05 ≤ 5 分）

```
T+0s     管理者: icacls で Alice の権限剥奪
T+10s    Scanner 巡回でファイル発見
T+11s    NtfsAclProvider.get_security_descriptor 取得
T+12s    sd_hash 比較 → diff 検出
T+13s    file_acls UPDATE + acl_invalidation_queue.enqueue
T+18s    API ポーリング (5s 間隔) → invalidation 検出
T+19s    L1 Bitmap (Alice) を破棄
T+20s    Alice の次クエリで L2 から再構築 (L2 もキー無効化済)
T+45s    L2 reload, file_acls の最新値で Bitmap 再構築完了
            → Alice のレスポンスから当該 file が消える
合計 ≤ 45 秒 (NFR-R-05 5 分以内)
```

---

## 付録 B: import-linter 契約

**FD2-Minor11**: v0.2 までは本付録に契約定義を再掲していたが、§11.7.1 と完全重複していたため **§11.7.1 への相互参照に縮退**（DRY）。

→ **正本は [§11.7.1 import-linter ルール](#1171-import-linter-ルール)** を参照。

本書の DI 構成における import 契約の概要のみ再掲:
- `feature_locator.api.handlers` から `feature_locator.db.raw` / `sqlite3` への直 import は禁止
- `feature_locator.domain` から `feature_locator.infrastructure` / `feature_locator.db` への import は禁止
- `feature_locator.scanner` から書込メソッドへの import は禁止（NFR-S-24/25）

`SearchApplication` 等の Application 層は `infrastructure.acl.NtfsAclProvider` を **生成・呼出可** だが、その結果のみを Domain (`AccessControlledRepository`) に inject すること（§2.4 / アーキ v0.3 §6.1）。具体的な `.importlinter` 設定値は §11.7.1 を参照。
