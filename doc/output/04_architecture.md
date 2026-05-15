# アーキテクチャ設計書: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント ID | ARCH-001 |
| バージョン | **0.4 (v1.0 連動更新)** |
| 作成日 | 2026-05-14 |
| 最終更新 | 2026-05-14 (要件 v1.0 連動: 業務固有辞書の構築方式を AI 自動発見に変更、業務担当者ヒアリング廃止) |
| 出典要件 | `01_requirements.md` **v1.0** (v0.6 基盤、v0.7 で表現修正、v0.8/0.9 step-up MFA、v1.0 で FR-33 改訂 + FR-35 新規) |
| ステータス | レビュー待ち |

## 改訂履歴

| Ver | 日付 | 主な変更 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版（要件 v0.6 に基づくアーキテクチャ提案）|
| 0.2 | 2026-05-14 | Arch Iter1 Socratic 反映: Hexagonal 3 ポート縮退、「物理的禁止」修正、audit_log 外部 anchor sync、DPAPI 鍵エスクロー非採用、AD 障害マトリクス追加、WFP プリフライト、Bitmap snapshot、Wiki atomic swap、target_roots Read-Only ポリシー、SQLite WAL 運用方針 |
| **0.4** | 2026-05-14 | **要件 v1.0 連動更新（surgical）**: 出典を v1.0 に更新 / §15 ロードマップ表「業務固有辞書 + gold-set 拡充」を「**FR-35 AI 自動発見ジョブ** + gold-set 拡充」に補正（業務担当者ヒアリングは v1.0 で廃止）。コンポーネント図・データフロー・ADR には影響なし。 |
| **0.3** | 2026-05-14 | **Arch Iter2 Socratic 反映**:<br>・**DIP 修正**: Application 層 DI で AccessControlledRepository を具象依存から切り離す<br>・**Bitmap snapshot 削除**: L2 から毎回再構築、コールドスタート対策は L2 並列再構築で対処<br>・WFP プリフライト = ルール存在確認のみ（疎通確認は含まない）<br>・SQLite WAL writer 直列化を正確に記述（専用接続でも writer は 1 つ）<br>・audit_log を非同期キュー + バッチ書込に設計変更<br>・RTO 8 時間の規模前提明示（1〜10 万ファイル）<br>・AD 障害時の Codex CLI 即死を §17 に追記<br>・Office 一時ファイル対策: Scanner は読込前にローカルコピーしてから変換<br>・Clock / Random / FileSystem を Port 化（テスト決定論性）<br>・具象クラスのテストフック (環境変数フラグ) 追加<br>・anchor sync は内部 LAN 限定 (egress 拡大しない)<br>・サイドチャネル統計検出力 AC は機能設計書に持ち越し<br>・要件 v0.6 「物理的禁止」表現の v0.7 同期作業を引き継ぎに追記 |

---

## 0. 目次

