# 要件定義書: Feature Locator / 機能所在マップ

| 項目 | 内容 |
|---|---|
| ドキュメント ID | REQ-001 |
| バージョン | **1.0** |
| 作成日 | 2026-05-14 |
| 出典 | `doc/input/codex_feature_locator_spec.md` |
| ステータス | レビュー待ち |
| 次フェーズ | 機能設計書 (`02_functional_design.md`) |

## 改訂履歴

| Ver | 日付 | 主な変更 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版（オリジナル仕様から要件抽出） |
| 0.2 | 2026-05-14 | 機密性要件確定: NTFS ACL 真実源、機能 + ファイル単位 ACL、完全自前認証、Azure OpenAI 限定 LLM、機能名機密、ダミーデータ PoC、エラー型拒否、`/similar-features` 仕様再定義、FTS5 物理隔離方式、Codex CLI 2 モード対応 |
| 0.3 | 2026-05-14 | マルチルート・UNC 対応 + ユースケース拡張: 複数 UNC パス対応 (ドメイン統合認証)、ネットワーク断耐性、ペルソナ 8 種・ユースケース 8 類型を明文化、流用 + 影響範囲調査をプライマリシナリオ化、ノイズ削減を最優先品質要件化（ランキング・ファセット・代表ファイル選定）、検索結果のリンク化・パスコピー強化、影響範囲 API 追加（US-07〜11、FR-24〜30、NFR-R-07/08、NFR-P-08/09、NFR-Q-01〜07、NFR-O-04 追加） |
| 0.4 | 2026-05-14 | Iter1 critique 反映: US-06 重複削除、用語「代表ファイル」canonical 化、プライマリ US (07/08/10) + 認可関連 (01/02/05/06) を Given-When-Then 化、StorageBackend 抽象化 (FR-31、NFR-C-06)、分類器・代表ファイル選定具体化、合算 SLA 600ms、CI 緩和、nDCG@20 追加、ACL Authority 章追加 |
| 0.5 | 2026-05-14 | **Iter2 critique 反映**（Security/Performance/Boundary 強化）<br>・Security: AC-05b 全体破棄ポリシー、WFP egress、SID 再利用検知 (NFR-S-22)、DPAPI スコープ (NFR-S-23)、gold-set ダミー限定 (NFR-Q-08)<br>・Boundary: import-linter による DB 境界強制 (NFR-M-10)、AclProvider / BackendCredentialProvider 抽象分離 (NFR-C-08/09)<br>・Performance: 予算配分表 (NFR-P-11)、共起事前計算 (AC-07.3)、file_groups 事前計算 (AC-10.2b)<br>・Quality: 障害注入 8 シナリオ (NFR-M-09)、テストフック契約 (NFR-M-11)、分類器辞書バージョニング (FR-32/33)<br>・Ops: 本番昇格時再校正フェーズ (NFR-O-05) |
| 0.6 | 2026-05-14 | Iter3 critique 反映（最終仕上げ）<br>・目次 TOC 追加、改訂履歴整形<br>・孤立要件解消: FR-21 / NFR-S-17 / NFR-Q-07 を AC 化、受入条件マップ<br>・性能整合: NFR-S-17 マージンは NFR-P-11 マージンと共有 (重複加算なし)、NFR-P-11 ACL 50ms は L2 ヒット前提、各段は並列化を許容<br>・NFR-Q-08 に CI 並列度 + 回帰閾値 -5%、NFR-Q-09 train/eval split<br>・NFR-S-22 パージ SLA 30 秒、NFR-C-09 ローテーション 90 日<br>・NFR-O-05 完了判定指標 (本番 gold-set で nDCG/F1 達成)<br>・NFR-M-09 各シナリオ期待振る舞い別表化<br>・Q-16 / Q-17 解決（PoC チーム owner 確定）、Q-09 を NFR-O-05 へ統合<br>・AC-10.2 を AC-10.2a〜2e に分割、用語集 OBO 略称明記、NFR-R-04 簡略化 |
| **0.7** | 2026-05-14 | **アーキ v0.3 §21.4 整合**（用語「物理的禁止」完全排除 + Read-Only / staging / 非同期キュー）<br>・**用語修正**: NFR-S-02「物理的に遮断」→ **WFP で OS 強制 + アプリ層 EgressPolicy 二重防御**、NFR-M-10「物理的に禁止」→ **import-linter CI 強制（ランタイム guard は採用せず）**、§6.7 ACL Authority「物理的禁止」→ **直接アクセス経路が存在してはならない（振る舞い規定 + CI 強制）**<br>・**抽象境界の整理（ADR-014 整合）**: NFR-C-06 に注記追加（AclProvider / BackendCredentialProvider / EgressPolicy は Windows 固定の具象クラス、ポート化しない）、NFR-C-07 ベクトル移行時の ACL 注入点を明示、NFR-C-08 / NFR-C-09 を「具象クラス、ポートではない」に文言修正<br>・**NFR-M-11 拡張**: Storage / Search / LLM の 3 ポート + 具象 Acl / Credential / Egress も環境変数フラグ (`FL_TEST_SIMULATE_*`) でフック可能<br>・**新規 NFR**: NFR-S-24 Read-Only Source（ADR-011）/ NFR-S-25 Read-Only 検証 / NFR-R-09 Scanner staging コピー（ADR-016）/ NFR-O-06 audit_log 非同期キュー / NFR-M-12 Clock / Random / FileSystem Port（ADR-017）<br>・**Bitmap snapshot 非採用明記**（ADR-015、L2 並列再構築 + thundering herd 回避）<br>・Q-09 NTFS 健全性スキャンを ADR-011 / NFR-O-05 へ統合明示<br>・US-04 AC「物理的に遮断」→ WFP 強制 + EgressPolicy 二重防御へ言い換え<br>・§13 として「v0.7 改訂サマリ」追加 |
| **0.8** | 2026-05-14 | **DR Iter1 指摘反映 + 管理者 step-up MFA 必須化**<br>・**Security**: 新 FR-34 管理者操作 step-up MFA 必須（TOTP 直前 5 分以内）、新 NFR-S-26 step-up MFA セッション TTL 5 分、新 AC-45 TOTP 再入力モーダル、AC-06.1 改訂（ログイン時 + 個別操作時の step-up を併記）、NFR-S-02 EgressPolicy 二重防御の根拠を **ADR-008 + ADR-014 由来**と明示、NFR-S-25 grep 除外条件を **§12 までの規範部に限定、§13 改訂サマリ + 改訂履歴行は除外**と明記<br>・**Quality**: NFR-O-06 AC-42 を AC-42a/42b/42c に分割（writer drain ≤ 100ms / キュー深さ 1,000 到達時 503 / 100 同時負荷 drain 継続）、NFR-M-12 と AC-43 の対応スコープを **`scanner.*` / `repositories.*` パッケージ配下に限定**、§6.7 ACL Authority 表の死参照修正 `NFR-S-12 / NFR-R-04` → `NFR-S-12（旧 NFR-R-04 を統合）`、用語集 `AclProvider` / `BackendCredentialProvider` 定義を **Windows 固定の具象クラス（抽象ではない）**と明記<br>・**Ops**: NFR-R-09 staging TTL の運用ルール明記（**変換完了後即削除、失敗時は GC 上限 1 時間で破棄**）、改訂履歴 v0.7 行は元のまま保持（v0.8 行を Security / Quality / Ops のサブカテゴリ別に整理して可読性向上）<br>・**新規 ID**: FR-34 / NFR-S-26 / AC-45<br>・**改訂 ID**: AC-06.1 / NFR-S-02 / NFR-S-25 / NFR-O-06 (AC-42 → AC-42a/b/c) / NFR-M-12 / §6.7 ACL Authority 表 / 用語集 AclProvider / 用語集 BackendCredentialProvider / NFR-R-09 |
| **1.0** | 2026-05-14 | **PoC 実装着手版 / 辞書 AI 自動発見化**<br>・**FR-33 改訂**: 業務固有層を AI 自動発見化、業務担当者ヒアリングを廃止<br>・**FR-35 新規**: 辞書候補語の AI 自動発見ジョブ (Codex CLI / Azure OpenAI で `other` 多発フォルダから候補抽出、管理者承認で `business.dpapi` 追加、step-up MFA 必須)<br>・**NFR-O-05 (1) 改訂**: 本番昇格時の辞書整備をヒアリングから AI 自動発見ジョブ実行に変更<br>・**Q-16 更新**: AI 自動発見で解決<br>・**Phase 0 scaffold 完成 (T05 完了)**: pyproject / import-linter / CI / Hexagonal 構造 / 6 Domain Ports / Alembic 初期マイグレーション (16 テーブル + FTS5 トリガ) |
| 0.9 | 2026-05-14 | **DR Iter2 指摘反映**（Major 4 + Minor 5）<br>・**Security (Major)**: NFR-S-26 SMART Measurable 補強（`audit_log` `action='totp_verified'` 記録 / API ミドルウェアで操作時刻 - 直前 TOTP 時刻 ≤ 300 秒検証 / `FakeClock` 5 分超過 E2E）、FR-34 スコープ拡張に **監査ログ閲覧（FR-19）を step-up 必須化**（Insider Threat 対策）、AC-06.1 に **ポジティブパス AC**（4 分前 TOTP 認証済で再入力なし通過 200 OK）を追加、NFR-S-25 / AC-44 grep 除外条件の物理配置矛盾を解消（**規範部の §1〜§12 のみ対象**、ファイル冒頭の改訂履歴テーブルと §13 改訂サマリを除外、grep スクリプトは `## 1.` 〜 `## 13.` 直前まで切り出し）<br>・**Quality (Minor)**: 新 AC-46 step-up MFA TTL 測定可能性（AC-46a TOTP タイムスタンプ記録 / 46b ミドルウェア検証 / 46c ポジティブ E2E / 46d ネガティブ E2E）、AC-45 step-up TTL 記述を **NFR-S-26 への参照（SSOT）**に置換、用語集に **「step-up MFA」「step-up セッション」** 定義を追加、§0 目次の AC 件数を **「全 46 条」総数併記**、NFR-O-06 AC-42a/b/c の **論理依存順序明示**（a=継続前提 → b=drain 周期 → c=キュー深さ）<br>・**改訂履歴整形**: v0.8 行に **新規 ID / 改訂 ID** 区分を追加、v0.7 / v0.8 行本体は元のまま保持<br>・**新規 ID (v0.9)**: AC-46 (a/b/c/d)<br>・**改訂 ID (v0.9)**: FR-34 / NFR-S-26 / AC-06.1 / AC-44 / AC-45 / NFR-O-06 (AC-42a/b/c) / 目次 §0 / 用語集 |

---

## 0. 目次

