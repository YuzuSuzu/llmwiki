# 実装ロードマップ: Feature Locator 次フェーズ作業リスト

| 項目 | 内容 |
|---|---|
| ドキュメント ID | ROAD-001 |
| バージョン | 0.2 (v1.0 連動更新) |
| 作成日 | 2026-05-14 |
| 最終更新 | 2026-05-14 (要件 v1.0 連動: 辞書 AI 自動発見化、FR-33/FR-35/NFR-O-05/Q-16 反映) |
| 現状 | **設計フェーズ完了**、実装フェーズ着手前 |
| 出典 | `01_requirements.md` **v1.0** / `02_functional_design.md` v0.3 / `03_api_design.md` v0.3 / `04_architecture.md` v0.3 / `05_poc_spike_plan.md` v0.3 / `06_jinja2_templatization_plan.md` v0.1 |

---

## 0. 全体像（4 フェーズ）

```mermaid
gantt
    title 実装ロードマップ
    dateFormat YYYY-MM-DD
    axisFormat %m/%d
    section Phase 1 着手前準備
    PoCスパイク8項目         :a1, 2026-05-19, 14d
    辞書・gold-set 整備      :a2, 2026-05-19, 10d
    環境構築                 :a3, 2026-05-19, 7d
    section Phase 2 PoC実装
    Phase 0 初期化           :b0, after a3, 5d
    Phase 1 Scanner/DB       :b1, after b0, 7d
    Phase 2 変換             :b2, after b1, 5d
    Phase 3 FTS+抽出         :b3, after b2, 7d
    Phase 4 類似+影響範囲    :b4, after b3, 7d
    Phase 5 Wiki生成         :b5, after b4, 5d
    Phase 6 Query API        :b6, after b5, 10d
    Phase 7 Web UI           :b7, after b6, 10d
    Phase 8 LLM連携          :b8, after b6, 5d
    Phase 9 認可/Sec         :b9, after b1, 14d
    section Phase 3 検証
    E2Eテスト                :c1, after b7, 7d
    監査レビュー             :c2, after c1, 5d
    section Phase 4 本番昇格
    再校正(NFR-O-05)         :d1, after c2, 10d
    本番デプロイ             :d2, after d1, 5d
```

総期間: 約 **3〜4 ヶ月**（並列実施前提）

---

## Phase 1: PoC 実装前準備（2 週間、複数タスク並列）

### 1.1 PoC スパイク 8 項目実施 🔴 最優先

| # | スパイク | 担当領域 | 期間 |
|:-:|---|---|---:|
| 1 | NTFS `GetEffectiveRightsFromAcl` スループット (1〜100 並列) | Backend / Perf | 2d |
| 2 | FTS5 + Bitmap pre-filter の p95 (可視率別 / コーパス別) | Backend / Perf | 3d |
| 3 | UNC SMB スキャンスループット (Read-Only 強制下) | Backend / Infra | 2d |
| 4 | ネットワーク断シミュレーション (サーキットブレーカ動作) | Backend / Infra | 2d |
| 5 | L1 コールドスタート時の L2 並列再構築 (thundering herd 抑制) | Backend / Perf | 3d |
| 6 | audit_log 非同期キュー + バッチ書込スループット | Backend / Perf | 2d |
| 7 | Wiki Renderer 全件再生成所要時間 | Backend | 2d |
| 8 | L1 Bitmap 容量実測 (100 ユーザ × 10万ファイル × 可視率 50%) | Backend / Perf | 2d |

**入力**: `05_poc_spike_plan.md` v0.3
**出力**: スパイク結果レポート (8 件) + Plan B 適用判定
**完了判定**: 8 項目すべて Pass または Conditional Pass（Fail 1 件で Plan B 検討、2 件以上で緊急レビュー）

### 1.2 分類器辞書整備 (汎用層 + AI 自動発見化, Q-16 解決 / v1.0 反映)