1. [概要と設計原則](#1-概要と設計原則)
2. [デプロイトポロジ](#2-デプロイトポロジ)
3. [C4 Level 1: システムコンテキスト](#3-c4-level-1-システムコンテキスト)
4. [C4 Level 2: コンテナ図](#4-c4-level-2-コンテナ図)
5. [C4 Level 3: コンポーネント図](#5-c4-level-3-コンポーネント図)
6. [レイヤードアーキテクチャ](#6-レイヤードアーキテクチャ)
7. [パッケージ構造と境界強制](#7-パッケージ構造と境界強制)
8. [データフロー](#8-データフロー)
9. [シーケンス図](#9-シーケンス図)
10. [概念データモデル (ERD)](#10-概念データモデル-erd)
11. [3 層 ACL キャッシュアーキテクチャ](#11-3-層-acl-キャッシュアーキテクチャ)
12. [セキュリティアーキテクチャ](#12-セキュリティアーキテクチャ多層防御)
13. [プロセスモデルと OS 配置](#13-プロセスモデルと-os-配置)
14. [ファイルシステムレイアウトと NTFS ACL 契約](#14-ファイルシステムレイアウトと-ntfs-acl-契約)
15. [設定管理とシークレット](#15-設定管理とシークレット)
16. [ロギング・監視](#16-ロギング監視)
17. [障害モードと復旧](#17-障害モードと復旧)
18. [技術選定根拠 (ADR ライト)](#18-技術選定根拠-adr-ライト)
19. [拡張パス](#19-拡張パス)
20. [品質属性シナリオ → 設計マッピング](#20-品質属性シナリオ--設計マッピング)
21. [次フェーズへの引き継ぎ](#21-次フェーズへの引き継ぎ)

---

## 1. 概要と設計原則

### 1.1 スコープ

社内 LAN 内の Windows サーバー 1 台に Feature Locator サーバを配置し、複数 PC（LAN 内クライアント）からブラウザ・CLI で利用できる **オンプレ単一サーバアーキテクチャ**。

### 1.2 設計目標（要件 v0.6 由来）

| 目標 | 由来要件 | 重要度 |
|---|---|:-:|
| 認可漏れゼロ（多層防御） | NFR-S-05〜23、§6.7 ACL Authority | ◎ |
| 検索ノイズ排除 | NFR-Q-01〜09 | ◎ |
| 検索 p95 ≤ 600ms（温時） | NFR-P-01/11 | ◎ |
| 機能名機密の維持 | NFR-S-20、AC-05b | ◎ |
| 部分障害許容（UNC 断） | NFR-R-07/08 | ○ |
| 進化適性（SharePoint / Vector 検索） | NFR-C-06〜09 | ○ |

### 1.3 設計原則

1. **Defense in Depth（多層防御）**: API ミドルウェア / Repository / DB / OS の 4 層で ACL を独立検証
2. **Hexagonal Architecture（限定的）**: ドメイン層を中心に、**実装が複数想定される依存のみポート化**（Storage / Search / LLM の 3 ポート）。それ以外（ACL / Credential / Egress）は OS 機能と密結合のため具象クラスで実装
3. **Single Responsibility for ACL（ACL Authority）**: 認可判定は `AccessControlledRepository` 経由のみ
4. **Configuration over Code**: 拡張・調整は YAML 設定で完結、再起動不要を目指す（NFR-O-04）
5. **Fail Closed**: 認可・ACL 系の障害は全てクエリ拒否
6. **Local-First（エンドユーザ視点）**: エンドユーザ認証は完全自前で IdP 非依存。ただし**サービスアカウント (gMSA) は AD password 回転に依存**（「IdP なし」はエンドユーザ認証のみ）。embedded モードでのみ Azure OpenAI 接続
7. **Immutable Raw, Mutable Wiki**: `raw/` は読取専用、`wiki/` は自動生成（API 配信のみ、atomic swap 必須）
8. **Read-Only Source（最重要）**: **target_roots（UNC + ローカル）は厳格に読取専用**。Feature Locator は原典フォルダに**いかなる書込も行わない**。コピー（ローカル `raw/converted/` への Markdown 変換出力）のみ許可。NTFS ACL レベルでサービスアカウントに **読取権限のみ** を付与し、書込権限を OS レベルで剥奪することを推奨

### 1.4 重要な非ゴール

- マルチサーバ分散構成（PoC ではスコープ外）
- ステートレス Web API として水平スケール（単一サーバ前提）
- HA / Active-Active（単一サーバ）
- ベクトル検索（PoC は FTS5 のみ、抽象は用意）
- SharePoint / S3 連携（抽象は用意、実装は将来）
- **target_roots への書込・変更・削除**（原典の不可侵）
- **target_roots 内のファイルメタデータ更新**（タイムスタンプ・属性も触らない）

---

## 2. デプロイトポロジ

### 2.1 ネットワーク図

```mermaid
graph LR
  subgraph LAN["社内 LAN (Domain Joined)"]
    subgraph Server["Feature Locator Server (Windows Server 2022)"]
      FL[Feature Locator<br/>Windows Service<br/>localhost:8443]
      DB[(SQLite<br/>state/index.db)]
      FS[raw / wiki<br/>NTFS 排他保護]
      FL --- DB
      FL --- FS
    end

    subgraph Clients["クライアント PC 群"]
      U1[開発者 PC 1<br/>Browser / Codex CLI]
      U2[開発者 PC 2<br/>Browser]
      U3[業務 PC<br/>Browser]
    end

    subgraph UNC["UNC ファイルサーバ群"]
      F1["\\\\10.100.100.100<br/>\\work"]
      F2["\\\\10.100.100.101<br/>\\work2"]
      F3["\\\\10.100.100.102<br/>\\archive"]
    end

    AD[Active Directory<br/>Domain Controller]

    U1 -.HTTPS:8443.-> FL
    U2 -.HTTPS:8443.-> FL
    U3 -.HTTPS:8443.-> FL
    FL -.SMB / NTFS ACL.-> F1
    FL -.SMB / NTFS ACL.-> F2
    FL -.SMB / NTFS ACL.-> F3
    FL -.LookupAccountSid.-> AD
  end

  Server -.WFP allowlist のみ.-> AzureOpenAI[Azure OpenAI<br/>embedded モード時のみ]
```

### 2.2 デプロイ前提

| 項目 | 内容 |
|---|---|
| OS | Windows Server 2022 / Windows 11 Pro |
| サーバスペック（推奨） | CPU 8 vCPU / RAM 16GB / SSD 500GB |
| ネットワーク | 1 Gbps LAN、Active Directory ドメイン参加 |
| サーバアカウント | `feature-locator-svc`（マネージドサービスアカウント、ドメイン統合認証で UNC アクセス可）|
| クライアント接続 | LAN 内のみ、HTTPS 8443（自己署名 or 内部 CA）|
| ファイアウォール | OS 内蔵 Windows Defender Firewall + WFP（egress） |
| バックアップ | `state/`, `raw/`, `wiki/` を日次で外部ストレージへ暗号化バックアップ（AES-256） |

### 2.3 起動順序（Windows Service Dependency）

```mermaid
graph LR
  A[OS 起動] --> B[WFP ルール適用]
  B --> PRE{WFP プリフライト<br/>ルール存在確認のみ}
  PRE -->|NG| FAIL[起動拒否<br/>fail-closed]
  PRE -->|OK| C[feature-locator-svc サービス起動]
  C --> D[1. 設定読込 + DPAPI 鍵取得]
  D --> E[2. SQLite WAL 初期化]
  E --> F[3. NtfsAclProvider 初期化]
  F --> G[4. Repository 起動 (Bitmap は空、L2 から初回ヒット時構築)]
  G --> H[5. API サーバ起動 :8443]
  H --> I[6. Scanner Worker 起動 - 非同期]
```

#### WFP プリフライト（v0.3: スコープ明確化）

- 起動時に **WFP ルールの存在確認のみ**（記述ミス検出は対象外、疎通確認は **含まない**）
- 確認項目: Azure OpenAI FQDN allowlist + IP レンジ + default-deny ルールの登録有無
- いずれか欠けていれば **サービス起動拒否**（fail-closed）
- ルール再配備は管理者 PowerShell スクリプトで行い、その後再起動
- **疎通確認を行わない理由**: 起動毎の Azure egress 発生を避けるため。記述ミスの検出は別途月次ジョブで実施

#### LLM Egress 二重防御 L1 / L2（T17 H-4 追記）

NFR-S-02 は **独立した 2 層** で実装する。片方が単独で外れても他方で防御が成立する:

- **L1 (WFP allowlist)** — OS プロセス境界の outbound default-deny。`scripts/configure_wfp.ps1` が `feature_locator` プロセス向けの 443/tcp を Azure OpenAI tenant の FQDN + IP に限定する。Adapter をバイパスする直 HTTP 呼出 / debug ツール経由を遮断。起動時 `WfpPreflightCheck` で L1 設定の存在を検証する (上記)。
- **L2 (AzureOpenAIAdapter URL 検証, R2-M-1)** — `infrastructure/llm/azure_openai_adapter.py` 内の `_validate_endpoint_url` で scheme=https と host allowlist (`FL_AZURE_OPENAI_ALLOWED_HOSTS`) を強制。誤設定や悪意ある設定上書きを **起動時 RuntimeError** で拒否し、L1 が無効化されていた場合の最後の砦になる。

監査担当向けの確認手順、L1 / L2 単独障害時の挙動マトリクス、年次故意不一致テストは [`doc/runbooks/llm_egress_defense.md`](../runbooks/llm_egress_defense.md) に集約 (T20 監査前必読)。

#### L1 Bitmap（v0.3: snapshot 機能を削除）

v0.3 で snapshot 永続化は **採用しない**（機密性リスクと運用複雑化のトレードオフでリスク許容、ADR-015）:

- 起動時は L1 Bitmap は空、最初のクエリで **L2 acl_cache から並列構築**
- コールドスタート時の雪崩対策:
  - L2 並列度を 8 ワーカーまで上げる
  - 同一 SID の Bitmap 構築要求はリクエスト統合（thundering herd 回避）
  - NFR-P-01 冷時 ≤ 2,000ms の許容範囲内に収まる前提
- L1 容量上限はプロセス全体で **1GB**（超過時は LRU で破棄）、これによりサーバ全体の OOM を回避

---

## 3. C4 Level 1: システムコンテキスト

```mermaid
graph TB
  subgraph Users["ユーザ"]
    Dev[開発者 / ベテラン / アーキテクト]
    Ops[管理者]
    Auditor[監査担当]
  end

  subgraph External["外部システム"]
    AD[Active Directory<br/>SID 解決]
    UNC[UNC ファイルサーバ群<br/>NTFS ACL 真実の源]
    Azure[Azure OpenAI<br/>embedded モードのみ]
    Codex[Codex CLI<br/>Azure OpenAI 経由]
  end

  FL[Feature Locator<br/>機能所在マップ + 検索 API]

  Dev -->|Browser / CLI<br/>HTTPS| FL
  Ops -->|管理 API + TOTP| FL
  Auditor -->|監査ログ閲覧| FL
  Codex -->|OBO トークン + tools/*.py| FL

  FL -->|SMB + NTFS ACL 取得| UNC
  FL -->|LookupAccountSid| AD
  FL -.embedded のみ.-> Azure
```

### 3.1 主要外部依存

| 依存先 | 役割 | 接続方式 | 通常運用での必須性 |
|---|---|---|:-:|
| Active Directory | ユーザ SID 解決 + 認証 | LDAP / `LookupAccountSid` | ◎ |
| UNC ファイルサーバ | ドキュメント原典 + NTFS ACL | SMB | ◎（最低 1 ルート） |
| Azure OpenAI | embedded モードでの回答生成 | HTTPS（特定 FQDN） | △（embedded 時のみ） |
| Codex CLI | external モードでの AI エージェント | サブプロセス + tools/*.py | △（任意） |

---

## 4. C4 Level 2: コンテナ図

```mermaid
graph TB
  subgraph Server["Feature Locator サーバ"]
    subgraph Process1["プロセス 1: API Server (uvicorn)"]
      API[FastAPI + Jinja2<br/>:8443]
    end

    subgraph Process2["プロセス 2: Scanner Worker"]
      SCAN[Scheduler + Scanner<br/>+ Converter + Indexer]
    end

    subgraph Process3["プロセス 3: Wiki Renderer (cron)"]
      WIKI[Wiki Generator<br/>差分検出時のみ起動]
    end

    DB[(SQLite + FTS5<br/>state/index.db<br/>WAL モード)]
    CACHE[(L1 Cache<br/>In-Process<br/>Roaring Bitmap)]
    L2[(L2 Cache<br/>SQLite acl_cache)]

    RAW[raw/converted/<br/>NTFS 排他]
    WIKIFS[wiki/<br/>NTFS 排他]
    AUDIT[(audit_log<br/>hash chain<br/>WORM-like)]

    API --- CACHE
    API --- DB
    API --- L2
    API -->|配信のみ| WIKIFS
    API --- AUDIT

    SCAN --> DB
    SCAN --> RAW
    SCAN -.スキャン完了通知.-> WIKI
    WIKI --> WIKIFS
    WIKI --> DB
  end

  Browser[ブラウザ / CLI] -.HTTPS:8443.-> API
  UNC[UNC ファイルサーバ] -.SMB.-> SCAN
```

### 4.1 コンテナ責務

| コンテナ | 責務 | プロセス境界 |
|---|---|---|
| API Server | HTTPS 受付・認証・認可・検索・配信・LLM 連携 | uvicorn 単一プロセス、async ワーカー |
| Scanner Worker | UNC + ローカル巡回・差分検出・**読込前ローカル staging コピー (Office ロック対策、ADR-016)**・Markdown 変換・FTS5 登録・機能抽出・共起事前計算・代表ファイル選定（file_groups） | サブプロセス |
| Wiki Renderer | スキャン完了後の `wiki/features/` `wiki/folders/` `wiki/indexes/` 生成 | サブプロセス（短命） |
| SQLite DB | 全永続化 | API + Scanner が共有（WAL モード）|
| L1 Cache | API プロセス内の Roaring Bitmap（ユーザごとの可視 file_id 集合）| API プロセスメモリ |
| L2 Cache | `acl_cache` テーブル（SID × file_id の実効権限）| DB 内 |

---

## 5. C4 Level 3: コンポーネント図

### 5.1 API Server 内部

```mermaid
graph TB
  subgraph API["API Server プロセス"]
    subgraph Mid["ミドルウェア層"]
      Auth[AuthN<br/>Session + CSRF]
      Authz[AuthZ Middleware<br/>OBO トークン解決]
      AuditMid[Audit Middleware<br/>hash chain 書き出し]
      Egress[EgressGuard<br/>送信先検証]
    end

    subgraph Handlers["API ハンドラ層"]
      Search[/search-feature<br/>/similar-features<br/>/impact-analysis<br/>/feature-projects/]
      Folder[/folder-profile<br/>/evidence/]
      Ask[/ask<br/>external/embedded/]
      Admin[/admin/*<br/>ユーザ管理]
      Wiki[wiki/* 配信]
      Health[/health]
    end

    subgraph App["アプリケーション層"]
      QueryApp[QueryApplication<br/>検索ユースケース]
      ImpactApp[ImpactAnalysisApplication]
      LLMApp[LLMApplication<br/>embedded 時]
      AdminApp[AdminApplication]
    end

    subgraph Domain["ドメイン層 (OS 非依存)"]
      Repo[AccessControlledRepository<br/>※ACL Authority 唯一の実装※<br/>具象に直接依存しない]
      Ranking[RankingService]
      Classifier[FileClassifier]
      RepFile[RepresentativeFileSelector]
      Ports[Ports: Storage / Search / LLM]
    end

    subgraph Infra["インフラ層 (Adapters + Windows 固定具象)"]
      StorageP[LocalFsBackend / UNCBackend]
      Engine[Fts5LexicalEngine]
      LLMAd[AzureOpenAIAdapter]
      AclP[★具象 NtfsAclProvider]
      EgressP[★具象 WfpEgressPolicy]
      Cred[★具象 DpapiCredentialProvider]
    end

    Handlers --> App
    App --> Domain
    App -.具象を inject<br/>(SID集合・credentials).-> Infra
    Domain --> Ports
    Ports <-.実装.- StorageP
    Ports <-.実装.- Engine
    Ports <-.実装.- LLMAd
    Auth --> Authz --> Handlers
    AuditMid -.全リクエスト.-> Domain
  end
```

**v0.3 修正（DIP 整合）**: Domain Repository から具象 (`NtfsAclProvider` 等) への矢印を**廃止**。Application 層が具象を呼び、得られた「結果」（可視 SID 集合・認証情報・egress 検証ハンドラ）のみを Repository へ inject する。これにより:
- Domain 層は **OS 非依存** を維持
- `import-linter domain_purity` 契約と矛盾しない
- Windows 以外の OS でも Domain 層は再利用可能（理論上、PoC 範囲外）

### 5.2 コンポーネント責務

| コンポーネント | 責務 | 関連要件 |
|---|---|---|
| AuthN ミドルウェア | セッション検証、CSRF、ロックアウト | FR-14、NFR-S-05 |
| AuthZ ミドルウェア | OBO トークン解決、ユーザ ID 確定 | FR-18、NFR-S-15 |
| Audit ミドルウェア | 全リクエストを `audit_log` に hash chain で記録 | FR-19、NFR-S-13 |
| EgressGuard | アプリ層 egress 検証（OS WFP の補助）| NFR-S-02 |
| AccessControlledRepository | **唯一の DB アクセスゲート** | §6.7 ACL Authority、NFR-M-10 |
| RankingService | TF-IDF + recency + folder_kind + project_relevance | FR-26、NFR-Q-04 |
| FileClassifier | 5 カテゴリ分類器（要件/設計/実装/テスト/other）+ 辞書バージョニング | FR-32/33、NFR-Q-09 |
| RepresentativeFileSelector | `0.6 × recency + 0.4 × naming` 加重 + タイブレーク | FR-27、AC-10.2 |
| NtfsAclProvider | `GetSecurityInfo` + `LookupAccountSid` + tombstone 検査（**Windows 固定、具象クラス**）| FR-15、NFR-S-22 |
| AzureOpenAIAdapter | embedded モード時の LLM 呼出 + post-condition 検証（LLMAdapter ポートの実装）| FR-22、AC-05b |
| WfpEgressPolicy | プロセス単位 outbound default-deny（**Windows 固定、具象クラス**）| NFR-S-02 |
| DpapiCredentialProvider | DPAPI マシンスコープ鍵取得（**Windows 固定、具象クラス**）| NFR-S-18 |

---

## 6. レイヤードアーキテクチャ

```mermaid
graph TB
  UI[① UI / Presentation<br/>Jinja2 テンプレート + 静的アセット]
  API[② API / Interface<br/>FastAPI ハンドラ + ミドルウェア]
  APP[③ Application<br/>ユースケース調整]
  DOM[④ Domain<br/>ビジネスロジック + AccessControlledRepository]
  PORT[⑤ Ports<br/>抽象インターフェース StorageBackend / AclProvider / SearchEngine / LLMAdapter]
  ADAPT[⑥ Adapters<br/>具象実装 NtfsAclProvider / Fts5LexicalEngine 等]
  EXT[⑦ External<br/>SQLite / UNC / Azure OpenAI / Active Directory]

  UI --> API
  API --> APP
  APP --> DOM
  DOM --> PORT
  PORT <.実装は逆向き.> ADAPT
  ADAPT --> EXT
```

### 6.1 依存方向ルール（DIP、v0.3 で明確化）

- **上位 → 下位** のみ許可
- **逆流禁止**: ハンドラから直接インフラを叩かない
- **抽象逆転**: ドメインは Port（抽象 = Storage / Search / LLM）に依存、Adapter は Port を実装する
- **ACL は Domain 層に集約**: AccessControlledRepository を Application から呼ぶ
- **v0.3 修正**: `AccessControlledRepository` は具象 `NtfsAclProvider` / `WfpEgressPolicy` / `DpapiCredentialProvider` に **直接依存しない**。Application 層がこれらを生成し、Repository には必要な「結果」（可視 SID 集合、認証情報、egress 検証ハンドラ）のみを inject する。これにより Domain 層は OS 依存から切り離され、import-linter `domain_purity` 契約と整合する

---

## 7. パッケージ構造と境界強制

### 7.1 パッケージ構造

```
src/feature_locator/
├── api/                    # ② インターフェース
│   ├── handlers/           #   ハンドラ関数
│   ├── middleware/         #   AuthN / AuthZ / Audit / EgressGuard
│   └── schemas/            #   pydantic レスポンスモデル
├── application/            # ③ アプリケーション層
│   ├── search/
│   ├── impact/
│   ├── admin/
│   └── llm/
├── domain/                 # ④ ドメイン層（ACL Authority 含む）
│   ├── repositories/       #   AccessControlledRepository
│   ├── services/           #   Ranking / Classifier / RepresentativeFile
│   ├── ports/              # ⑤ Ports (抽象、3 つに縮退 + テスト用 3 つ)
│   │   ├── storage_backend.py    # Local / UNC / 将来 SharePoint
│   │   ├── search_engine.py      # FTS5 / 将来 Vector
│   │   ├── llm_adapter.py        # Azure OpenAI / 将来別クラウド
│   │   ├── clock.py              # ★Clock Port (ADR-017、テスト決定論性)
│   │   ├── random_source.py      # ★Random Port (ADR-017、cursor 等のテスト)
│   │   └── file_system.py        # ★FileSystem Port (ADR-017、Wiki swap 等のテスト)
│   └── models/             #   不変ドメインモデル
├── infrastructure/         # ⑥ Adapters + 具象 Windows 実装
│   ├── storage/            #   LocalFsBackend / UNCBackend
│   ├── search/             #   Fts5LexicalEngine
│   ├── llm/                #   AzureOpenAIAdapter
│   ├── acl/                #   ★具象 NtfsAclProvider（Windows 固定、ポート化せず）
│   ├── egress/             #   ★具象 WfpEgressPolicy（Windows 固定、ポート化せず）
│   └── credential/         #   ★具象 DpapiCredentialProvider（Windows 固定、ポート化せず）
├── db/                     # SQLite アクセス低レベル
│   ├── raw/                #   ← API 層から直接 import 禁止 (NFR-M-10)
│   └── repositories/       #   Domain Repository の DB 実装
├── scanner/                # Scanner Worker（独立プロセス）
│   ├── crawler.py          # target_roots 巡回 (read-only)
│   ├── staging.py          # ★ローカル一時コピー (Office ロック対策、ADR-016)
│   ├── differ.py
│   ├── converter.py
│   ├── extractor.py
│   ├── classifier_runner.py
│   └── precompute/         #   feature_cooccurrence / file_groups
├── wiki/                   # Wiki Renderer
│   ├── feature_page.py
│   ├── folder_page.py
│   └── index_page.py
├── cli.py                  # Typer CLI
├── config.py
└── logging_setup.py

tools/                      # external モード用スクリプト
├── search_feature.py
├── similar_features.py
├── impact_analysis.py
├── feature_projects.py
└── scan_once.py
```

### 7.2 import-linter 契約（NFR-M-10）

```ini
# .importlinter
[importlinter]
root_package = feature_locator

[importlinter:contract:layered]
name = レイヤ違反禁止
type = layers
layers =
    feature_locator.api
    feature_locator.application
    feature_locator.domain
    feature_locator.infrastructure
    feature_locator.db

[importlinter:contract:no_raw_db_from_handlers]
name = api.handlers → db.raw 直接 import 禁止
type = forbidden
source_modules =
    feature_locator.api.handlers
forbidden_modules =
    feature_locator.db.raw
    sqlite3

[importlinter:contract:no_raw_db_from_application]
name = application → db.raw 直接 import 禁止
type = forbidden
source_modules =
    feature_locator.application
forbidden_modules =
    feature_locator.db.raw

[importlinter:contract:domain_purity]
name = domain は infrastructure に依存禁止（DIP）
type = forbidden
source_modules =
    feature_locator.domain
forbidden_modules =
    feature_locator.infrastructure
    feature_locator.db
```

CI で `lint-imports` を必須通過、違反時は PR merge ブロック（NFR-M-10）。

**用語の整理（v0.2 で修正）**:
- 「**物理的禁止**」は OS / NTFS / WFP レベルの強制に限定して使用
- import-linter による制約は「**CI で強制されるコード規約**」と表現
- ランタイム guard（`importlib` 等の動的 import 防止）は **採用しない**（実装コスト vs 効果でリスク許容、ADR）
- 想定脅威モデル: import-linter は **意図的な不正をブロックする手段ではなく、誤って境界を破る変更を CI で検出する手段**。Insider Threat に対しては他の層（NTFS / WFP / 監査ログ外部 anchor）で対処

---

## 8. データフロー

### 8.1 全体（日次バッチ）

```mermaid
graph LR
  A[target_roots<br/>UNC + Local] -->|① 巡回| B[Scanner]
  B -->|② 差分検出| C[Change Log]
  C -->|③ 変換| D[markitdown / converter]
  D --> E[raw/converted/*.md]
  E -->|④ FTS5 登録| F[(SQLite raw_fts)]
  F -->|⑤ 抽出| G[Feature Extractor]
  G --> H[(features<br/>feature_mentions)]
  H -->|⑥ 事前計算| I[Cooccurrence / FileGroups<br/>Precompute]
  I --> J[(feature_cooccurrence<br/>file_groups)]
  B -->|⑦ NTFS ACL 取得| K[NtfsAclProvider]
  K --> L[(file_acls<br/>folder_acls<br/>feature_acls)]
  J -->|⑧ Wiki 生成| M[Wiki Renderer]
  M --> N[wiki/features<br/>wiki/folders<br/>wiki/indexes]
```

#### Wiki Renderer 契約

- **生成戦略**: PoC は **全件再生成**（機能数 1,000 規模で 1 分以内）。本番昇格時に `features.updated_at` ベースの増分更新を検討（NFR-O-05）
- **原子的 swap 契約**: 各 Markdown ファイルは `wiki/.tmp/<file>.md.<pid>` に書き出し後、`os.replace()`（atomic rename）で `wiki/<file>.md` に置換。生成中のユーザアクセスで半生成ファイルが返ることはない
- **配信時の競合**: API は `wiki/` を **読み取り専用** で配信、Renderer は **書込のみ**。読書同時アクセスは OS の atomic rename で保証
- **冪等性**: 同一スキャン状態で複数回 Renderer を起動しても結果は同じ

### 8.2 検索クエリ（リアルタイム）

```mermaid
graph LR
  U[ユーザ] -->|① HTTPS| A[AuthN]
  A -->|② OBO 解決| AZ[AuthZ]
  AZ -->|③ ユーザ SID| R[AccessControlledRepository]
  R -->|④ 可視 file_id 集合| L1[L1 Cache<br/>Roaring Bitmap]
  L1 -->|miss なら| L2[L2 acl_cache]
  L2 -->|miss なら| N[NtfsAclProvider<br/>非同期更新]
  R -->|⑤ FTS5 + Bitmap AND| F[(raw_fts)]
  F -->|⑥ ヒット集合| RANK[Ranking]
  RANK -->|⑦ Top N + 代表選定| REP[RepFileSelector]
  REP -->|⑧ ファセット集計| FACET[FacetAggregator]
  FACET -->|⑨ 最終 AccessCheck| R
  R -->|⑩ レスポンス| U
```

---

## 9. シーケンス図

### 9.1 ログイン

```mermaid
sequenceDiagram
  actor U as ユーザ
  participant B as ブラウザ
  participant API as API Server
  participant AD as Active Directory
  participant DB as SQLite

  U->>B: ID/PW 入力
  B->>API: POST /auth/login
  API->>DB: users 取得 + Argon2id 検証
  alt 検証 OK
    API->>AD: LookupAccountName で SID 確認
    AD-->>API: SID
    API->>DB: SID 突合 (users.sid)
    API->>DB: sessions 作成
    API-->>B: Set-Cookie session_id (HttpOnly+Secure+SameSite=Strict)
    B-->>U: ログイン成功
  else 検証 NG
    API-->>B: 401 + ロックアウトカウンタ
  end
```

### 9.2 検索（温時、ACL キャッシュ温まり済）

```mermaid
sequenceDiagram
  participant B as ブラウザ
  participant H as API Handler
  participant M as Middleware
  participant R as AccessControlledRepository
  participant L1 as L1 Bitmap
  participant E as Fts5LexicalEngine
  participant RK as RankingService
  participant RF as RepFileSelector

  B->>H: GET /search-feature?query=A&facet[]=project
  H->>M: AuthN + AuthZ + Audit
  M->>R: get_visible_file_ids(user_sid)
  R->>L1: lookup(user_sid)
  L1-->>R: Bitmap (5ms)
  H->>R: search(query, visible_bitmap)
  R->>E: match(query) AND file_id IN visible
  E-->>R: hits[] (200ms)
  R->>RK: rank(hits)
  RK-->>R: ranked[] (150ms)
  R->>RF: select_representative(ranked)
  RF-->>R: representatives + variants (50ms)
  R->>R: aggregate_facets + final_AccessCheck (150ms)
  R-->>H: SearchResult
  H-->>B: JSON (合算 600ms 以内)
```

### 9.3 影響範囲調査

```mermaid
sequenceDiagram
  participant B as ブラウザ
  participant H as API Handler
  participant R as AccessControlledRepository
  participant CO as feature_cooccurrence
  participant CLS as FileClassifier
  participant L1 as L1 Bitmap

  B->>H: GET /impact-analysis?feature=X
  H->>R: get_impact(user_sid, feature=X)
  R->>L1: lookup(user_sid)
  L1-->>R: visible_bitmap
  R->>CO: get(feature=X) ※事前計算済
  CO-->>R: 共起候補 (5ms)
  R->>R: visible_bitmap AND co-occurring
  R->>CLS: classify(visible_files)
  CLS-->>R: {requirements, design, impl, test, other, archived}
  R-->>H: ImpactResult
  H-->>B: JSON (categorized + scored)
```

### 9.4 external モード Codex CLI 呼出

```mermaid
sequenceDiagram
  actor U as ユーザ
  participant T as Terminal
  participant CC as Codex CLI
  participant TL as tools/search_feature.py
  participant API as API Server

  U->>T: codex exec "Aの機能所在を..."
  T->>CC: 起動 + Alice の session token
  CC->>TL: python tools/search_feature.py "A" --obo $TOKEN
  TL->>API: GET /search-feature + Authorization: OBO <alice_token>
  API->>API: AuthZ 検証（OBO 必須、サービストークン拒否）
  API-->>TL: JSON (Alice の ACL でフィルタ済)
  TL-->>CC: stdout JSON
  CC->>CC: Azure OpenAI で解釈
  CC-->>U: 日本語回答
  Note over API: Feature Locator 自身は egress なし
```

### 9.5 embedded モード `/ask`

```mermaid
sequenceDiagram
  participant B as ブラウザ
  participant API as /ask Handler
  participant R as Repository
  participant LLM as AzureOpenAIAdapter
  participant WFP as WFP EgressPolicy
  participant V as PostConditionValidator

  B->>API: POST /ask {question}
  API->>R: search 内部呼出
  R-->>API: 検索結果（Alice 可視）
  API->>API: pre-condition 検証 (送信内容 全部可視か)
  API->>WFP: egress 検証
  WFP-->>API: OK (Azure OpenAI FQDN 一致 + IP レンジ内)
  API->>LLM: 構造化結果を投入
  LLM-->>API: 回答テキスト
  API->>V: post-condition 検証
  alt 全エンティティが可視リスト内
    V-->>API: pass
    API-->>B: 200 + 自然文回答
  else 違反 1 件でも検知
    V-->>API: fail
    API->>API: 回答全体破棄
    API-->>B: 500 {"error":"answer_validation_failed"}
    Note over API: リトライ禁止 + audit_log 記録
  end
```

### 9.6 NTFS 権限剥奪反映（≤ 5 分）

```mermaid
sequenceDiagram
  actor Admin as 社内管理者
  participant NTFS as UNC ファイルサーバ
  participant SCAN as Scanner Worker
  participant DB as acl_sync_state
  participant L1 as L1 Bitmap
  participant L2 as L2 acl_cache

  Admin->>NTFS: 権限剥奪 (icacls)
  Note over SCAN: 次回スキャン or イベント検知
  SCAN->>NTFS: GetSecurityInfo
  NTFS-->>SCAN: 新 SD
  SCAN->>DB: ntfs_sd_hash 比較 → diff
  SCAN->>L2: invalidate(file_ids)
  SCAN->>L1: invalidate(affected user_sids)
  Note over L1: TTL 5 分以内に必ず再構築
```

---

## 10. 概念データモデル (ERD)

```mermaid
erDiagram
  USERS ||--o{ SESSIONS : has
  USERS ||--o{ AUDIT_LOG : performs
  USERS {
    int user_id
    string sid
    string display_name
    string status
  }
  SESSIONS {
    string session_id
    int user_id
    string token_hash
    datetime expires_at
  }

  FOLDERS ||--o{ FILES : contains
  FILES ||--o{ FEATURE_MENTIONS : has
  FEATURES ||--o{ FEATURE_MENTIONS : appears_in
  FEATURES ||--o{ FEATURE_ALIASES : has
  FEATURES ||--o{ FEATURE_COOCCURRENCE : pair_left
  FEATURES ||--o{ FILE_GROUPS : member

  FILES {
    int file_id
    string source_path
    string converted_path
    int folder_id
    string sha256
    datetime modified_at
    int file_group_id
    int classifier_category
  }
  FOLDERS {
    int folder_id
    string folder_path
    string label
    string folder_type
    bool is_old_archive
  }
  FEATURES {
    int feature_id
    string canonical_name
    int classifier_version
  }
  FEATURE_MENTIONS {
    int mention_id
    int feature_id
    int file_id
    string snippet
    int classifier_category
  }
  FEATURE_COOCCURRENCE {
    int feature_left
    int feature_right
    int same_file_count
    int same_folder_count
    float score
  }
  FILE_GROUPS {
    int group_id
    int representative_file_id
  }

  USERS ||--o{ FILE_ACLS : permits
  USERS ||--o{ FEATURE_ACLS : permits
  FILE_ACLS {
    int file_id
    string sid
    string perm
    datetime synced_at
  }
  FEATURE_ACLS {
    int feature_id
    string sid
    string perm
  }
  ACL_SYNC_STATE {
    string path
    string ntfs_sd_hash
    datetime last_synced_at
  }
  ACL_CACHE {
    string sid
    int file_id
    bool can_read
    datetime evaluated_at
  }
  ACL_INVALIDATION_QUEUE {
    int queue_id
    string sid
    int file_id
    string reason
    datetime enqueued_at
    datetime processed_at
  }

  AUDIT_LOG ||--|| AUDIT_LOG : chains
  AUDIT_LOG {
    int audit_id
    int user_id
    string action
    string resource_type
    int resource_id
    bool allowed
    string query_hash
    string prev_hash
    string row_hash
    datetime ts
  }

  RAW_FTS {
    string source_path
    string content
    int file_id_fk
  }
```

主要テーブル群:
- **認証・認可**: `users`, `sessions`, `file_acls`, `feature_acls`, `folder_acls`, `acl_sync_state`, `acl_cache`
- **コア**: `files`, `folders`, `features`, `feature_aliases`, `feature_mentions`, `raw_fts`
- **集計・事前計算**: `feature_cooccurrence`, `file_groups`, `feature_similarity`
- **監査**: `audit_log`（hash chain）

詳細スキーマは `02_functional_design.md` で確定。

---

## 11. 3 層 ACL キャッシュアーキテクチャ

```mermaid
graph LR
  Q[クエリ] --> L1
  L1{L1 In-Process<br/>Roaring Bitmap<br/>TTL 5 分} -->|hit| Resp[即返却 ≤ 5ms]
  L1 -->|miss| L2
  L2{L2 SQLite<br/>acl_cache テーブル<br/>TTL 15 分} -->|hit| Build[Bitmap 再構築 ≤ 50ms]
  Build --> L1
  L2 -->|miss| L3
  L3[L3 イベント駆動再計算<br/>Scanner / NTFS 変更通知] --> NTFS
  NTFS[NTFS GetSecurityInfo<br/>UNC 込み 30-300ms] -->|非同期| L2
  L3 -->|同期パス: ACL 失敗| Fail[Fail Closed<br/>503]
```

| 層 | 役割 | TTL | 想定容量（実測予定）| hit 時応答 |
|---|---|---|---|---|
| L1 | プロセス内 Roaring Bitmap | 5 分 | ベンチで実測（理論最悪 100 ユーザ × 10 万ファイル × 可視率 50% で ~125MB）| ≤ 5ms |
| L2 | SQLite `acl_cache` | 15 分 | 約 100MB / 10 万 × 100 | ≤ 50ms |
| L3 | 非同期再計算ジョブ + NTFS 変更通知（`ReadDirectoryChangesW`） | イベント駆動 | - | 非同期、結果は次回反映 |

**容量試算の前提**:
- Roaring Bitmap の圧縮率はビット分布に依存（ランダム分布で 1/30 程度）。ベンチマークで実測予定（§21.3 (5)）
- 16GB RAM サーバで API ワーカー × Bitmap が OOM 圏内に入る可能性 → **単一 ワーカー固定 + shared memory** で運用、L1 全体上限 1GB
- **snapshot 永続化は v0.3 で削除**（ADR-015）。コールドスタート時は L2 から並列再構築、雪崩対策として thundering herd 回避ロジックを実装

**SLA（NFR-R-05）**: 権限剥奪 → 検索結果反映 ≤ 5 分（L1 TTL と一致）

**API ↔ Scanner 間 IPC**: ACL 無効化通知は `acl_invalidation_queue` テーブル経由（API がポーリング、5 秒間隔）。Scanner 側は WAL 書込のみで API への直接呼出はしない。

---

## 12. セキュリティアーキテクチャ（多層防御）

```mermaid
graph TB
  subgraph Request["リクエスト"]
    R[HTTPS 8443]
  end

  subgraph L1["Layer 1: ネットワーク"]
    FW[Windows Defender Firewall<br/>LAN のみ受付]
  end

  subgraph L2["Layer 2: トランスポート"]
    TLS[TLS 1.3 + 内部 CA 証明書]
  end

  subgraph L3["Layer 3: 認証"]
    AuthM[Argon2id + Session + CSRF<br/>+ Lockout + TOTP (admin)]
  end

  subgraph L4["Layer 4: 認可（多層）"]
    M1[API ミドルウェア: OBO + 可視 ID 取得]
    M2[Repository: 強制 JOIN file_acls]
    M3[ACL Authority: 唯一の判定実装]
  end

  subgraph L5["Layer 5: データアクセス"]
    M4[import-linter で db.raw 直接 import 禁止]
    M5[サービスアカウント排他 NTFS ACL]
  end

  subgraph L6["Layer 6: 出力検証"]
    M6[LLM post-condition 検証<br/>失敗 → 全体破棄]
    M7[応答時間 50ms 正規化]
  end

  subgraph L7["Layer 7: Egress"]
    WFP[WFP outbound default-deny<br/>+ 厳格 FQDN + IP + SNI + cert pinning]
  end

  subgraph L8["Layer 8: 監査"]
    Audit[hash chain audit_log<br/>WORM 相当]
  end

  R --> FW --> TLS --> AuthM --> M1 --> M2 --> M3 --> M4 --> M5
  M5 -.出力時.-> M6 --> M7
  M7 -.外部送信時.-> WFP
  Audit -.全層を貫通.-> R
```

### 12.1 認可フィルタの位置づけ

NFR-S-10「類似計算前 ACL フィルタ」「ACL 適用は計算 / 集約 / スコアリングの前」を OS / DB レベルで強制するため、**ACL フィルタは必ず FTS5 検索の `WHERE` 句または前段 Bitmap AND で先に適用**。

### 12.2 サイドチャネル測定の範囲（NFR-S-17 拡張）

応答時間以外にも以下を測定対象に含める:

| 測定対象 | 期待値 | 漏洩リスク |
|---|---|---|
| 応答時間 p95 差 | ≤ 50ms（可視率 0%/50%/100%）| 既存検出済 |
| **レスポンスボディサイズ p95 差** | ≤ 1KB | 件数差・ファセット件数からの推測 |
| **ファセット件数の真偽** | 可視集合限定（不可視ファイルの件数貢献なし） | NFR-Q-06 |
| **ページング `cursor` 値** | 連番ではなくランダム化トークン | cursor 値からの ID 推測 |
| **エラーメッセージの一意性** | 403 / 401 / 500 の本文を統一テンプレ化 | 内部情報露出 |
| **応答ヘッダの差** | `X-Total-Count` 等を含めない（必要なら body 内のみ）| メタデータ漏洩 |

### 12.3 多層防御の独立性についての注意

§12 の 8 層は **論理的な層**であり、**プロセス境界として独立しているのは Windows Service / NTFS / WFP の 3 つ** に過ぎない。L4 認可 / L5 データアクセス / L7 Egress は同一プロセス内に同居しており、**RCE で同時崩壊する可能性がある**。これは設計上の既知の限界であり、Insider Threat / RCE 対策は別途以下で補強する:

- 監査ログ外部 anchor sync（§16.2.1）
- target_roots の Read-Only 強制（§13.2）
- バックアップは別マシン保管

---

## 13. プロセスモデルと OS 配置

### 13.1 Windows Service 構成

| Service 名 | 実行アカウント | プロセス | 起動依存 |
|---|---|---|---|
| `FeatureLocator-API` | `feature-locator-svc` (gMSA) | uvicorn ASGI worker × N | OS, Network |
| `FeatureLocator-Scanner` | `feature-locator-svc` | Scanner CLI ループ | API |
| `FeatureLocator-WikiRenderer` | `feature-locator-svc` | Wiki Renderer（短命）| Scanner |

### 13.2 サービスアカウント `feature-locator-svc` の特権

- ✅ `state/` `raw/` `wiki/` への RW（NTFS ACL で排他）
- ✅ **target_roots（UNC + ローカル）への読み取りのみ**（ドメイン統合認証）
- ❌ **target_roots への書込・変更・削除権限なし**（NTFS ACL レベルで剥奪推奨、原典不可侵）
- ❌ **target_roots 内ファイルのタイムスタンプ・属性変更権限なし**
- ✅ DPAPI マシンスコープでの鍵取得
- ✅ `LookupAccountSid` 呼出（AD 問合せ）
- ❌ Admin 権限なし
- ❌ 他ユーザーホームディレクトリへのアクセス

**Note**: 「IdP なし」は **エンドユーザ認証のみ** に適用。サービスアカウント (gMSA) は **AD password 自動回転** に依存しており、AD 障害時はサービス継続不能。詳細は §17.1 障害マトリクス参照。

#### Read-Only 強制の検証

| 検証項目 | 方式 |
|---|---|
| NTFS ACL レベル | `icacls \\10.x.x.x\work` で `feature-locator-svc:R` のみ確認 |
| アプリ層 | Scanner Worker のコード中に `open(..., 'w')` 等の書込 API を **import-linter で禁止** |
| 監査 | UNC 書込試行（拒否されてもイベントログに記録）を Windows Security 監査で観測 |

### 13.3 プロセス間通信

| From | To | 方式 |
|---|---|---|
| API ↔ Scanner | SQLite (WAL) 共有 | ファイル + ロック、ACL invalidation は `acl_invalidation_queue` テーブル |
| Scanner → Wiki Renderer | スキャン完了シグナル | ファイル sentinel + `daily` バッチ |
| API → DPAPI | Windows DPAPI API | `pywin32` |
| API → AD | LookupAccountSid | `pywin32` / `winldap` |

### 13.4 SQLite WAL 2 プロセス書込時の運用方針（v0.3 修正）

**重要**: SQLite WAL モードは **複数 reader 並行 + 単一 writer 直列** が原則。「専用接続」でも DB ファイル内では writer は 1 つに直列化される。「並行書込」と読める表現は誤り。

API（`audit_log` 書込）と Scanner（`feature_mentions` / `feature_acls` 一括更新）が同時に書き込む可能性がある:

| 状況 | 動作 | 影響 |
|---|---|---|
| Scanner の `BEGIN IMMEDIATE` 中 | API の書込は **busy_timeout** で待機（既定 5 秒）| `audit_log` 書込が遅延、検索クエリは読み取り可（WAL の reader 非ブロック）|
| API 待機がタイムアウト | リクエストを 503 で fail-closed（NFR-S-12）| 監査ログ欠落を防ぐため重要 |
| Scanner の長大 TX を回避 | Scanner は **機能 100 件ずつのバッチ TX** に分割 | 1 バッチのロック取得時間を 1 秒以下に抑える |

**v0.3 設計変更（audit_log 非同期キュー）**:
100 同時 `/ask` で hash chain 直列計算がボトルネック化する懸念に対応:
- API ハンドラは **`audit_log` 直接書込せず**、in-process キューに enqueue（応答性確保）
- 専用 **audit writer タスク** が 100ms ごとにキューを drain し、バッチで hash chain を伸ばす
- API レスポンス前に「キューに乗ったこと」までを保証、永続化は最大 100ms 遅延を許容
- サービス停止時にキューを flush（graceful shutdown）
- キューがあふれた場合（API 過負荷で writer が追いつかない）は 503 fail-closed

**Note**: PostgreSQL 移行（v3.0）時はこの制約が大幅緩和。それまでは Scanner 側のバッチ TX + audit 非同期キューが必須。

---

## 14. ファイルシステムレイアウトと NTFS ACL 契約

```
C:\ProgramData\FeatureLocator\         <- アプリルート (NTFS ACL: svc 排他)
├── config\
│   ├── default.yaml                   <- 設定 (svc:RW、Admin:R)
│   └── overrides\                     <- 環境別オーバライド
├── state\
│   ├── index.db                       <- SQLite + FTS5 (svc 排他)
│   ├── index.db-wal
│   ├── acl_cache.db                   <- L2 キャッシュ別 DB (オプション)
│   ├── dict\
│   │   ├── general.yaml               <- 汎用辞書 (リポジトリ管理)
│   │   └── business.dpapi             <- 業務固有辞書 (DPAPI 保護)
│   ├── audit\
│   │   └── audit_log.db               <- hash chain audit (append-only)
│   ├── secrets\                       <- DPAPI 暗号化済 (svc 排他)
│   │   ├── session_key.dpapi
│   │   ├── hash_chain_key.dpapi
│   │   └── azure_openai_key.dpapi
│   ├── run_logs\                      <- 構造化ログ
│   └── vector\                        <- 将来のベクトル検索用
├── raw\
│   └── converted\                     <- Markdown 化済原典 (svc 排他)
├── wiki\
│   ├── features\                      <- 自動生成、API 配信のみ
│   ├── folders\
│   └── indexes\
└── backup\                            <- AES-256 暗号化バックアップ
```

### 14.1 NTFS ACL 契約（icacls）

```powershell
# アプリルートに対し継承遮断 + サービスアカウント排他
icacls "C:\ProgramData\FeatureLocator" /inheritance:r
icacls "C:\ProgramData\FeatureLocator" /grant:r "feature-locator-svc:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F"

# state\index.db は svc のみ
icacls "C:\ProgramData\FeatureLocator\state\index.db" /inheritance:r
icacls "C:\ProgramData\FeatureLocator\state\index.db" /grant:r "feature-locator-svc:F" "SYSTEM:F"
```

検証: ログオンユーザーが直接 `state\index.db` を開こうとすると Windows がアクセス拒否（受入条件 #16）。

---

## 15. 設定管理とシークレット

### 15.1 設定階層

```
1. デフォルト値（コード内）
2. config/default.yaml         <- リポジトリ管理
3. config/overrides/<env>.yaml <- 環境別（本番 / PoC 等）
4. 環境変数 FL_*               <- 起動時オーバライド
```

### 15.2 シークレット保管

| 種別 | 保管方式 | 起動時取得 |
|---|---|---|
| ユーザパスワードハッシュ | SQLite（Argon2id）| なし（DB 内）|
| セッション署名鍵 | DPAPI マシンスコープ | 起動時に復号 |
| hash chain 鍵 | DPAPI マシンスコープ | 起動時に復号 |
| Azure OpenAI API キー | DPAPI マシンスコープ | embedded モード起動時のみ |
| 業務固有辞書 | DPAPI マシンスコープ | scanner 起動時 |

**`.env` 平文禁止**（NFR-S-18）。設定例外（環境変数）は **暗号化 OK な値のみ**（エンドポイント URL 等）に限定。

---

## 16. ロギング・監視

### 16.1 ログレイヤ

| ログ種別 | 保存先 | 用途 | マスキング |
|---|---|---|:-:|
| 構造化アプリログ | `state/run_logs/*.jsonl` | デバッグ / 運用 | ✅ |
| 監査ログ | `state/audit/audit_log.db`（hash chain）| 認可試行・コピー・ログイン | （ID のみ） |
| Scanner ログ | `state/run_logs/scanner_*.jsonl` | スキャン状態 | ✅ |
| メトリクス | Prometheus エンドポイント（オプション）| 性能監視 | - |

### 16.2 マスキングルール（NFR-S-14）

- ❌ 平文出力禁止: ファイル名、機能名、スニペット、クエリ文字列
- ✅ 平文出力可: file_id、feature_id、user_id、HTTP メソッド、ステータスコード、応答時間、エラー種別 ID

### 16.2.1 監査ログ外部 anchor sync（ADR-013）

`audit_log` の hash chain は **順序改ざんは検出するが、末尾削除は検出不能** という限界がある。Insider Threat（悪意ある管理者）対策として:

- **1 時間ごとに最新 `row_hash` を外部 anchor ストレージへ署名送信**
- **anchor ストレージは内部 LAN 上の別マシン（or 別アカウント所有の WORM 相当領域）に限定**（egress ポリシー NFR-S-02 を拡大しない）
- 送信ペイロードは最新 `row_hash` + `count` のみ（数 KB）。全行ダンプは送信しない
- 検証は監査担当が `audit_log` の末尾 hash と anchor の最新値を突合
- sync 失敗時はヘルス NG + アラート、§17.1 に明記
- WFP allowlist には **anchor 先 FQDN を追加するが内部 LAN 限定**（外部クラウドへの送信不可）

### 16.2.2 監査閲覧の二次監査

- 監査担当が `audit_log` を閲覧する操作も **別の監査ログ** (`audit_meta_log`) に記録
- これによって「監査者の特権が監査されない死角」を解消
- `audit_meta_log` も hash chain + 外部 anchor sync

### 16.3 ヘルスチェック `/health`

```json
{
  "status": "ok",
  "version": "0.1.0",
  "checks": {
    "db": "ok",
    "acl_cache_l2": "ok",
    "scanner_last_run": "2026-05-14T03:00:00Z",
    "target_roots": [
      {"label": "team-A", "reachable": true},
      {"label": "team-B", "reachable": false, "circuit": "open"}
    ]
  }
}
```

---

## 17. 障害モードと復旧

### 17.1 障害マトリクス

| 障害 | 検知 | 影響 | 復旧 | Fail Mode |
|---|---|---|---|---|
| UNC ルート 1 件断 | スキャナ + ヘルス | 該当ルートのみ検索不可 | サーキットブレーカ自動復旧 | open（該当のみ）|
| ACL ストア障害 | Repository | 全クエリ | **Fail Closed = 503** | closed |
| L1 キャッシュ汚染 | TTL 期限切れ | なし | 自動再構築 | - |
| L2 ACL ドリフト | 日次 drift 検知ジョブ | 古い権限残留 | アラート + 強制再同期 | partial |
| LLM 検証失敗 | post-condition | `/ask` 失敗 | **全体破棄 + 汎用エラー + リトライ禁止** | closed |
| Azure OpenAI 到達不能 | embedded モード | `/ask` 不可、他 API は影響なし | external モードへのフォールバック（手動）| - |
| サービスアカウントロック | OS イベント | 全停止 | 管理者手動解除 | closed |
| DPAPI 復号不能 | 起動時 | サービス起動不可 | **鍵エスクロー非採用のため復旧不可、業務データ (raw/wiki) は target_roots 再スキャンで再構築、users/audit_log は完全再構築（リスク許容、ADR-012）**| closed |
| **AD 障害（gMSA password 回転不能）** | 認証時 / SID 解決時 | 新規ログイン不可、OBO トークン解決不可、`/ask` も失敗、**Codex CLI 経由は既存セッションでも即死**（OBO 解決ごとに AD 問合せ）| AD 復旧待ち、**Web 直接アクセスの既存セッションは TTL 内 (60 分) 継続** | partial（Web 直接アクセスの既存セッションのみ、Codex 非対称）|
| **target_root 誤書込試行** | Windows Security 監査ログ | アプリバグ検知 | NTFS ACL で拒否される（OS が阻止）、検知時はアラート | - |
| **WFP ルール未配備** | 起動時プリフライト | サービス起動不可 | WFP ルール再配備後に再起動 | closed |
| **audit_log 外部 anchor sync 停止** | 1 時間以内のヘルス確認 | hash chain 末尾削除検出不能 | 外部ストレージ復旧 + 差分 sync | partial（chain 内は保護継続） |

### 17.2 サーキットブレーカ（UNC ルート単位）

```mermaid
stateDiagram-v2
  [*] --> Closed
  Closed --> Open: 連続失敗 10 回
  Open --> HalfOpen: 60 秒後
  HalfOpen --> Closed: 成功
  HalfOpen --> Open: 失敗
```

### 17.3 バックアップ復元（同一マシン）

```powershell
# 同一マシン上での復元（DPAPI 鍵が生存している場合）
Stop-Service FeatureLocator-API, FeatureLocator-Scanner
$key = Unprotect-Data -Path backup\key.dpapi -Scope LocalMachine
Decrypt-AES256 -Input backup\state_20260514.aes -Key $key -Output state\
Start-Service FeatureLocator-API, FeatureLocator-Scanner
```

### 17.4 マシン故障時の完全再構築（鍵失効シナリオ、ADR-012）

DPAPI マシン鍵が消失した場合、バックアップ自体は復号不能。以下を許容:

```
1. 新規 Windows Server を構築
2. feature-locator-svc gMSA を再作成
3. WFP ルール / NTFS ACL を再配備
4. アプリをクリーンインストール
5. config/default.yaml は git から復元
6. target_roots を再スキャン（"daily" を手動実行、raw/wiki/index を再構築）
7. ユーザーアカウント・session・audit_log は再構築（過去ログは失われる、リスク許容）
```

**RTO 目標**: **8 時間（target_roots 1〜10 万ファイル規模を前提）**。100 万ファイル規模では再スキャン時間が支配的でこの RTO は達成不能、本番昇格時に再検討（NFR-O-05）。**RPO**: target_roots は無損失（原典は無傷）、audit_log は外部 anchor までは保護、それ以降は失う。

### 17.5 RPO / RTO（PoC 段階）

| 項目 | RPO | RTO | 備考 |
|---|---|---|---|
| 業務データ (raw/wiki/index) | 24h（日次バックアップ）| 4h（同一マシン）/ 8h（再構築）| target_roots 再スキャンで再構築可能なため許容 |
| 認証 (users/sessions) | 24h | 4h / 8h | 鍵失効時は再構築 |
| 監査 (audit_log) | **1h**（外部 anchor sync 周期） | 4h / 8h | 末尾 1 時間以内は失われる可能性 |
| 設定 (config/) | 0（git で版管理）| 即時 | git から復元 |

本番昇格時に再検討（NFR-O-05）。

---

## 18. 技術選定根拠 (ADR ライト)

| 領域 | 採用 | 代替 | 採用理由 |
|---|---|---|---|
| 言語 | Python 3.11+ | C# / Go | エコシステム（markitdown、Argon2、pywin32）、要件記載、開発速度 |
| Web FW | FastAPI | Django / Flask | async、OpenAPI 自動生成、軽量 |
| UI | Jinja2 + HTMX（最小） | React/Next.js | サーバ単体配信、複雑な SPA 不要、ロード時間 |
| DB | SQLite + FTS5 | PostgreSQL + Elasticsearch | 単一サーバ完結、依存最小、FTS5 で十分、要件 |
| キャッシュ | Roaring Bitmap (in-process) | Redis | 単一プロセス、外部依存追加回避 |
| ACL 取得 | pywin32 `GetSecurityInfo` | smbprotocol | Windows 純正、ドメイン統合認証と整合 |
| マイグレ | Alembic | 手書き SQL | 標準的、CI で検証可 |
| LLM | Azure OpenAI | OpenAI public / Anthropic | 機密制約、egress 範囲制限 |
| ベクトル DB | （PoC は未採用）| FAISS / pgvector | 抽象だけ NFR-C-07 で確保 |
| auth | 完全自前（Argon2id）| Authelia / Keycloak | IdP なし要件、最小依存 |
| パッケージング | pyproject + uv | poetry | 高速、シンプル |
| 配布 | NSSM で Windows Service 化 | Docker | Windows ネイティブ要件、UNC アクセス容易 |
| CI 境界強制 | import-linter | custom AST tool | 標準的、メンテ容易 |

---

## 19. 拡張パス

```mermaid
graph LR
  PoC[v1.0 PoC<br/>FTS5 + LocalFs + UNC] --> Prod[v1.x 本番<br/>FR-35 AI 自動発見ジョブ + gold-set 拡充]
  Prod --> V2[v2.0 ベクトル拡張<br/>VectorSemanticEngine 追加]
  Prod --> V3[v2.0 SharePoint<br/>SharePointBackend 追加]
  V2 --> V4[v3.0 マルチサーバ<br/>HA + Active-Standby]
  V3 --> V4
```

### 19.1 段階別変更箇所

| 段階 | 主な追加 | 変更不要箇所 |
|---|---|---|
| v1.0 PoC | FTS5、LocalFs、UNC、自前認証 | - |
| v1.x 本番 | NFR-O-05 再校正、**FR-35 AI 自動発見ジョブで業務固有辞書を構築**、gold-set 拡充 | スキーマ、API |
| v2.0 ベクトル | `VectorSemanticEngine` 実装、`feature_embeddings` テーブル | NFR-C-07 抽象境界 |
| v2.0 SharePoint | `SharePointBackend` + `GraphAclProvider` 実装 | NFR-C-06/08 抽象境界 |
| v3.0 HA | Active-Standby（SQLite → PostgreSQL 移行も検討）| ハンドラ、ドメイン |

---

## 20. 品質属性シナリオ → 設計マッピング

| 品質属性 | シナリオ | 設計対応 |
|---|---|---|
| **機密性** | 退職予定者が `state/index.db` を直接コピー | サービスアカウント排他 NTFS ACL（§14） + バックアップ AES-256 |
| **機密性** | 類似スコア経由で機密機能名が漏洩 | NFR-S-10 + AccessControlledRepository 経由のみ（§12） |
| **可用性** | UNC ルート 1 つが断 | サーキットブレーカ + 部分継続（§17）|
| **性能** | 1 万ファイル × 100 ユーザ × 検索 600ms | 3 層 ACL キャッシュ + Bitmap pre-filter + 事前計算（§11、§8.2）|
| **保守性** | ACL ロジックを変更する | AccessControlledRepository 単体テスト集中、import-linter で漏出防止（§7） |
| **進化性** | SharePoint 追加 | StorageBackend / AclProvider 抽象（§19）|
| **テスト容易性** | 認可バイパスのネガティブ 50 ケース | テストフック契約 NFR-M-11、障害注入 8 シナリオ NFR-M-09 |
| **監査性** | 不正アクセス試行の特定 | hash chain audit_log（§16）|

---

## 21. 次フェーズへの引き継ぎ

### 21.1 機能設計書 (`02_functional_design.md`) で詰めるもの

- 各コンポーネントの **クラス図**（メソッドシグネチャまで）
- **詳細スキーマ DDL**（CREATE TABLE 文）
- **アルゴリズム詳細**:
  - Hybrid ACL 同期の push/pull ロジック
  - 編集距離 + 命名スコア計算
  - 共起テーブル更新
  - Bitmap マージ
- **画面遷移とワイヤーフレーム**
- **ファセット UI 詳細**
- **Q-06 / Q-08 / Q-10 / Q-11 / Q-14** の確定

### 21.2 API 設計書 (`03_api_design.md`) で詰めるもの

- OpenAPI 3.x スキーマ
- リクエスト / レスポンス例（成功 / 403 / 500 / 各バリデーション）
- ヘッダ仕様（`Authorization: OBO ...`、`X-Csrf-Token`、`X-Partial-Roots` 等）
- ページング（cursor）仕様
- ファセットパラメータ仕様
- Web UI Explorer 起動方式（Q-11）の API 側影響

### 21.3 PoC 着手前のベンチマーク

1. NTFS `GetEffectiveRightsFromAcl` のスループット（1〜100 並列）
2. FTS5 + Bitmap pre-filter の p95（可視率別）
3. UNC SMB スキャンスループット（読込専用前提）
4. ネットワーク断シミュレーション（1 ルート停止時の他継続）
5. L1 コールドスタート時の L2 並列再構築（雪崩抑制、thundering herd 回避）
6. **audit_log 非同期キュー + バッチ書込スループット**（100 同時 `/ask` で hash chain 直列計算の限界）
7. **Wiki Renderer 全件再生成所要時間**（機能 1,000 件で 1 分の根拠検証）
8. **L1 Bitmap 容量実測**（100 ユーザ × 10 万ファイル × 可視率 50% で真の所要メモリ）

### 21.4 要件 v0.7 同期作業（次回要件改訂時）

アーキ v0.3 で表現を整理した結果、要件 v0.6 側に不整合が残る:

- 要件 NFR-S-02「Azure OpenAI 以外への送信は物理的に遮断」→ **「WFP で強制（OS 機構による制約）」** に置換
- 要件 NFR-M-10「import-linter で物理的に禁止」→ **「import-linter による CI 強制、ランタイム guard は採用せず」** に明示
- 要件 §6.7 ACL Authority「物理的禁止」→ **「直接アクセス経路が存在してはならない（import-linter で CI 強制）」**
- 要件 NFR-M-11 テストフック契約 → **具象クラス (AclProvider / WfpEgressPolicy / DpapiCredentialProvider) にも環境変数フラグで適用拡張**
- 要件 NFR-C-06/07/08/09 → AclProvider / CredentialProvider / EgressPolicy は具象化と明示
- 要件側に NFR-S 新規 → **target_roots 厳格 Read-Only**（書込・更新・削除 全て禁止、NTFS ACL で強制、ADR-011 と整合）
- 要件側に新 NFR-S → **Bitmap snapshot 非採用**（ADR-015、機密性リスク許容しない設計）
- 要件側に新 NFR → **Scanner 読込前ローカル staging コピー**（ADR-016、Office ロック対策）

これらは次回要件レビュー (`01_requirements.md` v0.7) で対応。

---

## 付録 A: 主要 ADR インデックス

| ADR | 決定 | ステータス |
|---|---|---|
| ADR-001 | 単一サーバ・オンプレ Windows 構成 | ✅ |
| ADR-002 | Python + FastAPI + SQLite + FTS5 | ✅ |
| ADR-003 | Hexagonal Architecture + ACL Authority | ✅ |
| ADR-004 | import-linter による境界強制 | ✅ |
| ADR-005 | 3 層 ACL キャッシュ（L1 Bitmap / L2 SQLite / L3 イベント駆動） | ✅ |
| ADR-006 | LLM 2 モード（external デフォルト / embedded オプション） | ✅ |
| ADR-007 | DPAPI マシンスコープでのシークレット保管 | ✅ |
| ADR-008 | WFP egress 制御（厳格 FQDN + IP）| ✅ |
| ADR-009 | StorageBackend / AclProvider / SearchEngine の抽象分離 | ✅ |
| ADR-010 | サービスアカウント排他 NTFS ACL（FTS5 物理隔離） | ✅ |
| **ADR-011** | **Read-Only Source Policy**（target_roots は厳格に読取専用、Scanner は書込しない、NTFS ACL レベルで強制）| ✅ |
| ADR-012 | DPAPI 鍵エスクローしない（マシン故障時はリスク許容、完全再構築）| ✅ |
| ADR-013 | audit_log の外部 anchor sync（hash chain だけでは末尾削除を検出不能、内部 LAN 別マシン保管）| ✅ |
| ADR-014 | Hexagonal を 3 ポート (Storage / Search / LLM) に縮退、ACL / Credential / Egress は Windows 固定具象、Application 層 DI で Domain から切り離す | ✅ |
| **ADR-015** | **Bitmap snapshot 永続化を削除**（機密性リスクと運用複雑化のトレードオフ、コールドスタートは L2 並列再構築 + thundering herd 回避で対処）| ✅ |
| **ADR-016** | **target_roots 変換前ローカルコピー**（Office 一時ファイルロック対策、Scanner は読込専用ストリーム → ローカル `state/staging/` へコピー → 変換）| ✅ |
| **ADR-017** | **Clock / Random / FileSystem を Port 化**（テスト決定論性、TTL / cursor ランダム化テストの flaky 回避）| ✅ |

詳細 ADR ドキュメントは `doc/output/adr/` に格納予定。