1. [背景と目的](#1-背景と目的)
2. [スコープ](#2-スコープ)
3. [ステークホルダーとユーザー](#3-ステークホルダーとユーザー)
4. [ユーザーストーリーと受け入れ基準](#4-ユーザーストーリーと受け入れ基準) — US-01〜US-11
5. [機能要件 (FR)](#5-機能要件-fr) — FR-01〜FR-34
6. [非機能要件 (NFR)](#6-非機能要件-nfr)
   - 6.1 [セキュリティ](#61-セキュリティ中核) — NFR-S-01〜26
   - 6.2 [信頼性](#62-信頼性) — NFR-R-01〜09
   - 6.3 [性能](#63-性能) — NFR-P-01〜11
   - 6.4 [保守性](#64-保守性) — NFR-M-01〜12
   - 6.5 [互換性](#65-互換性) — NFR-C-01〜09
   - 6.6 [運用](#66-運用) — NFR-O-01〜06
   - 6.7 [ACL Authority](#67-acl-authority認可の単一責務境界) — 認可の単一責務境界
   - 6.8 [検索品質](#68-検索品質プライマリ品質要件--ノイズ排除最優先) — NFR-Q-01〜09
7. [制約](#7-制約)
8. [用語定義](#8-用語定義)
9. [リスクと対策](#9-リスクと対策) — R-01〜R-20
10. [受け入れ条件](#10-受け入れ条件poc-完了判定) — **全 46 条**（基本機能 13 + 機密性・認可 8 + 性能 2 + マルチルート/UNC 9 + v0.6 追加 6 + v0.7 追加 6 + v0.8 追加 1 (AC-45) + v0.9 追加 1 (AC-46)）
11. [残オープン論点](#11-残オープン論点次フェーズで詰める)
12. [次フェーズへの引き継ぎ](#12-次フェーズへの引き継ぎ)
13. [v0.7 改訂サマリ](#13-v07-改訂サマリ)
- [付録 A: 設定ファイル例](#付録-a-設定ファイル例configdefaultyaml)
- [付録 B: API 一覧](#付録-b-api-一覧-v04-確定版)

### 読み手別クイックリファレンス

| ロール | 優先して読む節 |
|---|---|
| **開発者** | §4 US / §5 FR / 付録 B API / §6.7 ACL Authority |
| **管理者** | §6.1 Security / §6.6 Ops / 付録 A 設定 / US-06 |
| **アーキテクト** | §6.7 ACL Authority / §6.3 Performance / §6.5 Compatibility / §12 |
| **監査担当** | §6.1 Security (NFR-S-13 hash chain) / §6.7 ACL Authority / §9 Risk |
| **QA / テスター** | §4 AC / §6.4 NFR-M / §6.8 NFR-Q / §10 受入条件 |

---

## 1. 背景と目的

### 1.1 背景

社内のチーム開発で Office / PDF / Markdown 等のドキュメントが大量に蓄積し、「特定の機能や要件に関する資料がどこにあるか」を探すコストが増大している。

加えて、**取り扱うドキュメントは機密性が高く、ユーザごとに参照可能な範囲が異なる**。長文の要約資料を作っても陳腐化が早く、必要なのは「**自分がアクセス可能な範囲内で、どのフォルダ・どのファイルを見ればよいか**」を即座に案内する仕組みである。

### 1.2 目的

`C:\work` 配下のような大量ドキュメント群から、**認可されたユーザに対してのみ**、機能・要件・画面・API・業務用語に関連する **フォルダ / ファイル / 類似機能 / 根拠スニペット** を高速検索し、Web UI または CLI / API 経由で AI が説明できる検索基盤 (**Feature Locator**) を構築する。

### 1.3 本システムの位置づけ

| 区分 | 説明 |
|---|---|
| **これは何か** | 機能所在マップ + 認可付き検索 API + AI 説明レイヤ |
| **これは何ではないか** | 仕様確定システム、要約 Wiki、LLM 自由探索エージェント、ACL 管理基盤 |
| **真実の源** | **NTFS ACL**（ファイルシステムの権限がアクセス可否の最終決定権を持つ） |

---

## 2. スコープ

### 2.1 PoC スコープ（本要件で対象）

| # | 項目 | 必須 |
|---|---|:-:|
| 1 | **ダミーデータ**を用いた **複数ルート（ローカル + UNC 複数）**の再帰スキャンと差分検知 | ◎ |
| 2 | Office / PDF / テキスト系ファイルの Markdown 化 | ◎ |
| 3 | SQLite + FTS5 へのインデックス登録（**サービスアカウント排他保護**） | ◎ |
| 4 | フォルダ単位の説明 Markdown 生成（API 経由配信） | ◎ |
| 5 | 機能単位の所在 Markdown 生成（API 経由配信） | ◎ |
| 6 | `/search-feature` API（ACL フィルタ + **ファセット絞り込み + ランキング**） | ◎ |
| 7 | `/similar-features` API（**両方可視な機能のみ返す**） | ◎ |
| 8 | **`/impact-analysis` API**（影響範囲調査 / 共起・関連ファイル一覧） | ◎ |
| 9 | **代表ファイル選定**（同名・近似ファイル群から推奨 1 件を提示） | ◎ |
| 10 | Web UI または CLI による質問インターフェース | ◎ |
| 11 | **検索結果のクリッカブルパス + ワンクリックコピー機能** | ◎ |
| 12 | **完全自前の認証 + 認可基盤**（管理者手動でユーザ登録） | ◎ |
| 13 | NTFS ACL Hybrid 同期（push on scan + pull verify、UNC 対応） | ◎ |
| 14 | LLM 連携: **external モード（デフォルト）/ embedded モード** 切替対応 | ◎ |
| 15 | 監査ログ（hash chain による改ざん検知付き） | ◎ |
| 16 | **UNC ネットワーク断時の部分継続**（該当ルートのみスキップ） | ◎ |

### 2.2 非スコープ（やらないこと）

- LLM に仕様全体を統合させること
- 長文の仕様要約 Wiki を生成すること
- LLM 出力を唯一の正として扱うこと
- 全ファイルの毎日再処理
- 存在しないファイルパス・仕様の自動生成
- `raw/` 配下原典の LLM / UI からの編集
- Web UI 側での検索ロジック実装
- ACL 管理 UI（NTFS ACL の編集は OS 側責務）
- 実機密データを用いた PoC（PoC はダミーデータ限定）
- Azure OpenAI 以外の外部 LLM への接続
- IdP（Azure AD / Okta 等）との連携（**完全自前で実装**）

---

## 3. ステークホルダーとユーザー

### 3.1 ペルソナ（8 種）

| ペルソナ | 主な動機 | 重視する品質 | 想定頻度 |
|---|---|---|---|
| **新規参画者** | 担当領域の全体像を素早く掴む | 体系性・代表ファイル提示 | 集中期間に頻繁 |
| **ベテラン開発者**（プライマリ） | 既存実装を流用したい | 網羅性・時系列ソート・関連ファイル | 日次〜週次 |
| **保守担当者** | 障害時に関連仕様を即時参照 | 速度・即答性 | 障害時のみだが致命的 |
| **アーキテクト**（プライマリ） | 変更の影響範囲調査 | 網羅性・横断検索・関連グラフ | 週次〜月次 |
| **業務分析者** | 業務用語の表記揺れ確認 | alias マッチ・用語統合 | 週次 |
| **QA / テスター** | テスト観点別の関連仕様収集 | ファセット・件数把握 | スプリント毎 |
| **PM** | 過去類似案件の参考 | プロジェクト横断・規模感 | 月次 |
| **監査担当** | 設計判断の根拠資料追跡 | 正確性・履歴追跡 | 監査時 |

### 3.2 プライマリシナリオ（最頻 2 件）

確定済の主シナリオ:
1. **既存案件・既存実装の流用** — 「似た要件で過去どう作ったか」を網羅的に辿る
2. **機能変更前の影響範囲調査** — 「この機能を変えるとどの設計書・どの機能が影響を受けるか」を横断的に見る

両者とも **網羅性重視 + ノイズ排除** が品質要件のコア。

### 3.3 システムアクター（3 種）

| 種別 | 主な利用方法 | 認証 |
|---|---|---|
| 一般ユーザ | Web UI / CLI からの検索 | 自前認証必須 |
| 管理者 | ユーザ登録・SID 紐付け・監査ログ閲覧 | 自前認証 + TOTP MFA |
| AI エージェント（Codex CLI 等） | `tools/*.py` 経由、**On-Behalf-Of トークン** で依頼ユーザ権限を引き継ぐ | 依頼ユーザの自前認証セッション |

---

## 4. ユーザーストーリーと受け入れ基準

### US-01: 自分の権限範囲内で機能の所在を知りたい
> **As** 認証済みユーザ
> **I want** 「A 機能」というキーワードで関連フォルダとファイルを知りたい
> **So that** 自分がアクセス可能な範囲内で設計書を探す時間を削減できる

**受け入れ基準（GWT、認可関連）:**
- [ ] **AC-01.1 認証必須**:
  - Given: 未認証クライアント
  - When: `GET /search-feature?query=A機能` を呼ぶ
  - Then: 401 Unauthorized を返し、レスポンスボディに内部パス情報を含めない
- [ ] **AC-01.2 ACL フィルタ**:
  - Given: ユーザ Alice の可視 file_id 集合 V、A 機能を含むファイル群 F
  - When: Alice が `GET /search-feature?query=A機能` を呼ぶ
  - Then: レスポンスの `files[]` は F ∩ V のみ（順序不問、件数は |F ∩ V| 以下）
- [ ] **AC-01.3 403 統一**:
  - Given: Alice の可視外ファイル `file_id=X`
  - When: Alice が `GET /evidence?file_id=X` を呼ぶ
  - Then: 403 Forbidden、ボディはテンプレート `{"error": "access_denied"}`（404 と区別しない、ファイル名露出禁止）
- [ ] **AC-01.4 スニペット長**: 返却スニペットは UTF-8 で 300 文字以下、超過時は末尾 `…` で切詰
- [ ] **AC-01.5 旧資料警告**: パスに `old_archive_keywords` のいずれかを含むエントリは `warnings: ["archived"]` 付き

### US-02: 自分の権限範囲内で類似機能を知りたい（仕様再定義）
> **As** 認証済みユーザ
> **I want** 「A 機能」に似た機能のうち、**自分も閲覧可能なもの**を一覧で知りたい
> **So that** 自分の範囲内で重複実装や横展開可能な既存資産を発見できる

**受け入れ基準（GWT、認可関連）:**
- [ ] **AC-02.1 両方可視のみ**:
  - Given: Alice の可視 feature_id 集合 F_alice、A 機能の類似候補（全体）C = {B, C, D}（うち B のみ Alice 可視）
  - When: Alice が `GET /similar-features?feature=A` を呼ぶ
  - Then: `similar[]` は {B} のみを含む。C / D の存在は推測できない（件数・スコア共に返さない）
- [ ] **AC-02.2 計算順序**:
  - Given: 内部処理ログ
  - When: 同上のクエリを処理
  - Then: ACL フィルタ → 類似スコア計算 の順で実行されることがログに記録される（NFR-S-10 監査）
- [ ] **AC-02.3 機密追加の不変性**:
  - Given: 機密機能 Z を新規追加（Alice 不可視）
  - When: Alice の `/similar-features?feature=A` を Z 追加前後で比較
  - Then: 結果集合・スコア・順序が一切変化しない（サイドチャネル不在）

### US-03: フォルダの内容を知りたい
> **As** 認証済みユーザ
> **I want** 特定フォルダパスを指定して「ここに何があるか」を知りたい
> **So that** フォルダ階層を手動で開かずに全体像を掴める

**受け入れ基準:**
- [ ] `GET /folder-profile?path=...` がフォルダ種別（design / requirements / test 等）、代表ファイル、含まれる機能を返す
- [ ] フォルダパスが Alice の可視外なら 403
- [ ] フォルダ ACL は「配下ファイルの可視 ACL 積集合 ∪ 直接付与」で導出
- [ ] `old/archive` 配下なら `warnings: ["archived"]`

### US-04: 自然文で質問したい
> **As** 認証済みユーザ
> **I want** 「A の機能所在とそれに類似する機能を教えて」と聞きたい

**受け入れ基準:**
- [ ] external モード時は `/ask` は **テンプレート回答** のみ
- [ ] embedded モード時は `/ask` が内部で検索 API を呼び、結果のみ Azure OpenAI に渡し回答生成
- [ ] 回答に含まれるファイル名・機能名は **必ず要求ユーザの可視リスト内** であること（post-condition で検証）
- [ ] 外部 LLM（Azure OpenAI 以外）への送信は **WFP (OS 強制) + アプリ層 EgressPolicy の二重防御** で遮断される（NFR-S-02 と整合）

### US-05: Codex CLI から呼び出したい（2 モード対応）

#### US-05a: external モード（デフォルト）
> **As** ユーザ
> **I want** ターミナルから Codex CLI を起動し、`tools/search_feature.py` を実行して結果を読みたい
> **So that** Feature Locator サーバが LLM を一切呼ばないクリーンな運用を維持できる

**受け入れ基準（GWT、認可関連）:**
- [ ] **AC-05a.1 On-Behalf-Of 必須**:
  - Given: `tools/search_feature.py` をユーザ Alice の認証セッションで起動
  - When: スクリプトが内部で API を呼ぶ
  - Then: `Authorization: OBO <alice_token>` ヘッダが付与され、サービストークン単独でのアクセスは 401
- [ ] **AC-05a.2 サーバ egress ゼロ**:
  - Given: external モード設定
  - When: 全 API・全 CLI 操作を 1 時間実施
  - Then: Feature Locator プロセスからの外部送信は egress ログでゼロ件
- [ ] **AC-05a.3 構造化出力**: stdout が UTF-8 JSON、検索結果は Alice の ACL でフィルタ済み

#### US-05b: embedded モード（オプション）
> **As** ユーザ
> **I want** Web UI / API の `/ask` で Azure OpenAI による自然文回答を得たい

**受け入れ基準（GWT、認可関連）:**
- [ ] **AC-05b.1 Azure 専用 egress**:
  - Given: embedded モード、Alice のセッション
  - When: `POST /ask` を呼ぶ
  - Then: egress ログに `*.openai.azure.com` 宛のみが記録、他ホストはゼロ
- [ ] **AC-05b.2 送信ペイロード制限**:
  - Given: Alice の検索結果（feature_id, path, snippet を含む）
  - When: Azure OpenAI に送信
  - Then: 送信ボディに含まれる feature_id / path はすべて Alice の可視リスト内（送信前 pre-condition で検証、違反時は送信せず 500 + `audit_log` 記録）
- [ ] **AC-05b.3 LLM 回答 post-condition 検証**:
  - Given: Azure OpenAI からの回答テキスト
  - When: クライアントへ返却前にスキャン（feature_id / path / file_name / alias / Unicode 正規化済み substring）
  - Then: 回答中の全エンティティが Alice の可視リスト内であれば返却。**違反 1 件でも検知したら**:
    - 回答全体を破棄（部分マスクは不可、サイドチャネル防止）
    - HTTP 500 + `{"error":"answer_validation_failed"}`（汎用エラー、内部情報露出なし）
    - **LLM 再生成リトライは禁止**（コスト・情報漏洩リスクの双方）
    - `audit_log` に違反イベントを記録（hash chain）

### US-06: 管理者によるユーザ登録
> **As** 管理者
> **I want** 新規ユーザを Windows SID 付きで手動登録したい

**受け入れ基準（GWT、認可関連）:**
- [ ] **AC-06.1 管理者専用 + MFA（v0.8 改訂、step-up 併記、v0.9 でポジティブパス AC 追加）**:
  - **ログイン時 TOTP（ネガティブ）**:
    - Given: 管理者ロールを持つ Eve、ログイン時 TOTP 未入力
    - When: `POST /admin/users` を呼ぶ
    - Then: 401 `{"error":"mfa_required"}` を返す
  - **個別操作時 step-up MFA タイムアウト（ネガティブ、FR-34 / NFR-S-26 整合）**:
    - Given: Eve がログイン時 TOTP は入力済だが、直前の TOTP 入力から **5 分超過**
    - When: `POST /admin/users` 等の権限操作 API を呼ぶ
    - Then: 401 `{"error":"step_up_mfa_required"}` を返し、TOTP 再入力後にのみ操作が実行される
  - **step-up セッション内通過（ポジティブ、v0.9 新規、AC-46 と整合）**:
    - Given: 管理者 Eve が **4 分前に TOTP 認証済**、step-up セッション TTL 内（5 分未満）
    - When: ユーザ追加操作 `POST /admin/users` を再度行う
    - Then: **TOTP 再入力を要求せず通過**し、200 OK で操作が実行される（rolling 更新は行わず、最初の TOTP 入力時刻から起算した固定 TTL を維持）
- [ ] **AC-06.2 SID 紐付け**:
  - Given: Eve が TOTP 認証済み
  - When: 新規ユーザ Bob を Windows SID 付きで作成
  - Then: 即時に `acl_cache` 構築ジョブがトリガされ、Bob は 5 分以内にログイン後検索可能（NFR-R-05）
- [ ] **AC-06.3 SID 未マップ拒否**:
  - Given: SID が未紐付けのユーザ Charlie
  - When: Charlie が `/search-feature` を呼ぶ
  - Then: 403 `{"error":"sid_unmapped"}` を返し、検索は一切実行しない

### US-07: 機能変更前の影響範囲を網羅的に知りたい（プライマリ）
> **As** アーキテクト / ベテラン開発者
> **I want** 「機能 X を変更すると、関連する機能・ファイル・フォルダがどれか」を一覧で確認したい
> **So that** 変更前に影響箇所を漏れなく把握し、レビュー観点を整理できる

**受け入れ基準（GWT、プライマリシナリオ）:**
- [ ] **AC-07.1 共起機能の返却**:
  - Given: 機能 X が要件・設計・実装・テストの 4 種類のファイルで合計 12 件出現、Alice の可視範囲は 8 件
  - When: Alice が `GET /impact-analysis?feature=X` を呼ぶ
  - Then: レスポンスの `co_occurring_features[]` は X と同一ファイル/同一フォルダで共起する機能のうち Alice 可視のもののみ、各エントリに `score` (0〜1) と `reason` (`"same_file:N"` / `"same_folder:M"`) を含む。**N / M は要求ユーザの可視集合に限定**したカウント（不可視ファイルの存在をリークしない）
- [ ] **AC-07.2 カテゴリ別返却**:
  - Given: Alice 可視 8 件の関連ファイル
  - When: 同上のクエリ
  - Then: レスポンスは `categorized: { requirements: [...], design: [...], implementation: [...], test: [...], other: [...] }` の 5 キーを持つ。`other` は分類器が判定不能なもの
- [ ] **AC-07.3 共起事前計算 + ACL 順序**:
  - Given: `feature_cooccurrence` テーブルは **インデックス時に全機能ペアを事前計算**（毎日 `daily` バッチで更新、計算量を線形化）
  - When: Alice の `/impact-analysis?feature=X` を処理
  - Then: 事前計算済み共起テーブルから X 関連エントリを取得後、**Alice の可視 ID Bitmap で AND フィルタ**（`AccessControlledRepository` 経由）。実行時計算ではない。NFR-P-11 リランキング予算 150ms に収める
- [ ] **AC-07.4 旧資料分離**:
  - Given: 関連ファイル群に `old_archive_keywords` 該当パスを含む
  - When: 同上
  - Then: それらは `archived: [...]` 配列に分離、`categorized` には含めない
- [ ] **AC-07.5 ページング**:
  - Given: カテゴリあたり 100 件以上の関連ファイル
  - When: 同上
  - Then: 各カテゴリは上位 `default_limit` 件のみ、`has_more: true` と `cursor` を返す
- [ ] **AC-07.6 性能**: 1 万ファイル規模で温時 p95 ≤ 600ms（合算、NFR-P-01 改訂と整合）

### US-08: 過去の類似案件を網羅的に辿りたい（プライマリ）
> **As** ベテラン開発者 / PM
> **I want** 「過去の類似プロジェクト・類似機能」をプロジェクト別・時系列で網羅的に見たい
> **So that** 過去の設計判断・成果物を新規案件に流用できる

**受け入れ基準（GWT、プライマリシナリオ）:**
- [ ] **AC-08.1 プロジェクトラベル**:
  - Given: 3 つの target_root（label = "team-A", "team-B", "archive-2025"）に機能 X が分散
  - When: Alice が `GET /search-feature?query=X` を呼ぶ
  - Then: 各エントリに `project_label` フィールドが含まれる
- [ ] **AC-08.2 時系列ソート**:
  - Given: 同上
  - When: `sort=updated_desc` を指定
  - Then: 結果は `modified_at` 降順、同値時は `score` 降順
- [ ] **AC-08.3 ファセット**:
  - Given: 検索結果
  - When: `facet[]=project_label&facet[]=period&facet[]=file_type&facet[]=feature_category` を指定
  - Then: レスポンスに `facets: {project_label: {[label]: count}, ...}` を含み、各値の件数が一致
- [ ] **AC-08.4 プロジェクト横断 API**:
  - Given: Alice の可視範囲
  - When: `GET /feature-projects?feature=X` を呼ぶ
  - Then: `projects[]` に `{project_label, first_seen, last_modified, file_count}` を時系列ソート可能で返す
- [ ] **AC-08.5 横断比較**: Web UI で「プロジェクト × ファイル種別」の二次元集計表が表示される
- [ ] **AC-08.6 ノイズ排除**: AC-10.1 と AC-10.2 を満たす（代表ファイル選定 + デフォルト 20 件）

### US-09: 検索結果からファイルを即座に開きたい・パスを共有したい
> **As** すべての一般ユーザ
> **I want** 検索結果のファイルを **ワンクリックで開く** または **パスをコピーして他人に共有** したい
> **So that** 検索後の手作業を最小化できる

**受け入れ基準:**
- [ ] 検索結果の各ファイルにクリッカブルなパス表示（UNC パス含む）
- [ ] ワンクリックで Explorer 起動（ブラウザのセキュリティ制限を回避する仕組み: 専用プロトコルハンドラ or クリップボードコピー）
- [ ] パスコピーボタンで以下の形式を選択可能:
  - 生パス（`\\10.100.100.100\work\...`）
  - Markdown リンク形式
  - チケットシステム用引用形式
- [ ] コピー操作は監査ログに記録（読み取り行為と等価）

### US-10: 検索ノイズを排除したい（最優先品質要件）
> **As** すべてのユーザ
> **I want** 検索結果が **多すぎて埋もれる** ことを避けたい
> **So that** 本当に見るべき資料に素早く到達できる

**受け入れ基準（GWT、プライマリ品質要件）:**
- [ ] **AC-10.1 デフォルト件数**:
  - Given: 機能 X が 200 件ヒット
  - When: Alice が `GET /search-feature?query=X` を呼ぶ
  - Then: `files[]` は `default_limit = 20` 件、`has_more: true`、`total: 200`、`cursor` を含む
- [ ] **AC-10.2 代表ファイル選定**:
  - Given: 同名・近似ファイル群（**Unicode コードポイント単位の編集距離 ≤ 3**）`A機能_設計_v1.xlsx`, `A機能_設計_v2.xlsx`, `A機能_設計_最新.xlsx`
  - When: 同上のクエリ
  - Then: `files[]` には代表 1 件のみ（`representative_file: true`）、残りは ACL フィルタ後集合内の `variants[]` 配列に折り畳む（**variants[] も要求ユーザの可視範囲に閉じる**、`variants_total` も可視集合限定）
  - 代表スコア = **0.6 × recency_score + 0.4 × naming_score**、命名スコアは `naming_rank` 配列のランクを `[0, 1]` 正規化（`_最新` = 1.0、`_v3` = 0.8、`_v2` = 0.6、`_v1` = 0.4、`_old` = 0.2、**配列外 = 0.0**）
  - **タイブレーク**: 同スコア時は `source_path` の **辞書順昇順** で最小のものを代表とする（NFR-R-03 冪等性確保）
  - **日本語意味距離の補正**: 編集距離 1 でも漢字・カタカナの 1 文字差は意味が大きく異なるため、**先頭 N 文字（N=2）の完全一致を必須条件**とする
- [ ] **AC-10.2b 編集距離計算の責務**: 編集距離計算と `file_group_id` 付与は **インデックス時に事前計算**（`indexer/file_groups` テーブル）、クエリ時は集合ルックアップのみ（O(1)）。NFR-P-11 ACL フィルタ予算 50ms に収める
- [ ] **AC-10.3 ランキング正規化**:
  - Given: `config/default.yaml` のランキング重み（TF-IDF / recency / folder_kind / project_relevance）
  - When: 検索実行
  - Then: 各シグナルは `[0, 1]` に正規化、最終スコアは重み加重平均で `[0, 1]` 範囲。重み合計が 1.0 でない場合は読込時に正規化（合計 1.0 に強制）
- [ ] **AC-10.4 スコア閾値**:
  - Given: `min_score_threshold = 0.3`
  - When: スコア 0.25 のヒットが存在
  - Then: そのヒットは結果に含めない
- [ ] **AC-10.5 sha256 重複統合**:
  - Given: 同一 sha256 のファイルが複数パスに存在
  - When: 検索実行
  - Then: 1 エントリにマージ、`paths[]` に全パス、代表選定は AC-10.2 と同じ重みで実行（マージ後）
- [ ] **AC-10.6 ファセット絞り込み**:
  - Given: 検索結果
  - When: ファセット値 `project_label=team-A` を適用
  - Then: 100ms 以内に絞り込み結果と各ファセット件数が再計算される（NFR-P-09）
- [ ] **AC-10.7 ノイズ削減検証**: ダミーデータで gold-set 50 クエリを実行、nDCG@20 ≥ 0.75（NFR-Q-08）

### US-11: 複数の UNC 共有を横断検索したい
> **As** すべてのユーザ
> **I want** ローカル `C:\work` と複数のネットワーク共有（`\\10.100.100.100\work` 等）を **横断検索** したい
> **So that** 部署をまたいだ資料も一つの UI で発見できる

**受け入れ基準:**
- [ ] `config/default.yaml` で複数の target_root（ローカル + UNC）を指定可能
- [ ] 各ルートに `label`（プロジェクト名 / 部署名 等）を付与可能、検索結果で表示
- [ ] UNC スキャンは Windows ドメイン統合認証で接続（FR-15 と整合）
- [ ] ネットワーク断時は **該当ルートのみスキップしてエラーログ**、他ルートは継続
- [ ] スキャンタイムアウト・リトライ回数を設定可能
- [ ] UNC パスのインデックス登録時、パスサニタイズが正しく動作する

---

## 5. 機能要件 (FR)

| ID | 機能 | 概要 | 優先度 |
|---|---|---|:-:|
| FR-01 | フォルダスキャン | **複数の target_root（ローカル + UNC 混在）** を再帰スキャン、mtime + size + sha256 で差分検知、ネットワーク断時は該当ルートのみスキップ | 必須 |
| FR-02 | Markdown 変換 | Office / PDF を Markdown 化、失敗時はエラー記録してスキップ | 必須 |
| FR-03 | インデックス登録 | SQLite + FTS5 に登録（サービスアカウント専有 DB ファイル） | 必須 |
| FR-04 | 機能名抽出 | ルールベースで「xxx機能 / 画面 / API / 処理 / 要件 / バッチ / 帳票」を抽出 | 必須 |
| FR-05 | フォルダプロファイル | フォルダ単位で種別・主題・代表ファイルを推定 | 必須 |
| FR-06 | 類似機能算出 | 共起 + 文字列類似でスコア計算 | 必須 |
| FR-07 | Wiki 生成 | `wiki/features/` `wiki/folders/` `wiki/indexes/` に Markdown を生成（API 経由配信のみ） | 必須 |
| FR-08 | 検索 API | `/search-feature` `/similar-features` `/folder-profile` `/evidence` `/ask` `/impact-analysis` `/feature-projects` を提供（**全 API で認証 + ACL 必須**） | 必須 |
| FR-09 | Web UI | 検索フォーム + 構造化表示 + **ファセット UI + パスコピーボタン + Explorer 起動**。ログイン画面を含む | 必須 |
| FR-10 | CLI | `daily` `scan` `convert` `index` `extract` `similarity` `update-wiki` `search-feature` `similar-features` `impact-analysis` `feature-projects` `ask` `user-add` `user-list` `user-disable` | 必須 |
| **FR-11** | LLM 連携モード切替 | `config/default.yaml` の `llm.mode` で **external / embedded / none** を切替（**デフォルト external**） | 必須 |
| FR-12 | 旧資料判定 | `old / archive / backup / bk / deprecated / 廃止 / 旧 / 過去 / 退避` を警告フラグ化 | 必須 |
| FR-13 | 回答ログ | 質問・取得結果を `audit_log` / `redacted_answer_logs` に保存（スニペット本文は保存禁止、ID のみ） | 必須 |
| **FR-14** | **完全自前認証** | Argon2id パスワードハッシュ、HttpOnly+Secure+SameSite=Strict セッション Cookie、CSRF 二重送信、ロックアウト、管理者は TOTP MFA 必須 | 必須 |
| **FR-15** | **NTFS ACL Hybrid 同期** | スキャン時に `GetSecurityInfo` で SD 取得 + push 同期、クエリ時に TTL 5 分以内ならキャッシュ、超過時は pull verify | 必須 |
| **FR-16** | **ユーザ ↔ Windows SID マッピング** | `users.sid` カラム必須、管理者手動登録、未マップは全拒否 | 必須 |
| **FR-17** | **機能単位 ACL 自動導出** | `feature_acls` を `feature_mentions` 経由でファイル ACL の積集合から導出 | 必須 |
| **FR-18** | **On-Behalf-Of トークン伝播** | Codex CLI / `tools/*.py` から API 呼出時に依頼ユーザの認可を伝播 | 必須 |
| **FR-19** | **監査ログ閲覧 API** | 管理者専用、hash chain 検証付き | 必須 |
| **FR-20** | **ACL drift 検知ジョブ** | 日次で NTFS SD ハッシュと DB を突合、ずれを通知 | 必須 |
| **FR-21** | **バックアップ暗号化** | `state/` 全体を AES-256 で暗号化、鍵は DPAPI 保護 | 必須 |
| **FR-22** | **Azure OpenAI クライアント** | embedded モード時に `/ask` から Azure OpenAI を呼び出し、構造化結果のみを送信し回答生成 | 任意（embedded モード時のみ） |
| **FR-23** | **ユーザ管理 CLI** | `user-add` `user-list` `user-disable`（管理者専用） | 必須 |
| **FR-24** | **複数 target_root 対応** | `config/default.yaml` に複数の target_root（ローカル + UNC 複数）を `label` 付きで指定可能。ドメイン統合認証で接続 | 必須 |
| **FR-25** | **ネットワーク断耐性** | UNC アクセスのタイムアウト・リトライ回数を設定可能。該当ルートのみスキップして処理継続、エラーログに残す | 必須 |
| **FR-26** | **ランキング + ファセット** | TF-IDF + recency + folder_kind + project_relevance の **正規化加重平均** ([0,1] スケール、重み合計 1.0 に正規化)。ファセット 4 種（project_label / period / file_type / feature_category） | 必須 |
| **FR-27** | **代表ファイル選定** | 同名・近似ファイル群（**Unicode コードポイント編集距離 ≤ 3** + 先頭 2 文字完全一致）から `0.6 × recency_score + 0.4 × naming_score` 加重最大値で 1 件選定。**インデックス時に `file_groups` テーブルへ事前計算**、クエリ時は O(1) ルックアップ。タイブレークは `source_path` 辞書順昇順（冪等性確保）。バリアントは ACL フィルタ後の `variants[]` のみ含む | 必須 |
| **FR-28** | **クリッカブルパス + パスコピー** | UNC パスを含むパスをクリッカブル表示、3 形式（生パス / Markdown / チケット引用）でクリップボードコピー。コピー操作も監査ログに記録。Explorer 起動は Q-11 確定までは best-effort | 必須 |
| **FR-29** | **影響範囲調査 API（カテゴリ分類器付き）** | `GET /impact-analysis?feature=X` で共起機能・関連ファイルを要件 / 設計 / 実装 / テスト / その他（other）の 5 カテゴリに分類。**分類は命名規則 + フォルダ階層のルールベース**、判定不能は `other`。**F1 ≥ 0.7** を目標 NFR とする | 必須 |
| **FR-30** | **プロジェクト横断 API** | `GET /feature-projects?feature=X` で機能 X が出現する全プロジェクト（target_root.label）一覧を `{project_label, first_seen, last_modified, file_count}` 形式で時系列ソート可能に返す | 必須 |
| **FR-31** | **StorageBackend 抽象化** | スキャン対象を `StorageBackend` インターフェース経由で取得。実装プロファイル: `LocalFsBackend` / `UNCBackend`（PoC）。将来 `SharePointBackend` `S3Backend` `BoxBackend` を追加破壊なしで実装可能 | 必須 |
| **FR-32** | **ファイル分類器（辞書バージョニング付き）** | `requirements / design / implementation / test / other` の 5 値分類器。判定根拠: 命名規則辞書 + フォルダ階層 + 拡張子。**辞書はバージョン管理**、辞書変更時は `feature_mentions.classifier_version` と突合し古いエントリを **再分類ジョブ** で自動更新。`other` カテゴリのファイルは検索結果には含めるが、AC-07.2 の `categorized.other[]` 配列に分離 | 必須 |
| **FR-33** | **辞書二層管理 + AI 自動発見（v1.0 改訂）** | 分類器辞書を 2 層に分離: **汎用層**（リポジトリ管理、`_設計` `_要件` 等）と **業務固有層**（DPAPI 保護下の別ストア、機密語彙含む可）。**業務固有層は AI 自動発見（FR-35）** で構築: スキャン後に `other` カテゴリ多発フォルダから候補語を Codex CLI / Azure OpenAI に提案させ、管理者が UI でワンクリック承認すると `state/dict/business.dpapi` へ追加。**業務担当者ヒアリングは PoC では不要**。AI 提案の承認・拒否は監査ログに記録 | 必須 |
| **FR-35** | **辞書候補語の AI 自動発見（v1.0 新規）** | スキャン後の集計フェーズで以下を実施:<br>(1) `other` カテゴリ多発フォルダのファイル名・本文中の頻出パターンを集計<br>(2) Codex CLI (external モード) または Azure OpenAI (embedded モード) に候補語の分類提案を依頼<br>(3) 提案結果を管理画面に蓄積、管理者が承認/拒否<br>(4) 承認語は `business.dpapi` 業務固有層へ追加、辞書バージョンをインクリメント、再分類ジョブをトリガ。**LLM 送信内容は NFR-S-11/20 に従い機密化**（フォルダ名・候補語のみ送信、本文スニペットは送らない）。**管理者の承認操作は step-up MFA (FR-34) 必須** | 必須 |
| **FR-34** | **管理者操作 step-up MFA（v0.8 新規、v0.9 で監査ログ閲覧を追加）** | 管理者の権限操作（**ユーザ追加 / 無効化 / TOTP リセット / 業務固有辞書編集 / 監査ログ閲覧（FR-19）**）は **step-up MFA 必須**。**直前 5 分以内に TOTP が再入力されていない場合**、操作実行前に TOTP 再入力モーダル / API レスポンスで再入力を要求し、未入力では操作を一切実行しない。**監査ログ閲覧（FR-19 / `GET /admin/audit-log`）も Insider Threat 対策として特権操作扱い**で step-up 必須化（v0.9 拡張）。再入力 TTL は NFR-S-26 と整合 | 必須 |

---

## 6. 非機能要件 (NFR)

### 6.1 セキュリティ（中核）

| ID | 項目 | 内容 |
|---|---|---|
| NFR-S-01 | 機密管理 | API キー・Azure OpenAI エンドポイントは `.env` または DPAPI 保護下のシークレット管理。コード直書き禁止 |
| NFR-S-02 | LLM 送信制限（強化、v0.7 整合、v0.8 で根拠 ADR 明示） | **Windows Filtering Platform (WFP) で OS 強制**：プロセス単位の outbound `default-deny` を強制。許可は Azure OpenAI テナントの**特定 FQDN を厳格一致**（ワイルドカード禁止）+ Azure 公開 IP レンジ + SNI 検証 + 証明書チェーン検証。**アプリ層 `EgressPolicy` は二重防御**として併用（OS 層失敗時の補助、アプリ層のみでの遮断には依拠しない）。**根拠 ADR**: **ADR-008（egress 多層防御の方針）+ ADR-014（EgressPolicy は Windows 固定の具象クラスでありポート化しない）由来** |
| NFR-S-03 | raw 不可侵 | `raw/` 配下は LLM / UI から書き換え不可 |
| NFR-S-04 | 入力バリデーション | API パラメータの正規化と長さ制限、SQL/FTS5 インジェクション対策 |
| **NFR-S-05** | **認証必須** | 全 API・CLI・Web UI で認証済みセッション必須。匿名アクセス禁止 |
| **NFR-S-06** | **機能 + ファイル単位 ACL** | フォルダ単位ではなく、機能単位とファイル単位で ACL を適用（NTFS ACL を真実の源とする） |
| **NFR-S-07** | **アクセス拒否表示** | 拒否時は **403 エラー** を返す（隠蔽方式は不採用、404 とは区別しない統一フォーマット） |
| **NFR-S-08** | **OS レベル隔離** | `raw/converted/` `wiki/` `state/index.db` は専用サービスアカウント `feature-locator-svc` のみがアクセス可能。NTFS ACL で継承遮断 |
| **NFR-S-09** | **wiki/ 配信制限** | `wiki/` 自動生成物はファイル直公開せず、**API 経由で ACL 適用後に配信** |
| **NFR-S-10** | **類似計算前 ACL フィルタ** | `/similar-features` の ACL 適用は類似スコア計算 **前** に完了（スコア分布からの漏洩防止） |
| **NFR-S-11** | **LLM 連携範囲** | LLM 連携は Azure OpenAI（社内テナント）に限定。Azure OpenAI 側のデータ保持・人手レビューは OFF 設定必須。external モード（デフォルト）では LLM 呼出なし |
| **NFR-S-12** | **Fail Closed** | ACL ストア / users DB 障害時は全クエリを 503 で拒否 |
| **NFR-S-13** | **監査ログ改ざん防止** | `audit_log` に hash chain（前行 sha256 を当行に含める）、機密スニペット本文は保存禁止、`feature_id` のみ |
| **NFR-S-14** | **ログマスキング** | 構造化ログにファイル名・スニペット・機能名を平文出力しない、ID のみ |
| **NFR-S-15** | **AI エージェント Delegation** | Codex CLI / MCP からのリクエストは **依頼ユーザの On-Behalf-Of トークン** で認可。サービストークン単独でのクエリは拒否 |
| **NFR-S-16** | **FTS5 物理隔離方式** | `state/index.db` は DB 全体暗号化を行わず、**サービスアカウント排他の NTFS ACL** で保護。バックアップ時のみ AES-256 暗号化 |
| **NFR-S-17** | **サイドチャネル正規化（AC 化済）** | 応答時間差を p95 で 50ms 以内に正規化。**検証 AC**: `/search-feature` で不可視ヒット 0%/50%/100% の 3 母集団 (各 100 サンプル) を計測し、p95 応答時間の最大差 ≤ 50ms を CI で確認。**マージン共有**: NFR-P-11 の合算 600ms 内マージン 50ms と **共有**（独立加算しない、二重マージン禁止） |
| **NFR-S-18** | **シークレット保管** | パスワードハッシュ・セッション署名鍵・hash-chain 鍵・Azure OpenAI API キーは DPAPI で保護。`.env` 平文禁止 |
| **NFR-S-19** | **PoC データ分離契約** | ダミーディレクトリ以外のスキャン追加は明示承認、CI で実機パス検出 |
| **NFR-S-20** | **機能名機密扱い** | 機能名そのものを機密として扱う。検索結果・ログ・Wiki に出現する機能名は要求ユーザの可視リスト内に限定 |
| **NFR-S-21** | **LLM 回答検証** | embedded モード時、LLM 回答中のファイル名・機能名・パスが要求ユーザの可視リスト内かを post-condition で検証。違反時の挙動は AC-05b.3 に従う（全体破棄 + 汎用エラー + リトライ禁止） |
| **NFR-S-22** | **SID 再利用検知** | Windows SID は削除アカウントの SID が再付与されうる。新規 SID 紐付け前に `LookupAccountSid` + tombstone 検査で再利用を検知、検知時は **全プロセス内 Bitmap キャッシュをパージ** してから紐付け。**パージ完了 SLA ≤ 30 秒**、SID 再利用検知ジョブは日次実行 |
| **NFR-S-23** | **DPAPI スコープ** | パスワードハッシュ・セッション署名鍵・hash-chain 鍵は **マシンスコープ DPAPI** で保護（サービスアカウント切替時の復号不能リスク回避） |
| **NFR-S-24** | **Read-Only Source（v0.7 新規・ADR-011 整合）** | `target_roots`（UNC + ローカル）は **厳格に読取専用**。Feature Locator は target_roots に **いかなる書込・更新・削除も行わない**。Scanner プロセスは読み取り API のみを使用（書込 API の使用禁止）。NTFS ACL レベルでサービスアカウント `feature-locator-svc` に **読取権限のみ付与し、書込権限を剥奪**（Deny ACE もしくは Grant 不付与）。例外: ADR-016 staging コピー先 `state/staging/` への書込のみ許可（target_roots 外） |
| **NFR-S-25** | **Read-Only 検証（v0.7 新規）** | Scanner コード（`scanner.*` パッケージ）における書込 API (`open(mode='w'|'a'|'x'|'r+')` / `os.remove` / `os.rename` / `shutil.copy*` の target_roots 配下宛 等) の使用を **import-linter + AST custom lint で CI 禁止**、違反時は PR merge ブロック。**Windows Security 監査ログ**（オブジェクトアクセス監査）で書込試行を観測、月次レビューでゼロを確認 |
| **NFR-S-26** | **step-up MFA セッション TTL（v0.8 新規、v0.9 で SMART Measurable 補強）** | FR-34 管理者操作の step-up MFA セッションは **TTL 5 分**。ログイン時の TOTP 入力後 5 分以内は管理者の権限操作（ユーザ追加 / 無効化 / TOTP リセット / 業務固有辞書編集 / 監査ログ閲覧）を許可、5 分を超過した場合は **個別操作直前に TOTP 再入力を強制**。step-up セッションは操作 1 件ごとに更新される（rolling）のではなく **固定 TTL（最初の TOTP 入力時刻から 5 分）**、機密性優先。step-up タイムアウト時の API レスポンスは `401 {"error":"step_up_mfa_required"}` を返却。<br>**SMART Measurable 検証手順（v0.9 で AC-46 として AC 化）**:<br>(1) TOTP 入力成功時刻を **`audit_log` に記録**（`action='totp_verified'`、`timestamp` UTC ミリ秒精度）<br>(2) 管理者の権限操作 API 呼出時、**API ミドルウェアで「操作時刻 - 直前 `totp_verified` 時刻 ≤ 300 秒」を検証**、超過時は 401 `step_up_mfa_required`<br>(3) **CI E2E**: `FakeClock`（NFR-M-12）で 5 分超過を強制し、操作前に `401 step_up_mfa_required` が返ることを確認、+ 4 分時点で操作が 200 OK で通過することも検証（AC-46） |

### 6.2 信頼性

| ID | 項目 | 内容 |
|---|---|---|
| NFR-R-01 | 部分失敗の許容 | 1 ファイルの変換失敗で全体処理を停止しない |
| NFR-R-02 | エラー記録 | `conversion_error` および `change_log` `run_logs` に残す |
| NFR-R-03 | 冪等性 | 同じ入力で `daily` を再実行しても結果が安定する |
| ~~NFR-R-04~~ | Fail Closed | **削除（NFR-S-12 と完全重複、§6.7 ACL Authority の責務テーブルから参照）** |
| **NFR-R-05** | **ACL 反映 SLA** | 権限剥奪から検索結果反映まで ≤ 5 分（L1 キャッシュ TTL と一致） |
| **NFR-R-06** | **インデックス × ACL 整合性** | インデックス更新と ACL 同期のトランザクション整合性を保つ |
| **NFR-R-07** | **UNC 部分継続** | 1 つの UNC ルートが到達不能でも、他ルートのスキャン・検索を継続。ヘルスチェックで各ルートの到達状況を返す |
| **NFR-R-08** | **UNC タイムアウト・リトライ** | 1 ファイルアクセス: 30 秒タイムアウト・3 回リトライ。ルート単位の継続的失敗時はサーキットブレーカ動作 |
| **NFR-R-09** | **Scanner staging コピー（v0.7 新規・ADR-016 整合、v0.8 で TTL 運用ルール明記）** | Office 系ファイル（`.xlsx` / `.docx` / `.pptx` / `.xls` / `.ppt` / `.doc`）は **読込前にローカル `state/staging/` へコピー** してから Markdown 変換を実施。target_roots 上の原本に対して **読込専用ストリーム → ローカルコピー → 変換** の順序を厳守し、Office 自身のロックや AV スキャンとの競合を回避（NFR-S-24 Read-Only 例外として staging 先のみ書込許可）。<br>**staging TTL 運用ルール（v0.8）**:<br>(1) **正常系**: 変換完了後（成功 / Markdown 出力確定後）に **即削除**（同期 unlink）<br>(2) **異常系**: 変換失敗・プロセスクラッシュ等で削除されなかった staging ファイルは **GC ジョブが上限 1 時間 TTL** で破棄（mtime 基準、起動時 + 15 分毎に走査）<br>(3) **DPAPI 保護不要**: staging は読込専用一時領域でありサービスアカウント排他 NTFS ACL で保護（NFR-S-08 と整合）、追加暗号化なし |

### 6.3 性能

| ID | 項目 | 内容 |
|---|---|---|
| **NFR-P-01** | 検索応答時間 | `/search-feature` `/impact-analysis` の p95（ファセット集計を含む合算）= **温時 ≤ 600ms / 冷時 ≤ 2,000ms**（1 万ファイル規模、可視率 50%）。**温時定義**: 同一クエリを 3 回連続実行し、3 回目以降を計測（L1 Bitmap キャッシュ温時） |
| NFR-P-02 | 差分処理 | 全件再処理しない、変更ファイルのみ再変換・再集計 |
| NFR-P-03 | 大規模耐性 | 10 万ファイル規模を視野 |
| **NFR-P-04** | **可視 file_id 集合構築** | 10 万ファイル × 1 ユーザで ≤ 200ms（Roaring Bitmap 演算） |
| **NFR-P-05** | **NTFS ACL 差分再評価** | 1,000 ファイル変更で ≤ 30 秒 |
| **NFR-P-06** | **類似計算順序** | ACL フィルタ完了後に類似計算実行（スコア不変条件） |
| **NFR-P-07** | **ACL 3 層キャッシュ（v0.7 注記）** | L1 プロセス内 Bitmap (TTL 5 分) + L2 SQLite `acl_cache` (TTL 15 分) + L3 イベント駆動事前計算。**Bitmap snapshot 永続化は採用しない**（ADR-015：機密性リスクと運用複雑化のトレードオフを許容しない）。**コールドスタート時は L2 から並列再構築**し、同一ユーザの並列リクエストは singleflight でまとめて **thundering herd を回避**。L1 暖機完了までは L2 ヒットで応答（NFR-P-11 ACL 50ms は L2 ヒット前提と整合） |
| **NFR-P-08** | **UNC スキャンスループット** | 1 ルートあたり 1 万ファイルの差分検知を ≤ 15 分（SMB 経由・1Gbps LAN 前提） |
| **NFR-P-09** | **ファセット集計遅延** | ファセット件数算出の追加遅延 ≤ 100ms（NFR-P-01 の合算 SLA 600ms に含まれる） |
| **NFR-P-10** | **ベンチ規模** | 性能 NFR は 1 万ファイル × 100 ユーザ × 可視率 50% を主要シナリオとし、10 万ファイル時の劣化曲線を別計測 |
| **NFR-P-11** | **600ms 予算配分** | NFR-P-01 合算 p95 ≤ 600ms の段階別予算: **ACL フィルタ ≤ 50ms / FTS5 検索 ≤ 200ms / リランキング ≤ 150ms / ファセット集計 ≤ 100ms / 最終 AccessCheck (TOCTOU 対策) ≤ 50ms / マージン 50ms**。**並列化を許容**（各段の値は当該段が直列実行された場合の上限）。**ACL 50ms は L2 ヒット前提**、L1/L2 ミス時の NTFS pull verify は **非同期**で実行し、結果は事後検証（次クエリで反映）。各段の超過は SLA 違反として alert。NFR-S-17 50ms はマージン 50ms と共有 |

### 6.4 保守性

| ID | 項目 | 内容 |
|---|---|---|
| NFR-M-01 | 構造化ログ | JSON ログを `state/run_logs/` に出力（マスキング適用） |
| NFR-M-02 | ヘルスチェック | `GET /health` を提供 |
| NFR-M-03 | テスト | pytest で各モジュールを最低 1 ケースずつカバー |
| NFR-M-04 | 設定外出し | `config/default.yaml` で対象パス・拡張子・LLM モード等を変更可能 |
| **NFR-M-05** | **ACL コードカバレッジ** | **ACL フィルタコア限定**（キャッシュ・I/O 層除く）: 行 95% / 分岐 90% / **ミューテーション 70%**。フィルタコア = `AccessControlledRepository` および認可ミドルウェアのみ |
| **NFR-M-06** | **認可ネガティブテスト** | 認可バイパス系ネガティブテスト 50 ケース以上を CI 必須通過。等価分割で重複削減後の有効ケースを 50 件とする |
| **NFR-M-07** | **ACL マトリクス E2E** | 毎 PR は **pairwise（n-wise）** で代表組合せのみ実行（30 分以内）、**夜間 cron で全網羅マトリクス E2E** を実行 |
| **NFR-M-08** | **Wiki 漏洩スキャン** | 生成された `wiki/` を「不可視ユーザ視点」で grep し、機密機能名混入を検知。機能 ID と alias 集合の両方で照合、CI で diff レポート化 |
| **NFR-M-09** | **障害注入テスト** | 以下 8 シナリオを CI で月次実行: (1) UNC 断 / (2) ACL ストア障害 / (3) DPAPI 復号失敗 / (4) On-Behalf-Of 改ざん / (5) TOCTOU / (6) L1 Bitmap キャッシュ汚染 / (7) SID 再利用 / (8) NTFS ACL 評価例外 + DB ファイルロック競合 |
| **NFR-M-10** | **境界強制 (import-linter、v0.7 用語整合)** | `api.handlers` → `db.raw` / `sqlite3` への直接 import を **import-linter による CI 強制**で禁止する（**ランタイム guard は採用せず**、振る舞いとして禁止を CI で担保）。違反時は PR merge をブロック。AST custom lint も併用 |
| **NFR-M-11** | **テストフック契約（v0.7 拡張）** | **Storage / Search / LLM の 3 ポート**（NFR-C-06 / NFR-C-07 / NFR-C-05）に加え、**具象クラス Acl / Credential / Egress**（NFR-C-08 / NFR-C-09 / NFR-S-02 アプリ層）も **環境変数フラグ `FL_TEST_SIMULATE_*`** によりフック可能とする（例: `FL_TEST_SIMULATE_ACL_PROVIDER_FAILURE=1` / `FL_TEST_SIMULATE_EGRESS_BLOCK=1` / `FL_TEST_SIMULATE_STORAGE_TIMEOUT=1`）。フックは本番ビルドでは無効化（ビルドフラグで除去）、テストバイナリでのみ有効。本番コードへの侵襲を防ぐ |
| **NFR-M-12** | **Clock / Random / FileSystem Port（v0.7 新規・ADR-017 整合、v0.8 でスコープ明示）** | テスト決定論性のため、時刻取得・乱数生成・ファイルシステムアクセスを **Clock / Random / FileSystem の 3 ポート**として抽象化（DI 注入）。実時間 `sleep` / `time.time()` / `random.*` / `pathlib` 直接呼出のテスト依存を排除し、TTL / cursor ランダム化テストの **flaky を回避**。本番実装は `SystemClock` / `SecureRandom` / `RealFileSystem`、テストは `FakeClock` / `SeededRandom` / `InMemoryFileSystem`。<br>**CI 強制スコープ（v0.8）**: import-linter による直接呼出禁止は **`scanner.*` および `repositories.*` パッケージ配下に限定**（コアロジック層）。CLI エントリポイント `cli.*` / 設定読込 `config.*` / 起動シーケンス層は対象外（決定論性要求が弱く、`pathlib` 等の直接利用を許容） |

### 6.5 互換性

| ID | 項目 | 内容 |
|---|---|---|
| NFR-C-01 | OS | Windows 11 を主、Linux でも動作（ただし NTFS ACL 機能は Windows 限定） |
| NFR-C-02 | Python | 3.11 以上 |
| NFR-C-03 | パス処理 | Windows パス・日本語ファイル名を破壊しない |
| NFR-C-04 | 文字コード | UTF-8 を基本 |
| NFR-C-05 | LLM プロバイダ | Azure OpenAI を一次サポート、`LLMAdapter` インターフェース経由で差し替え可。egress 制約は別レイヤ `EgressPolicy` で管理（分離） |
| **NFR-C-06** | **StorageBackend 抽象（v0.7 注記追加）** | `StorageBackend` インターフェース（ポート）を定義し、`LocalFsBackend` / `UNCBackend` を PoC 実装。**ファイル取得責務のみ**（ACL は別）。将来の `SharePointBackend` / `S3Backend` / `BoxBackend` 追加が破壊的変更なしに可能（FR-31 と整合）。<br>**注記（ADR-014 整合）**: `AclProvider` / `BackendCredentialProvider` / `EgressPolicy` は **Windows 固定の具象クラスとして実装、ポート化しない**（PoC 範囲では実装プロファイル 1 つのみ・複数実装の必要性が現時点で存在しない）。Hexagonal の主要 3 ポートは Storage / Search / LLM の 3 つに縮退する（ADR-014） |
| **NFR-C-07** | **SearchEngine 抽象（ACL 注入点付き、v0.7 明示）** | `SearchEngine` インターフェース（ポート）を定義し、PoC は `Fts5LexicalEngine`。**ACL 注入ポイント**を抽象境界に含める（PoC は pre-filter、将来の `VectorSemanticEngine` では ANN + Bitmap ハイブリッドに切替可）。**ベクトル移行時の ACL 注入点を明示**: `pre_filter(visible_ids: Bitmap)` メソッドを抽象境界に含め、ANN クエリ前段で必ず可視 ID Bitmap を渡す契約とする。NFR-S-10「ACL フィルタ → スコア計算」順序を抽象境界に組み込む |
| **NFR-C-08** | **AclProvider 具象クラス（v0.7 改訂、ポートではない）** | NTFS と非 NTFS 系（SharePoint / S3 等）を統一する目的の **抽象ポートではなく、Windows 固定の具象クラス**として実装（ADR-014）。PoC 実装: `NtfsAclProvider`（単一実装、差し替え予定なし）。Effective Rights 解決責務はこの具象クラスが持つ。将来非 NTFS 系を追加する必要が生じた時点でポート化を再検討する |
| **NFR-C-09** | **BackendCredentialProvider 具象クラス（v0.7 改訂、ポートではない）** | backend 別の認証情報取り回し（ドメイン統合 / OAuth / IAM / PAT 等）を統一する目的の **抽象ポートではなく、Windows 固定の具象クラス**として実装（ADR-014）。PoC 実装: `DpapiCredentialProvider`（DPAPI マシンスコープでのドメイン統合認証 credential 保管、単一実装）。**ローテーション間隔**: 90 日（OAuth refresh token 含む）、**再認証 SLA**: 失効検知から 5 分以内に再認証フロー開始、ローテーション失敗時は **affected backend のみ Fail Closed**、他は継続。将来 Key Vault / 非 Windows 環境対応の必要が生じた時点でポート化を再検討 |

### 6.6 運用

| ID | 項目 | 内容 |
|---|---|---|
| **NFR-O-01** | **PoC → 本番スキーマ同一性** | PoC スキーマと本番スキーマを同一に保つ、差分はデータのみ |
| **NFR-O-02** | **監査レビュー必須** | PoC 段階で監査担当のレビューを通過させる（受入条件に含む） |
| **NFR-O-03** | **デフォルト LLM モード** | `llm.mode` のデフォルトは **external**（Feature Locator は LLM を呼ばない） |
| **NFR-O-04** | **UNC ルート設定外出し** | 複数の target_root（ローカル + UNC 混在）と各種ネットワークパラメータは `config/default.yaml` で変更可能、再起動なしで再読み込みできること |
| **NFR-O-05** | **本番昇格時再校正フェーズ** | PoC ダミーデータと本番実データの語彙分布が異なるため、本番昇格時に以下を **必須フェーズ** として実施:<br>(1) **分類器辞書**: FR-35 AI 自動発見ジョブを本番データで実行、管理者が候補語を一括承認/拒否（業務担当者ヒアリングは廃止）<br>(2) **ランキング重み**: 本番データで重みを再調整、nDCG@20 が本番 gold-set で 0.75 以上を達成<br>(3) **gold-set**: ダミー語彙→本番架空語彙へ置換、50 件達成（PoC では 20 件可）<br>(4) **F1 再計測**: マクロ F1 ≥ 0.7 を本番 gold-set で達成<br>(5) **NTFS 健全性スキャン** (旧 Q-09、v0.7 で ADR-011 Read-Only ポリシーに統合): 孤児 SID / Everyone:Full / 循環継承の検出に加え、target_roots の **Read-Only ACL 設定が正しく適用されているか**（サービスアカウントに書込権限が付与されていないこと）も検証<br>**完了判定指標**: 上記 5 項目すべて達成かつ監査担当の承認 |
| **NFR-O-06** | **audit_log 非同期キュー（v0.7 新規）** | 100 同時 `/ask` で hash chain の直列計算がボトルネック化する懸念に対応するため、API ハンドラは audit_log を **in-process キュー** に enqueue するのみ。専用 writer タスク（asyncio coroutine）が **100ms ごとに drain** して hash chain 計算と永続化を実施。<br>**応答時の永続化遅延**: 最大 100ms を許容（NFR-S-13 hash chain 整合性は最終的に担保）。<br>**キューあふれ時**: バックプレッシャを返し **503 fail-closed**（監査ログ書込不能時は API を受け付けない、機密性優先）。<br>**キュー深さ上限**: 1,000 イベント。<br>**writer タスク障害時**: 全 API 503 + alert |

### 6.7 ACL Authority（認可の単一責務境界）

ACL 関連要件が複数の NFR / FR に分散することによる責務漏れを防ぐため、本セクションで **ACL Authority** を単一責務として定義する。

| 関係 ID | 責務範囲 | 配置 |
|---|---|---|
| NFR-S-06 / FR-17 | 機能 + ファイル ACL 判定ロジックの唯一の実装 | `AccessControlledRepository` 内 |
| NFR-S-10 / AC-07.3 | 全検索系 API は ACL フィルタを **計算 / 集約 / スコアリングの前** に適用 | API ミドルウェア |
| FR-15 | NTFS Hybrid 同期 (push on scan + pull verify) | スキャナ + クエリパス両方 |
| NFR-S-09 | wiki/ 配信時の ACL 適用 | wiki 配信 API |
| NFR-S-21 / AC-05b.2/3 | LLM 入出力の post-condition 検証 | embedded モード API ハンドラ |
| NFR-S-12（旧 NFR-R-04 を統合） | ACL ストア障害時の Fail Closed | 全 API 共通 |
| FR-19 / NFR-S-13 | 監査ログへのアクセス試行記録 | 全 API ミドルウェア |

**設計原則（振る舞い規定、v0.7 用語整合）:**
1. ACL 判定は `AccessControlledRepository` 経由でのみ実行される。**API ハンドラ層から DB / FTS5 への直接アクセス経路が存在してはならない**（振る舞いとしての禁止 — import-linter で CI 強制、ランタイム guard は採用しない）
2. 各 API ハンドラは Repository 経由で取得した「可視 ID 集合」だけを受け取り、生 ACL ロジックを触らない
3. ACL 関連の単体テストは `AccessControlledRepository` に集中、API レイヤは「Repository が正しい場合の振る舞い」のみテスト

**強制機構（NFR-M-10、v0.7 整合）:**
- **import-linter** で `api.handlers` → `db.raw` / `sqlite3` への import を **CI 強制で禁止**、違反時は **PR merge をブロック**（ランタイム guard は採用せず、振る舞いとして禁止を CI で担保）
- パッケージ分離: `db.raw` は `__all__` で公開を最小化、内部利用は `db.repositories` 経由のみ
- 補助として AST custom lint で `sqlite3.connect` / 生 `MATCH` クエリの api 層出現を検出

### 6.8 検索品質（プライマリ品質要件 — ノイズ排除最優先）

ユーザ確定: 最も避けたい失敗体験は「結果が多すぎて埋もれる（ノイズ）」。これに応じて以下を必須化:

| ID | 項目 | 内容 |
|---|---|---|
| **NFR-Q-01** | **デフォルト件数制限** | 検索結果は既定で上位 N 件（推奨 20）のみ返却、ファセット集計は別途返す |
| **NFR-Q-02** | **代表ファイル必須** | 同名・近似ファイル群（編集距離 / 命名規則類似）は **代表 1 件 + 関連バリアント** として返す。完全平坦リストにしない |
| **NFR-Q-03** | **スコア閾値** | 設定可能な最小スコア未満の結果は隠す（既定 0.3） |
| **NFR-Q-04** | **ランキングシグナル明示** | スコア構成（TF-IDF / recency / フォルダ種別 / プロジェクト関連度）の重み付けを `config/default.yaml` で調整可能 |
| **NFR-Q-05** | **重複統合** | 同一 sha256 のファイルは検索結果で 1 件にマージ、別パス一覧は折りたたみ表示 |
| **NFR-Q-06** | **ファセット標準** | プロジェクト（target_root.label）/ 期間（最終更新）/ ファイル種別（拡張子）/ 機能カテゴリ（要件・設計・実装・テスト）の 4 ファセットを既定提供 |
| **NFR-Q-07** | **取りこぼし防止（補完的・AC 化済）** | alias 拡張・近傍語展開を内部で実施。alias によるヒット元は結果メタデータに記録。**検証 AC**: クエリ「A機能」で alias「A 機能」（半角スペース）含むヒットも返却、各ヒットの `matched_via: "alias"` フィールドで記録、CI で `alias_recall ≥ 0.9` を gold-set で確認 |
| **NFR-Q-08** | **検索品質ベンチ（ダミー限定）** | ダミーデータに gold-set 50 クエリ + 正解集合を用意、**nDCG@20 ≥ 0.75 / MRR ≥ 0.6** を CI 必須通過。**gold-set はダミー語彙（架空機能名）のみで構成**（NFR-S-20 整合）。**作成主体**: PoC チームがダミー語彙で初版を作成、その後クラウドソーシングで拡充（PoC は 20 件で開始可、本番昇格時に 50 件達成）。**CI 並列度** = 4、**回帰閾値** = 前回 main ブランチ比 -5% で fail。CI 実行時間目標 ≤ 5 分 |
| **NFR-Q-09** | **分類器精度** | FR-29 / FR-32 のカテゴリ分類器は gold-set でテストし、**マクロ F1 ≥ 0.7** を満たす。**gold-set は train / eval split に分離**、F1 は **eval split のみ** で判定（学習データ流用防止） |

---

## 7. 制約

| 種別 | 内容 |
|---|---|
| 技術 | Python 3.11+, FastAPI, Typer, SQLite + FTS5, markitdown, Azure OpenAI SDK, `pywin32`（NTFS ACL 取得） |
| プラットフォーム | **Windows 11 必須**（NTFS ACL + UNC + DPAPI に依存） |
| 認証 | 完全自前（IdP 連携なし）、管理者手動登録、サービスアカウントは **Windows ドメイン統合認証** で UNC アクセス |
| ACL | NTFS が真実の源、機能 + ファイル単位 |
| ネットワーク | 複数の UNC ルート + ローカル混在を許容、SMB 経由、各ルートに `label` 付与 |
| LLM | Azure OpenAI（社内テナント）限定、デフォルトは external モード（呼出なし） |
| データ | `raw/` 配下は不可侵、`wiki/` は API 経由配信のみ、PoC はダミーデータ限定 |

---

## 8. 用語定義

| 用語 | 定義 |
|---|---|
| Feature | 機能名候補語（機能 / 画面 / API / 処理 / 要件 / バッチ / 帳票）。**それ自体が機密** |
| Alias | Feature の別名・表記揺れ |
| Mention | 特定ファイル内での Feature 出現箇所（スニペット付き） |
| Folder Profile | フォルダ単位の種別・主題・代表ファイル要約 |
| Evidence | 検索結果の根拠となるファイル + スニペット |
| raw | Markdown 化済み原典層（編集不可・サービスアカウント排他） |
| wiki | 自動生成される機能所在地図層（API 経由配信） |
| **NTFS ACL** | Windows ファイルシステムの ACL。本システムの **真実の源** |
| **Effective Rights** | NTFS 継承・拒否 ACE・グループ展開後の実効権限 |
| **SID** | Windows Security Identifier。`users.sid` に格納 |
| **On-Behalf-Of (OBO)** | エージェント経由呼出時に依頼ユーザの認可を引き継ぐトークン。略称 `OBO` |
| **external モード** | Feature Locator が LLM を一切呼ばないモード（デフォルト）。ユーザは Codex CLI を別途使用 |
| **embedded モード** | `/ask` 内部で Azure OpenAI を呼ぶモード |
| **Fail Closed** | ACL ストア障害時に全クエリを拒否する方針 |
| **hash chain** | 監査ログの改ざん検知用に前行 hash を連鎖させる方式 |
| **可視リスト** | 認証済みユーザがアクセス可能な file_id / feature_id / folder_id の集合 |
| **target_root** | スキャン対象ルート。ローカルパスまたは UNC パス、`label` で識別 |
| **UNC** | Universal Naming Convention。`\\server\share\path` 形式のネットワーク共有パス |
| **ドメイン統合認証** | Windows ドメインアカウントで UNC に SSO 接続する認証方式 |
| **代表ファイル (representative_file)** | 同名・近似ファイル群から `0.6 × recency + 0.4 × naming` で選定される 1 件。**canonical 用語**。他表現（推奨ファイル / 現行版自動推定 / representative）はこれに統一 |
| **バリアント (variants)** | 代表ファイル以外の同名・近似ファイル群、レスポンスでは折り畳み配列 |
| **ファセット** | プロジェクト / 期間 / ファイル種別 / 機能カテゴリ等で結果を絞り込む UI 概念 |
| **影響範囲調査** | ある機能 X の変更が影響する関連機能・関連ファイル・関連フォルダの一覧化 |
| **プロジェクト横断** | 複数の target_root にまたがる機能の出現マップ |
| **StorageBackend** | スキャン対象のファイル取得抽象。`LocalFsBackend` / `UNCBackend` 等の実装プロファイル。ACL は別抽象 |
| **AclProvider** | ACL 取得・Effective Rights 解決を担う **Windows 固定の具象クラス（抽象ポートではない）**。PoC 実装は `NtfsAclProvider` のみ（差し替え予定なし、ADR-014）。StorageBackend から分離 |
| **BackendCredentialProvider** | backend 別の認証情報取り回しを担う **Windows 固定の具象クラス（抽象ポートではない）**。PoC 実装は `DpapiCredentialProvider` のみ（差し替え予定なし、ADR-014） |
| **LLMAdapter** | LLM プロバイダ差し替え用インターフェース |
| **EgressPolicy** | 外部ネットワーク送信先のホワイトリスト制御（アプリ層）。OS 層は WFP |
| **WFP** | Windows Filtering Platform。OS レベル outbound default-deny の強制機構 |
| **SearchEngine** | 全文検索エンジン抽象。ACL 注入点を含む。PoC は `Fts5LexicalEngine` |
| **ACL Authority** | ACL 判定の単一責務境界。詳細は §6.8 |
| **gold-set** | 検索品質評価用の正解集合（クエリ + 期待結果）|
| **Read-Only Source (v0.7)** | target_roots に対する書込・更新・削除を一切行わない方針。NTFS ACL レベルでサービスアカウントから書込権限を剥奪し、Scanner コードでも書込 API 使用を CI で禁止する。ADR-011 |
| **staging コピー (v0.7)** | Office 系ファイルを target_roots から `state/staging/` へ読込専用ストリームでコピーしてから変換する方式。Office ロックや AV 競合を回避。ADR-016 |
| **Clock / Random / FileSystem Port (v0.7)** | テスト決定論性のため時刻 / 乱数 / ファイルシステムを DI 注入する 3 ポート。本番は実装、テストは Fake / Seeded / InMemory。ADR-017 |
| **audit_log 非同期キュー (v0.7)** | hash chain 直列計算による応答遅延を回避するため、API は in-process キューに enqueue のみを行い、専用 writer が 100ms 毎に drain する方式。NFR-O-06 |
| **step-up MFA (v0.9 定義追加)** | 特権操作の実行直前に **追加で TOTP 再入力を要求**する多要素認証の段階的強化方式。ログイン時 MFA とは別に、機密度の高い操作（管理者の権限操作・監査ログ閲覧）の **個別操作直前**に再認証を強制する。FR-34 / NFR-S-26 で定義 |
| **step-up セッション (v0.9 定義追加)** | TOTP 再入力後、**固定 TTL（NFR-S-26 で定義、PoC は 5 分）**の間だけ特権操作を許可する短期セッション。最初の TOTP 入力時刻から起算する固定 TTL であり、操作 1 件ごとに更新される rolling 方式ではない（機密性優先）。step-up セッション内の特権操作は TOTP 再入力不要で 200 OK 通過（AC-06.1 ポジティブパス / AC-46c） |

---

## 9. リスクと対策

| ID | リスク | 対策 |
|---|---|---|
| R-01 | LLM が存在しないパスを捏造 | embedded モード時、LLM 回答中のファイル名・機能名を可視リストで post-condition 検証 |
| R-02 | 旧資料を現行仕様と誤認 | `old/archive` 判定と警告表示 |
| R-03 | 巨大ファイルで処理停止 | `max_file_mb` でスキップ、エラー記録 |
| R-04 | 日本語ファイル名の文字化け | UTF-8 固定、パスサニタイズ規則を明文化 |
| R-05 | 機能名抽出の精度不足 | PoC はルールベース、後続で alias 拡張 |
| **R-06** | **`state/index.db` 単体漏洩で機能名一覧露出** | サービスアカウント排他 NTFS ACL、バックアップは AES-256 暗号化 |
| **R-07** | **類似スコアサイドチャネル** | ACL フィルタを類似計算前に適用、グローバルスコア返却禁止 |
| **R-08** | **応答時間サイドチャネル** | p95 差を 50ms 以内に正規化 |
| **R-09** | **wiki/ 直公開で漏洩** | ファイル直公開禁止、API 経由のみ |
| **R-10** | **Confused Deputy（Codex CLI）** | On-Behalf-Of トークン強制、サービストークン単独拒否 |
| **R-11** | **NTFS の「実は壊れている」問題（孤児 SID, Everyone:Full 等）** | PoC 後に NTFS 健全性スキャン別ジョブを実装、本番投入前に実施 |
| **R-12** | **TOCTOU** | レスポンス送信直前に最終 AccessCheck、TTL ≤ 60s |
| **R-13** | **ACL ドリフト** | 日次 drift 検知ジョブ、通知 |
| **R-14** | **answer_logs 集積化** | hash chain + 機密スニペット本文保存禁止 |
| **R-15** | **本番昇格時の監査却下** | PoC 段階で監査担当レビュー必須化 |
| **R-16** | **UNC 到達不能による全体停止** | ルート単位のサーキットブレーカ、該当ルートのみスキップして他継続 |
| **R-17** | **UNC スキャン遅延でクエリ性能悪化** | スキャンと検索の I/O 分離、ACL は事前計算済みキャッシュから引く |
| **R-18** | **検索ノイズ過多でユーザが投げ出す** | 代表ファイル選定 + スコア閾値 + ファセット標準化 + ランキング重み調整可能化 |
| **R-19** | **古い資料を現行と誤認したまま流用** | old/archive 警告強化、最終更新日表示、現行版自動推定（命名規則ベース）|
| **R-20** | **UNC パス文字列の Markdown エスケープ崩壊** | パスサニタイズ規則を専用モジュール化し、`\\` プレフィックスを安全にエンコード |

---

## 10. 受け入れ条件（PoC 完了判定）

### 基本機能（オリジナル 13 条）

1. `python -m feature_locator.cli daily --config config/default.yaml` が正常終了
2. `state/index.db` が生成される
3. `raw/converted/` に Markdown が出力される
4. `wiki/folders/` にフォルダページが生成される
5. `wiki/features/` に機能ページが生成される
6. `cli search-feature "A機能"` が関連フォルダを返す
7. `cli similar-features "A機能"` が類似機能を返す
8. `uvicorn` で API が起動
9. `/search-feature?query=A機能` が JSON を返す
10. Web UI で質問できる
11. 回答にフォルダ・ファイル・根拠スニペットが含まれる
12. `old_docs` 配下は注意表示される
13. `pytest` が通る

### 機密性・認可（v0.2 追加 8 条）

14. **匿名アクセスは全 API で 401 を返す**
15. **ユーザ A が ACL 未許可ファイルのパスを直接指定しても 403**
16. **`state/index.db` を OS の別ユーザで開いても拒否される**
17. **`wiki/` 配下を「不可視ユーザ視点」で grep し、機密機能名のヒットがゼロ**
18. **NTFS で権限剥奪後、5 分以内に検索結果から該当ファイルが消える**
19. **`audit_log` の hash chain 破壊を検知できる**
20. **Codex CLI からの呼出でも依頼ユーザの ACL が適用される（external / embedded 両モード）**
21. **監査担当のレビューを通過している**

### 性能（v0.2 追加 2 条）

22. **NFR-P-01 を満たす**（温時 p95 ≤ 600ms 合算、各段予算は NFR-P-11 に従う）
23. **権限剥奪から検索結果反映まで ≤ 5 分（NFR-R-05）**

### マルチルート・UNC・ユースケース（v0.3 追加 9 条）

24. **`config/default.yaml` に複数 target_root（ローカル + UNC 2 つ以上）を指定し `daily` が全ルートをスキャンする**
25. **1 つの UNC ルートを到達不能にしても他ルートのスキャンと検索が継続する**
26. **検索結果に target_root の `label` が含まれ、ファセットでプロジェクト絞り込みができる**
27. **`/impact-analysis?feature=X` が共起機能・関連ファイルを要件/設計/実装/テストカテゴリ別に返す**
28. **`/feature-projects?feature=X` が機能 X の出現プロジェクト一覧を時系列で返す**
29. **同名・近似ファイル群（v1/v2/最新 等）に対して代表 1 件が選定され、関連バリアントは折りたたみ表示される**
30. **検索結果の各ファイルにクリッカブルパスとパスコピー（生 / Markdown / チケット引用 3 形式）が動作する**
31. **デフォルトで上位 20 件 + 最小スコア閾値 0.3 が適用され、それを超える結果は「もっと見る」で展開される**
32. **既存案件流用と影響範囲調査の代表的なシナリオがダミーデータで E2E テスト化されている**

### v0.6 追加（孤立要件解消 + Iter 3 反映）

33. **FR-21 バックアップ暗号化**: `state/` 全体を AES-256 で暗号化したバックアップが生成され、サービスアカウント以外で復号できないことを CI で検証
34. **NFR-S-17 サイドチャネル正規化**: 不可視ヒット率 0%/50%/100% の応答時間差 p95 ≤ 50ms を CI で計測通過
35. **NFR-Q-07 alias 取りこぼし防止**: gold-set で `alias_recall ≥ 0.9` を達成
36. **NFR-M-09 障害注入 8 シナリオ**: 月次 CI ジョブが全シナリオで期待振る舞いに合致
37. **NFR-S-22 SID 再利用検知**: SID 再利用シナリオを注入し、L1 Bitmap キャッシュが 30 秒以内にパージされる
38. **NFR-M-10 import-linter**: `api.handlers` → `db.raw` の import を意図的に追加した PR がメイン保護ルールでブロックされる

### v0.7 追加（アーキ v0.3 §21.4 整合）

39. **NFR-S-24 Read-Only Source**: target_roots に対する Scanner プロセスからの書込・更新・削除を CI（import-linter + AST lint）で検出ゼロ、Windows Security 監査ログでも書込試行ゼロを確認
40. **NFR-S-25 Read-Only 検証**: サービスアカウント `feature-locator-svc` の NTFS ACL に target_roots への書込権限が付与されていないことをチェックリストで検証
41. **NFR-R-09 staging コピー**: Office 系ファイル変換時に target_roots 原本を直接開かず、`state/staging/` 経由で変換されることを E2E テストで確認
42. **NFR-O-06 audit_log 非同期キュー（v0.9 で論理依存順序を再整理）**:<br>**依存順序**: a (writer drain 継続が前提) → b (drain 周期 SLA で writer が機能していることを保証) → c (キュー深さ上限到達時の fail-closed)。c は a / b が満たされない場合のフォールバック動作。
    - **AC-42a (drain 継続 — 継続前提)**: 100 同時 `/ask` を 1 分間継続しても writer タスクが drain を継続し、writer タスク自体が落ちないことをベンチで確認（writer 生存が他 AC の前提）
    - **AC-42b (drain 周期 SLA — writer 動作品質)**: AC-42a 成立を前提に、writer タスクの drain 周期 ≤ 100ms（測定可能な閾値、p95 計測、超過時 SLA 違反 alert）
    - **AC-42c (キュー上限即時 503 — フォールバック)**: AC-42a / AC-42b の能力を超えた負荷下で、in-process キュー深さが上限 1,000 イベントに到達した瞬間、後続 API は即時 503 fail-closed を返す（ベンチで 1,000 件目以降ゼロ遅延 503 を確認）
43. **NFR-M-12 Clock/Random/FileSystem Port**: 主要テストスイートが `FakeClock` / `SeededRandom` / `InMemoryFileSystem` のみで決定論的に実行可能。`time.sleep` / `random.*` / `pathlib` 直接呼出の検出は **`scanner.*` および `repositories.*` パッケージ配下に限定**して import-linter で検出されないこと（CLI エントリポイント `cli.*` や設定読込 `config.*` 等の起動・ユーティリティ層は対象外）
44. **用語「物理的禁止」の完全排除（v0.9 で grep 範囲を明示）**: **規範部の §1〜§12 のみ**を対象として当該用語（「物理的禁止」「物理的に遮断」「物理的に禁止」）の出現がゼロ（CI grep で確認可能）。**ファイル冒頭の改訂履歴テーブル（§1 より前のメタデータ）および §13 改訂サマリは対比・差分追跡用途のため除外対象**。grep スクリプトは「`## 1. 背景と目的` から `## 13. v0.7 改訂サマリ` の直前まで」の範囲を切り出して検査する（実装例: `awk '/^## 1\. /,/^## 13\. /' 01_requirements.md | grep -E '物理的(禁止|に遮断|に禁止)'` で出力ゼロを確認、ただし `## 13.` 行自体は除外）

### v0.8 追加（DR Iter1 + ユーザ確定）

45. **FR-34 / NFR-S-26 管理者 step-up MFA（v0.9 で SSOT 化）**: ユーザ追加・無効化・TOTP リセット・業務固有辞書編集・**監査ログ閲覧（FR-19、v0.9 追加）**の **直前** に TOTP 再入力モーダル（Web UI）または `401 {"error":"step_up_mfa_required"}` レスポンス（API）が起動し、入力なしには操作が **一切ブロック** される。step-up セッション TTL の値は **NFR-S-26 を参照（SSOT）**、超過時は再入力強制を E2E テストで確認

### v0.9 追加（DR Iter2 反映）

46. **NFR-S-26 step-up MFA TTL 測定可能性（SMART Measurable 補強）**:
    - **AC-46a (TOTP タイムスタンプ記録)**: TOTP 入力成功時、`audit_log` に `action='totp_verified'`、`user_id`、UTC ミリ秒精度 `timestamp` が記録される（hash chain にも連結、NFR-S-13 整合）
    - **AC-46b (ミドルウェア検証)**: 管理者の特権操作 API 呼出時、API ミドルウェアが「操作時刻 - 直前 `totp_verified` 時刻 ≤ 300 秒」を検証、超過時は `401 {"error":"step_up_mfa_required"}` を即時返却（DB / FTS5 / Repository 呼出前に reject）
    - **AC-46c (ポジティブパス E2E)**: `FakeClock`（NFR-M-12）で TOTP 入力後 **4 分時点**で特権操作 API を呼出し、**200 OK で通過**することを CI E2E で確認
    - **AC-46d (ネガティブパス E2E)**: `FakeClock` で TOTP 入力後 **5 分超過**を強制し、特権操作 API 呼出前に `401 step_up_mfa_required` が返ることを CI E2E で確認

---

## 11. 残オープン論点（次フェーズで詰める）

| # | 論点 | 状態 |
|---|---|---|
| ~~Q-01~~ | PoC 対象範囲 | 解決: ダミーデータ限定 |
| ~~Q-02~~ | Web UI フレームワーク | FastAPI + Jinja2（軽量）で進める |
| ~~Q-03~~ | LLM プロバイダ | 解決: Azure OpenAI、external がデフォルト |
| ~~Q-04~~ | ベクトル検索 | 解決: 後回し（FTS + 文字列類似で開始） |
| ~~Q-05~~ | 認証 | 解決: 完全自前 + 管理者手動登録 + TOTP MFA（管理者）|
| Q-06 | デプロイ環境 | PoC はローカル、本番設計時に再検討（設計フェーズ持ち越し可）|
| ~~Q-07~~ | 機能名抽出 | 解決: ルールベースで開始 |
| Q-08 | スケジューラ | 手動 + 任意で Windows タスクスケジューラ（設計フェーズ可）|
| ~~Q-09~~ | NTFS 健全性スキャン実装時期 | **解決 (v0.7)**: ADR-011 Read-Only ポリシーに統合、NFR-O-05 本番昇格チェックリスト 5 項目目で NTFS 健全性スキャンに **target_roots の Read-Only ACL 検証**を含めて実施 |
| Q-10 | TOTP MFA の実装範囲 | 管理者必須、一般ユーザは任意（設計フェーズ可）|
| Q-11 | Web UI からの Explorer 起動方式 | FR-28 で best-effort に分離済（設計フェーズ可）|
| ~~Q-12~~ | ファイル分類器の判定ロジック | 解決 (v0.4): 命名規則辞書 + フォルダ階層 + 拡張子、F1 ≥ 0.7 |
| ~~Q-13~~ | 代表ファイル選定アルゴリズム | 解決 (v0.4): `0.6 × recency + 0.4 × naming` |
| **Q-14** | **ファセット件数の表示単位** | 件数表示は「ヒット数」 vs 「ユニークファイル数」 vs 「機能数」 — UX 検証で決定（設計フェーズで AC 化推奨） |
| ~~Q-15~~ | StorageBackend 拡張想定 | 解決 (v0.4): SharePoint 等への拡張を想定 |
| ~~Q-16~~ | 分類器辞書の owner | **解決 (v0.6 / v1.0 更新)**: PoC 実装チームが汎用層を作成、**業務固有層は AI 自動発見 (FR-35) + 管理者承認** で構築。業務担当者ヒアリングは廃止（NFR-O-05 / FR-33 / FR-35 に明記） |
| ~~Q-17~~ | gold-set の作成主体 | **解決 (v0.6)**: PoC チームがダミー語彙で初版 (20 件)、クラウドソーシングで 50 件へ拡充（NFR-Q-08 に明記）|

---

## 12. 次フェーズへの引き継ぎ

| 順 | ドキュメント | 主要トピック |
|---|---|---|
| 1 | `02_functional_design.md` | モジュール構成 / データフロー / ACL エンフォースメント層 / Hybrid 同期 / 機能単位 ACL 導出 / On-Behalf-Of / Wiki 配信 / LLM モード切替 / 画面遷移 |
| 2 | `03_api_design.md` | エンドポイント仕様 / 認証ヘッダ / 403 統一フォーマット / OpenAPI / On-Behalf-Of ヘッダ仕様 |
| 3 | `04_architecture.md` | コンポーネント図 / シーケンス図 / デプロイ構成 / 3 層キャッシュ / 多層防御 / 技術選定根拠 |

### 設計着手前に実施すべきスパイク（性能ベンチマーク）

1. NTFS `GetEffectiveRightsFromAcl` のスループット計測（1 万 / 10 万ファイル × 1〜100 並列）
2. FTS5 + Bitmap pre-filter の p95 計測（可視率 10%/50%/90% × コーパス 1 万/10 万）
3. L1 キャッシュミス時の劣化曲線（ACL 1,000 件変更直後の `/search-feature` p95）
4. **UNC 経由 SMB スキャンのスループット**（1 万ファイル × 1〜3 並列）
5. **ネットワーク断シミュレーション**（1 ルートの応答停止時の他ルート継続性）

---

## 付録 A: 設定ファイル例（`config/default.yaml`）

```yaml
# v0.6 サンプル
scan:
  target_roots:
    - path: "C:\\work\\local"
      label: "local-dev"
      backend: "local_fs"               # StorageBackend 種別 (FR-31)
    - path: "\\\\10.100.100.100\\work"
      label: "team-A-fileserver"
      backend: "unc"
    - path: "\\\\10.100.100.101\\work2"
      label: "team-B-fileserver"
      backend: "unc"
    - path: "\\\\10.100.100.102\\project_archive"
      label: "archive-2025"
      backend: "unc"
    # 将来例:
    # - path: "https://contoso.sharepoint.com/sites/docs"
    #   label: "sharepoint-docs"
    #   backend: "sharepoint"

  network:
    auth_mode: "domain_integrated"      # ドメイン統合認証
    timeout_seconds: 30
    retry_count: 3
    on_unreachable: "skip_and_log"      # 該当ルートのみスキップ
    circuit_breaker_threshold: 10

  include_extensions: [".xlsx", ".xls", ".docx", ".pptx", ".pdf", ".md", ".txt", ".csv"]
  exclude_dirs: [".git", "node_modules", "__pycache__"]
  old_archive_keywords: ["old", "archive", "backup", "bk", "deprecated", "廃止", "旧", "過去", "退避"]

auth:
  mode: "self_hosted"
  password_hash: "argon2id"
  session_ttl_minutes: 60
  totp_required_for_admin: true
  lockout_threshold: 5

acl:
  source: "ntfs"
  granularity: ["file", "feature"]
  sync_strategy: "hybrid"
  l1_cache_ttl_seconds: 300
  l2_cache_ttl_seconds: 900
  fail_mode: "closed"
  dpapi_scope: "machine"                # NFR-S-23 マシンスコープ
  pull_verify_mode: "async"             # NFR-P-11 L1/L2 ミス時は非同期
  sid_reuse_purge_sla_seconds: 30       # NFR-S-22

egress:
  enforcement: "wfp_strict"             # NFR-S-02 WFP + 厳格 FQDN + IP 制限
  allowed_fqdns:
    - "your-tenant.openai.azure.com"    # 厳格一致、ワイルドカード禁止
  allowed_ip_ranges:                    # Azure 公開 IP レンジ
    - "20.0.0.0/8"
  certificate_pinning: true

search:
  default_limit: 20
  max_limit: 100                        # 1 レスポンスの最大件数上限
  min_score_threshold: 0.3
  ranking_weights:
    tfidf: 0.5
    recency: 0.2
    folder_kind: 0.15
    project_relevance: 0.15
  ranking_auto_normalize: true          # 重み合計を 1.0 に強制正規化
  facets: ["project_label", "period", "file_type", "feature_category"]

representative_file:
  edit_distance_threshold: 3
  weight_recency: 0.6
  weight_naming: 0.4
  naming_rank: ["_最新", "_latest", "_v3", "_v2", "_v1", "_old"]

classifier:
  enabled: true
  dictionary_version: 1                 # FR-32 辞書バージョニング
  rebuild_on_version_change: true       # 古い feature_mentions を再分類
  general_layer:                        # FR-33 汎用層 (リポジトリ管理)
    requirements: { folder_patterns: ["requirements/", "要件/"], name_patterns: ["_要件", "_req"] }
    design:       { folder_patterns: ["design/", "docs/design/", "設計/"], name_patterns: ["_設計", "_spec"] }
    implementation: { folder_patterns: ["src/", "impl/"], extensions: [".py", ".java"] }
    test:         { folder_patterns: ["tests/", "test/"], name_patterns: ["_test", "_tc"] }
  business_layer_store: "state/dict/business.dpapi"   # FR-33 業務固有層 (DPAPI 保護)

llm:
  mode: "external"
  adapter: "azure_openai"               # LLMAdapter 種別 (NFR-C-05)
  endpoint_env: "AZURE_OPENAI_ENDPOINT"
  deployment: "gpt-4o"
  api_key_env: "AZURE_OPENAI_API_KEY"

egress_policy:                          # NFR-C-05 で分離
  allow: ["*.openai.azure.com"]
  deny_default: true

audit:
  enabled: true
  hash_chain: true
  log_path_protected: "state/audit/audit_log.db"
  retention_days: 365
```

---

## 付録 B: API 一覧（v0.3 確定版）

| エンドポイント | 概要 |
|---|---|
| `GET /health` | ルート別到達状況 / ACL ストア状態を含む |
| `POST /auth/login` | 自前認証ログイン |
| `POST /auth/logout` | ログアウト |
| `GET /search-feature` | 機能名検索 + ファセット + ランキング |
| `GET /similar-features` | 類似機能（両方可視のみ） |
| `GET /impact-analysis` | 影響範囲調査（新規・US-07） |
| `GET /feature-projects` | プロジェクト横断（新規・US-08） |
| `GET /folder-profile` | フォルダ説明 |
| `GET /evidence` | 根拠スニペット |
| `POST /ask` | 自然文質問（external / embedded で動作分岐） |
| `POST /copy-event` | パスコピー監査記録（新規・US-09） |
| `GET /admin/users` | ユーザ一覧（管理者） |
| `POST /admin/users` | ユーザ登録（管理者） |
| `GET /admin/audit-log` | 監査ログ閲覧（管理者） |

---

## 13. v0.7 改訂サマリ

アーキテクチャ設計書 v0.3 §21.4「要件 v0.7 同期作業」および ADR-011 / ADR-014 / ADR-015 / ADR-016 / ADR-017 と整合するため、v0.6 の表現を改訂した。本セクションは差分追跡用の一覧表である。

### 13.1 A. 既存記述の修正（用語「物理的禁止」の完全排除 + 抽象境界の整理）

| 対象 ID / 箇所 | 旧（v0.6） | 新（v0.7） | 根拠 |
|---|---|---|---|
| **NFR-S-02** LLM 送信制限 | 「物理的に遮断」（旧表現） | **WFP で OS 強制 + アプリ層 EgressPolicy は二重防御**（OS 層が一次、アプリ層は補助） | ADR-008 / 用語整合 |
| **NFR-M-10** 境界強制 | 「物理的に禁止」 | **import-linter による CI 強制（ランタイム guard は採用せず）** | ADR-004 / 用語整合 |
| **§6.7 ACL Authority** 設計原則 1 | 「物理的禁止」 | **直接アクセス経路が存在してはならない（振る舞いとしての禁止、import-linter で CI 強制）** | 用語整合 |
| **US-04 AC** | 「egress 層で物理的に遮断」 | **WFP (OS 強制) + アプリ層 EgressPolicy の二重防御で遮断** | NFR-S-02 整合 |
| **NFR-C-06** StorageBackend | 注記なし | **注記追加**: `AclProvider` / `BackendCredentialProvider` / `EgressPolicy` は **Windows 固定の具象クラス、ポート化しない**（PoC 範囲では実装プロファイル 1 つ） | ADR-014 |
| **NFR-C-07** SearchEngine | ACL 注入点を抽象境界に含む | **ベクトル移行時の `pre_filter(visible_ids)` メソッドを抽象境界に明示** | ADR-014 / NFR-S-10 |
| **NFR-C-08** AclProvider | 「抽象」 | **「具象クラス、ポートではない」**（PoC: `NtfsAclProvider`、単一実装） | ADR-014 |
| **NFR-C-09** BackendCredentialProvider | 「抽象」 | **「具象クラス、ポートではない」**（PoC: `DpapiCredentialProvider`、単一実装） | ADR-014 |
| **NFR-M-11** テストフック契約 | 各「抽象」に `simulate_failure()` | **Storage / Search / LLM の 3 ポート + 具象 Acl / Credential / Egress も環境変数フラグ `FL_TEST_SIMULATE_*` でフック可能** | ADR-014 / テスト容易性 |
| **NFR-P-07** ACL 3 層キャッシュ | 注記なし | **Bitmap snapshot 非採用、コールドスタートは L2 並列再構築 + singleflight で thundering herd 回避** | ADR-015 |

### 13.2 B. 新規 NFR 追加

| 新 ID | 名称 | 概要 | ADR |
|---|---|---|---|
| **NFR-S-24** | Read-Only Source | target_roots（UNC + ローカル）は厳格に読取専用、Scanner は書込 / 更新 / 削除を行わない、NTFS ACL でサービスアカウントの書込権限を剥奪 | ADR-011 |
| **NFR-S-25** | Read-Only 検証 | Scanner コードの書込 API 使用を import-linter + AST lint で CI 禁止、Windows Security 監査ログで観測 | ADR-011 |
| **NFR-R-09** | Scanner staging コピー | Office 系ファイルは `state/staging/` へコピーしてから変換、Office ロック / AV 競合を回避 | ADR-016 |
| **NFR-O-06** | audit_log 非同期キュー | API は in-process キューに enqueue、専用 writer が 100ms 毎に drain、キューあふれは 503 fail-closed | 性能・スケーラビリティ |
| **NFR-M-12** | Clock / Random / FileSystem Port | テスト決定論性のため 3 ポート化（DI）、本番は実装、テストは Fake / Seeded / InMemory | ADR-017 |

### 13.3 C. 削除・統合・状態更新

| 対象 | 変更 | 備考 |
|---|---|---|
| **Bitmap snapshot 永続化** | 採用しないことを明記（NFR-P-07 注記） | ADR-015 整合、v0.6 までは明示的に否定されていなかった |
| **Q-09 NTFS 健全性スキャン** | **解決 (v0.7)**: ADR-011 Read-Only ポリシーに統合、NFR-O-05 本番昇格チェックリストで NTFS 健全性スキャン + **target_roots Read-Only ACL 検証**を実施 | Q-09 を v0.6 から v0.7 解決状態に更新 |
| **受け入れ条件** | 39〜44 を追加（v0.7 セクション） | NFR-S-24/25, NFR-R-09, NFR-O-06, NFR-M-12, 用語「物理的禁止」排除確認 |
| **目次の章末番号** | NFR-S-01〜25 / NFR-R-01〜09 / NFR-M-01〜12 / NFR-O-01〜06 に更新 | 新規 NFR 反映 |
| **用語集** | Read-Only Source / staging コピー / Clock-Random-FileSystem Port / audit_log 非同期キュー を追加 | v0.7 新規概念 |

### 13.4 整合性チェック結果

- 用語「**物理的禁止**」「**物理的に遮断**」「**物理的に禁止**」の出現箇所: v0.7 全文で **v0.7 改訂履歴・本サマリ § 13 の対比表内のみ**（本文中の規範部からは排除）
- 既存番号 (NFR-S-XX / FR-XX / AC-XX) は **すべて維持**、追加分のみ連番で付加（NFR-S-24/25、NFR-R-09、NFR-M-12、NFR-O-06）
- ADR との対応: ADR-011 (Read-Only) / ADR-014 (Hexagonal 3 ポート縮退) / ADR-015 (Bitmap snapshot 非採用) / ADR-016 (staging コピー) / ADR-017 (Clock-Random-FS Port) は本要件書で **すべて反映済み**
- 次フェーズ機能設計書 (`02_functional_design.md`) はこの v0.7 を基準に作成すること