要件 v1.0 で **FR-33 を AI 自動発見化** し、**FR-35** の AI 自動発見ジョブ (Codex CLI / Azure OpenAI、管理者承認、step-up MFA 必須) で業務固有層を構築する方針に変更。**業務担当者ヒアリングは廃止**。PoC では汎用層 + AI 発見ジョブ実装に集中し、業務固有層の本格拡充は NFR-O-05 再校正フェーズで実施。

| 作業 | 担当 | 期間 |
|---|---|---:|
| 辞書初期値の整理（`config/dict/general.yaml`） | 実装チーム | 1d |
| 業務固有層の DPAPI 保管準備（`state/dict/business.dpapi`） | 実装チーム | 1d |
| FR-35 AI 自動発見ジョブのスケルトン（候補抽出 + 管理者承認 UI 雛形） | 実装チーム | 2d |
| 辞書バージョニング戦略の確定 | 実装チーム | 0.5d |

### 1.3 gold-set 作成 (Q-17 解決)

| 作業 | 担当 | 期間 |
|---|---|---:|
| ダミー語彙の架空機能名 20 件設計 | PoC チーム | 2d |
| 各クエリに対する正解集合の手動アノテーション | PoC チーム | 3d |
| `tests/fixtures/classifier_goldset.yaml` への投入 | PoC チーム | 1d |
| train/eval split (80/20) 設定 | PoC チーム | 0.5d |

### 1.4 PoC 環境構築

| 作業 | 担当 | 期間 |
|---|---|---:|
| Windows Server 2022 セットアップ (8 vCPU / 16GB / SSD) | Infra | 1d |
| ドメイン参加 + gMSA `feature-locator-svc` 作成 | Infra | 1d |
| UNC ダミーファイルサーバ準備 (3 ルート、NTFS ACL 設定) | Infra | 1d |
| WFP ルール配備 (Azure OpenAI FQDN allowlist) | Infra | 1d |
| Python 3.11+ 環境構築 + pyproject.toml | 実装 | 0.5d |
| ダミーデータ生成スクリプト (`scripts/generate_dummy_data.py`) | 実装 | 2d |

### 1.5 残オープン論点の確定（設計フェーズ持ち越し分）

| Q-ID | 内容 | 決定が必要なタイミング |
|---|---|---|
| Q-06 | デプロイ環境詳細（バックアップ運用、監視等） | Phase 2 着手前 |
| Q-08 | スケジューラ実装方式（Windows Task Scheduler / cron 風） | Phase 1 (Scanner) 着手前 |
| Q-10 | 一般ユーザ TOTP MFA 拡張要否 | Phase 6 (API) 着手前 |
| Q-11 | Web UI Explorer 起動方式（プロトコルハンドラ等） | Phase 7 (UI) 着手前 |
| Q-14 | ファセット件数の単位 | Phase 6 (API) 着手前 |

---

## Phase 2: PoC 実装（6 週間、Phase 0〜9）

### Phase 0: プロジェクト初期化 (5 日)

| 作業 | 設計参照 |
|---|---|
| `pyproject.toml` 作成 (依存: fastapi / uvicorn / sqlalchemy / pydantic / argon2-cffi / pywin32 / markitdown / typer / jinja2 / pytest-benchmark) | `02_functional_design.md` §2 |
| パッケージ構造作成 (`src/feature_locator/` 配下、Hexagonal 3 ポート) | `04_architecture.md` §7 |
| `import-linter` 設定 (`.importlinter`) | `01_requirements.md` NFR-M-10 |
| `pytest` 設定 (`pytest.ini`, `conftest.py`) | `02_functional_design.md` §11 |
| GitHub Actions CI 構築 (Windows runner) | `01_requirements.md` NFR-M-05/06/07 |
| `.env.example` + DPAPI シークレット管理スケルトン | `04_architecture.md` §15 |

**完了判定**: `pytest` が空テストで通過、`lint-imports` が空契約で通過

### Phase 1: Scanner と DB 初期化 (7 日)

| 作業 | 設計参照 |
|---|---|
| SQLite スキーマ実装 (16 テーブル、Alembic migration) | `02_functional_design.md` §3 |
| FTS5 同期トリガ実装 | 同 §3.3 |
| マルチルート Scanner (ローカル + UNC、Read-Only) | 同 §4.1 |
| 差分検知 (mtime + size + sha256) | `01_requirements.md` FR-01 |
| Office 系の staging コピー (`state/staging/`) | ADR-016 |
| `acl_invalidation_queue` 実装 | `02_functional_design.md` §4.1 |
| `change_log` 記録 | 同 §3.2 |

**完了判定**: ダミー UNC 3 ルートのスキャンが完走、`state/index.db` 生成、変更検知が動く

### Phase 2: Markdown 変換 (5 日)

| 作業 | 設計参照 |
|---|---|
| `markitdown` 統合 (.xlsx/.docx/.pptx/.pdf) | `02_functional_design.md` §4.7 |
| `.md / .txt / .csv` の直接コピー処理 | 同 |
| `conversion_error` 記録 (失敗時のフォールバック) | `01_requirements.md` NFR-R-01 |
| `manifest.jsonl` 出力 | 同 FR-02 |
| パスサニタイズ規則 (UNC `\\10.x.x.x\` → 安全な MD ファイル名) | `01_requirements.md` R-20 |

**完了判定**: ダミーデータの全形式が `raw/converted/*.md` に出力、サービスアカウント排他 NTFS ACL 確認

### Phase 3: FTS と機能抽出 (7 日)

| 作業 | 設計参照 |
|---|---|
| FTS5 への登録 (raw_fts via トリガ) | `02_functional_design.md` §3.3 |
| 機能名抽出 (ルールベース、接尾辞辞書) | `01_requirements.md` FR-04 |
| `feature_aliases` 自動登録 (表記揺れ) | NFR-Q-07 |
| `feature_mentions` 記録 (snippet 300 字以内) | AC-01.4 |
| ファイル分類器 (5 カテゴリ + 辞書バージョニング) | FR-32 / FR-33 |
| 業務固有辞書の DPAPI 復号 + ロード | NFR-S-23 |

**完了判定**: ダミー A機能 が 7 ファイル全部から検出、5 カテゴリに正しく分類

### Phase 4: 類似機能と影響範囲調査 (7 日)

| 作業 | 設計参照 |
|---|---|
| 編集距離計算 (bk-tree、Unicode コードポイント) | `02_functional_design.md` §4.2 |
| `file_groups` 事前計算 (代表ファイル選定) | FR-27 / AC-10.2 |
| `feature_cooccurrence` 事前計算 | AC-07.3 |
| 類似スコア計算 (`feature_similarity`) | FR-06 |
| 影響範囲調査ロジック (カテゴリ別分類) | FR-29 |

**完了判定**: A機能 の代表ファイル選定が正しく動作、共起ペアが生成、影響範囲調査がカテゴリ別に返る

### Phase 5: Wiki 生成 (5 日)

| 作業 | 設計参照 |
|---|---|
| `wiki/features/<feature_id>.md` 生成 | FR-07 |
| `wiki/folders/<safe_path>.md` 生成 | 同 |
| `wiki/indexes/` 生成 (feature_to_folder 等) | 同 |
| **Atomic swap** (tmp → rename) | `02_functional_design.md` §4.6 / ADR |
| `wiki/log.md` 追記 | FR-07 |

**完了判定**: 全機能・全フォルダの Wiki ページが生成、Renderer 中の半生成ファイル参照が発生しない

### Phase 6: Query API (10 日)

| 作業 | 設計参照 |
|---|---|
| FastAPI セットアップ (HTTPS:8443、Cookie 設定) | `03_api_design.md` §1 |
| AuthN ミドルウェア (Argon2id + Session + CSRF) | FR-14 / NFR-S-05 |
| AuthZ ミドルウェア (OBO トークン解決) | FR-18 |
| Audit ミドルウェア (hash chain 非同期キュー) | NFR-O-06 / FR-19 |
| 23 エンドポイント実装 (search/similar/impact/projects/folder/evidence/ask/copy-event/admin/wiki) | `03_api_design.md` §3 |
| step-up MFA 実装 (FR-34 / NFR-S-26 / AC-45/46) | `02_functional_design.md` §4.10 |
| cursor pagination (AES-GCM 暗号化) | `03_api_design.md` §7 |
| レート制限 (3 軸 AND: user/IP/session) | 同 §2.6 |
| サイドチャネル対策 (dummy delay 50ms) | NFR-S-17 / `02_functional_design.md` §10.3 |
| LLM Adapter (external 既定 / embedded option) | FR-11 / FR-22 |

**完了判定**: OpenAPI 仕様で curl/Postman から全エンドポイント疎通、認可マトリクス E2E 50 ケース通過

### Phase 7: Web UI (10 日)

| 作業 | 設計参照 |
|---|---|
| Jinja2 テンプレート化 (27 部分テンプレ + 17 マクロ) | `06_jinja2_templatization_plan.md` |
| Stitch HTML を base.html.j2 + layouts → pages へ変換 | 同 §3-§5 |
| HTMX 統合 (ファセット切替 / variants 展開 / モーダル開閉) | 同 §7 |
| step-up MFA モーダル実装 (focus trap + 監査ログ表示) | Stitch 出力ベース |
| EvidenceModal 実装 | 同 |
| パスコピー 3 形式モーダル (生 / Markdown / チケット引用) | FR-28 |
| Tailwind ビルド (PoC では CDN、本番で PostCSS 化) | NFR-O-04 |
| a11y 修正 6 件適用 (`07_a11y_verification_report.md` Critical) | 同 |

**完了判定**: 5 画面遷移が動作、Stitch デザインと視覚的に一致、WCAG AA 達成

### Phase 8: LLM 連携 (5 日、Phase 6 と並走可)

| 作業 | 設計参照 |
|---|---|
| Azure OpenAI クライアント実装 (embedded モード時のみ) | FR-22 |
| Pre/Post-condition 検証 (可視リスト適合) | AC-05b.2/3 |
| 違反時の全体破棄 + 汎用エラー + リトライ禁止 | 同 |
| WFP allowlist 検証 (起動時プリフライト) | NFR-S-02 |
| egress 監視 (実 traffic 計測) | 同 |

**完了判定**: external モードで egress ゼロ、embedded モードで Azure OpenAI 専用 egress のみ

### Phase 9: 認可とセキュリティ (14 日、Phase 1 から並走)

| 作業 | 設計参照 |
|---|---|
| `NtfsAclProvider` (具象) 実装 | `02_functional_design.md` §2 |
| ACL 3 層キャッシュ (L1 Bitmap / L2 SQLite / L3 イベント駆動) | `04_architecture.md` §11 |
| Hybrid 同期 (push on scan + pull verify TTL 5min) | FR-15 |
| `acl_invalidation_queue` 5 秒ポーリング | `02_functional_design.md` §4.1 |
| ACL drift 検知ジョブ (日次) | FR-20 |
| SID マッピング管理 (CLI: user-add 等) | FR-16 / FR-23 |
| SID 再利用検知 (NFR-S-22) | `02_functional_design.md` §9.3 |
| DPAPI マシンスコープ統合 | NFR-S-23 |
| audit_log hash chain + 外部 anchor sync | ADR-013 |
| バックアップ AES-256 + 鍵管理 (DPAPI) | FR-21 |
| WFP プリフライト | `04_architecture.md` §2.3 |
| `AccessControlledRepository` の境界強制 (import-linter) | NFR-M-10 |

**完了判定**: 認可バイパス試行 50 ケースで全部 403、ACL drift 検知ジョブが動作、anchor sync が 1 時間ごと

---

## Phase 3: PoC 検証（2 週間）

### 3.1 E2E テスト

| 作業 | 設計参照 |
|---|---|
| 受入条件 1〜38 のテスト実装 | `01_requirements.md` §10 |
| 認可マトリクス E2E (pairwise + 夜間全網羅) | NFR-M-07 |
| サイドチャネル統計テスト (応答時間 / サイズ / facet 件数 / cursor) | NFR-S-17 / `12.2` |
| Wiki 漏洩スキャン (不可視ユーザ視点 grep) | NFR-M-08 |
| 障害注入 8 シナリオ (CI 月次) | NFR-M-09 |
| nDCG@20 ≥ 0.75 / MRR ≥ 0.6 (gold-set) | NFR-Q-08 |
| マクロ F1 ≥ 0.7 (分類器、eval split) | NFR-Q-09 |
| パフォーマンス検証 (温時 ≤ 600ms、冷時 ≤ 2000ms) | NFR-P-01 |

### 3.2 アクセシビリティ最終検証

| 作業 | 設計参照 |
|---|---|
| `axe-core` 自動検証 (CI 統合) | `07_a11y_verification_report.md` |
| キーボード操作完全検証 | WCAG 2.1.1 |
| スクリーンリーダー読み上げ確認 (NVDA + macOS VoiceOver) | WCAG 4.1.2 |
| Critical 6 件の修正検証 | `07_a11y_verification_report.md` §6 |

### 3.3 監査担当レビュー

| 作業 | 担当 |
|---|---|
| 監査担当への設計説明会 | 実装チーム |
| 監査ログサンプルの確認 | 監査担当 |
| 外部 anchor sync 設計の承認 | 監査担当 |
| Insider Threat 対策レビュー | セキュリティ + 監査 |
| 監査担当の承認取得 | 監査担当 |

**完了判定**: 受入条件 1〜38 全パス + 監査担当の承認

---

## Phase 4: 本番昇格準備（2〜3 週間）

### 4.1 本番昇格再校正フェーズ (NFR-O-05)

| 作業 | 設計参照 |
|---|---|
| **FR-35 AI 自動発見ジョブ**を本番データで実行、管理者が候補語を step-up MFA 経由でまとめて承認/拒否（v1.0 で業務担当者ヒアリングから置換） | NFR-O-05 (1) / FR-33 / FR-35 |
| ランキング重みの本番データ再調整 | 同 (2) |
| gold-set をダミー 20 → 本番架空 50 件に拡充 | 同 (3) |
| nDCG / F1 を本番 gold-set で再計測 | 同 (4) |
| NTFS 健全性スキャン (孤児 SID / Everyone:Full / Read-Only ACL 検証) | 同 (5) |

### 4.2 本番デプロイ

| 作業 | 担当 |
|---|---|
| 本番 Windows Server 設定 | Infra |
| gMSA 作成・配布 | Infra |
| UNC ファイルサーバへの読取権限付与 | Infra |
| WFP ルール配備 | Infra |
| バックアップジョブ設定 (日次 + AES-256) | Infra |
| 外部 anchor sync 設定 (内部 LAN 別マシン) | Infra |
| 監視・アラート設定 | Infra |
| 初回 `daily` バッチ実行 (大規模スキャン) | 運用 |

### 4.3 ユーザ向けドキュメント

| 作業 | 担当 |
|---|---|
| ユーザマニュアル (検索方法・5 画面ガイド) | テクニカルライター |
| 管理者ガイド (ユーザ管理・辞書編集・監査ログ閲覧) | 同 |
| トラブルシューティング | 同 |

---

## マイルストーンとリスク

### マイルストーン

| MS | 名称 | 完了判定 |
|:-:|---|---|
| **M1** | スパイク全完了 | 8 項目 Pass + 設計判定 |
| **M2** | PoC 機能実装完了 | Phase 0〜5 完了、CLI で daily 完走 |
| **M3** | PoC API + UI 完了 | Phase 6/7/8 完了、Web UI で検索可 |
| **M4** | PoC 認可セキュリティ完了 | Phase 9 完了、認可 50 ケース全パス |
| **M5** | PoC 受入完了 | 受入条件 1〜38 全パス + 監査承認 |
| **M6** | 本番昇格完了 | 再校正フェーズ + 本番デプロイ完了 |

### 主要リスク

| リスク | 影響 | 緩和策 |
|---|---|---|
| スパイク 02 (FTS5 性能) が Fail | NFR-P-01 達成不可、PoC 着手 1 週遅延 | Plan B: pre-filter サイズ調整、worker 数増、PostgreSQL 前倒し |
| Windows runner の CI コスト | CI 時間爆発、月次予算オーバ | self-hosted runner 検討 |
| 業務固有辞書の整備遅延 (~~Q-16~~ 解決済 / v1.0 で AI 自動発見化) | 分類器 F1 ≥ 0.7 未達 | PoC は汎用辞書のみで開始、FR-35 AI 自動発見ジョブと再校正フェーズで拡充 |
| gold-set 作成の質 (Q-17) | nDCG ベンチ無効化 | クラウドソーシング前に PoC チームで 20 件を inspect |
| AD 障害シナリオの再現困難 | NFR-M-09 障害注入未完 | Samba AD DC コンテナで近似、本番前に実機検証 |
| Stitch UI と実装の乖離 | Jinja2 化で UI が変わる | デザイントークン CI diff 検証で予防 |
| 監査担当のレビュー遅延 | M5 が伸びる | 早期に監査担当を巻き込み、設計段階から月次レビュー |

---

## リソース見積

### 想定体制

| ロール | 人数 | 工数 |
|---|:-:|---:|
| 実装エンジニア (バックエンド) | 2 | 60 人日 |
| 実装エンジニア (フロントエンド) | 1 | 20 人日 |
| インフラエンジニア | 1 | 15 人日 |
| セキュリティ / 監査連携 | 1 | 10 人日 |
| QA / テスター | 1 | 15 人日 |
| プロジェクトマネージャ | 1 | 20 人日 |
| 業務担当者 (※v1.0 でヒアリング廃止、本番昇格時の承認操作のみ) | - | 1 人日 |
| **合計** | **6 人** | **141 人日** |

3〜4 ヶ月で完了可能（並列実施）。

---

## 直近 1 週間で着手すべきこと（推奨）

| # | アクション | 担当 |
|---|---|---|
| 1 | 本ロードマップの社内レビュー + 体制確定 | PM |
| 2 | Windows Server 環境の発注・配備 | Infra |
| 3 | PoC スパイク 8 項目のスケジュール確定 | PM + 実装 |
| 4 | ~~業務担当者へのヒアリング日程調整~~ → **FR-35 AI 自動発見ジョブの設計タスク化** (v1.0 反映) | PM + 実装 |
| 5 | 監査担当への事前説明会開催 | PM + セキュリティ |
| 6 | gMSA `feature-locator-svc` の AD 申請 | Infra |
| 7 | git リポジトリ整備 (現在の設計ドキュメント commit、ブランチ戦略確定) | 実装 |
| 8 | GitHub Actions windows runner 設定 (self-hosted 検討含む) | 実装 |

---

## 関連ドキュメント

| ID | パス | 役割 |
|---|---|---|
| REQ-001 | `01_requirements.md` **v1.0** | 要件定義 (v1.0 で FR-33/FR-35 改訂 + Q-16 AI 解決) |
| FD-001 | `02_functional_design.md` v0.3 | 機能設計 |
| API-001 | `03_api_design.md` v0.3 | API 設計 |
| ARCH-001 | `04_architecture.md` v0.3 | アーキテクチャ |
| SPIKE-001 | `05_poc_spike_plan.md` v0.3 | スパイク計画 |
| TPL-001 | `06_jinja2_templatization_plan.md` v0.1 | Jinja2 計画 |
| A11Y-001 | `07_a11y_verification_report.md` v0.1 | a11y 検証 |
| EX-001 | `08_feature_extraction_example.md` v0.1 | 抽出例 |
| **ROAD-001** | **`09_implementation_roadmap.md`** v0.1 | **本書** |
| UI | `stitch_ui_prompt.md` v0.3 + `desgin/` 配下 | UI 設計 |
| - | `FINAL_REPORT.md` | 全体統合レポート |
