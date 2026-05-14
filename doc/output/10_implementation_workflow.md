# 実装ワークフロー: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント ID | WF-001 |
| バージョン | 0.2 (v1.0 連動更新 / `09_implementation_roadmap.md` v0.2 を反映) |
| 作成日 | 2026-05-14 |
| 最終更新 | 2026-05-14 (要件 v1.0 連動: 辞書 AI 自動発見化、T02 内容更新、Q-16 解決) |
| 区分 | 実装計画書（コード生成・実装はまだ行わない） |
| 出典 | 全設計ドキュメント (01〜09、`01_requirements.md` は **v1.0**)、Stitch UI 出力 |

---

## 0. 目次

1. [改訂のポイント (v0.1 ロードマップからの変更)](#1-改訂のポイント)
2. [ワークフロー全体像と依存関係](#2-ワークフロー全体像と依存関係)
3. [クロスカッティングコンサーン (継続的活動)](#3-クロスカッティングコンサーン-継続的活動)
4. [Phase 1: PoC 実装前準備](#4-phase-1-poc-実装前準備)
5. [Phase 2A: 基盤実装 (P0 / P1 / P9a)](#5-phase-2a-基盤実装-p0--p1--p9a)
6. [Phase 2B: コア機能実装 (P2 / P3 / P4 / P5)](#6-phase-2b-コア機能実装-p2--p3--p4--p5)
7. [Phase 2C: アプリ層実装 (P6 / P7 / P8)](#7-phase-2c-アプリ層実装-p6--p7--p8)
8. [Phase 2D: セキュリティ仕上げ (P9b / P9c)](#8-phase-2d-セキュリティ仕上げ-p9b--p9c)
9. [Phase 3: PoC 検証](#9-phase-3-poc-検証)
10. [Phase 4: 本番昇格準備](#10-phase-4-本番昇格準備)
11. [品質ゲート (Go/No-Go 決定点)](#11-品質ゲート-gono-go-決定点)
12. [クリティカルパス分析](#12-クリティカルパス分析)
13. [リソース見積 (バッファ込み)](#13-リソース見積-バッファ込み)
14. [リスクとミティゲーション](#14-リスクとミティゲーション)
15. [タスクリスト](#15-タスクリスト)
16. [推奨実施パターン (PR サイクル)](#16-推奨実施パターン-pr-サイクル)

---

## 1. 改訂のポイント

`09_implementation_roadmap.md` v0.1 から以下を改訂:

| # | 改訂内容 | 理由 |
|:-:|---|---|
| 1 | **認証基盤を Phase 6 → Phase 1 に前倒し** | users/sessions/Argon2id テーブルは Phase 3 以降のテストで必要、AuthN 単体を後発にする合理性なし |
| 2 | **Phase 9 を 9a / 9b / 9c に分割** | 14 日の単一フェーズだったが、認証基盤(9a)・ACL キャッシュ(9b)・ハードニング(9c) は独立した工程 |
| 3 | **5 つの品質ゲート (G1〜G5) を明示** | Phase 間の Go/No-Go 判定を可視化 |
| 4 | **クリティカルパスを明示** | Phase 0 → P1 → P9a → P2 → P3 → P4 → P5 → P6 → P7 が長軸、並列可能枝を可視化 |
| 5 | **見積に 20% バッファを計上** | 145 → 174 人日 |
| 6 | **クロスカッティング (DevOps/Docs/Sec) を §3 に分離** | 各 Phase に埋没していたものを継続的活動として明示 |
| 7 | **タスク管理 (TaskCreate 23 件) を併設** | 進捗追跡 |

---

## 2. ワークフロー全体像と依存関係

```mermaid
graph TB
  subgraph P1["Phase 1: 着手前準備 (2 週)"]
    T01[T01 Spike 8項目]
    T02[T02 辞書整備]
    T03[T03 gold-set 20件]
    T04[T04 環境構築]
  end

  subgraph G1["🚦 G1: スパイク承認"]
    direction LR
    G1note[Spike 8/8 Pass<br/>Plan B 不要]
  end

  subgraph P2A["Phase 2A: 基盤 (1.5 週)"]
    T05[T05 P0 初期化]
    T06[T06 P1 Scanner+DB]
    T07[T07 P9a 認証基盤]
  end

  subgraph G2["🚦 G2: 基盤承認"]
    G2note[DB スキーマ確定<br/>認証動作確認]
  end

  subgraph P2B["Phase 2B: コア (3 週)"]
    T08[T08 P2 変換]
    T09[T09 P3 FTS+抽出]
    T10[T10 P4 類似+影響]
    T11[T11 P5 Wiki]
  end

  subgraph G3["🚦 G3: 機能完成"]
    G3note[CLI で daily 完走<br/>検索結果が返る]
  end

  subgraph P2C["Phase 2C: アプリ層 (3 週)"]
    T12[T12 P6 API]
    T13[T13 P7 UI]
    T14[T14 P8 LLM]
  end

  subgraph P2D["Phase 2D: Sec 仕上げ (並走 2.5 週)"]
    T15[T15 P9b ACL 3層]
    T16[T16 P9c ハードニング]
  end

  subgraph G4["🚦 G4: 機能完成 + 認可完成"]
    G4note[全 API 疎通<br/>認可 50 ケース Pass]
  end

  subgraph P3["Phase 3: 検証 (2 週)"]
    T18[T18 E2E 1〜38]
    T19[T19 a11y 最終]
    T20[T20 監査レビュー]
  end

  subgraph G5["🚦 G5: PoC 受入"]
    G5note[受入条件全 Pass<br/>監査承認]
  end

  subgraph P4["Phase 4: 本番昇格 (3 週)"]
    T21[T21 再校正]
    T22[T22 本番デプロイ]
    T23[T23 ドキュメント]
  end

  P1 --> G1 --> P2A --> G2
  G2 --> P2B --> G3
  G2 --> P2D
  G3 --> P2C
  P2D --> G4
  P2C --> G4
  G4 --> P3 --> G5 --> P4
```

凡例:
- 🚦 **品質ゲート**: 通過しないと次フェーズに進めない
- 矢印: 主要な依存関係
- フェーズ内の T01〜T23 は[§15 タスクリスト](#15-タスクリスト)を参照

---

## 3. クロスカッティングコンサーン (継続的活動)

各 Phase に埋没させず、**全期間継続** で実施:

| CC | 名称 | 内容 | 担当 |
|---|---|---|---|
| **CC-1** | DevOps | CI/CD パイプライン整備、Windows runner 維持、import-linter / pytest / coverage / mutation testing の継続的拡充 | DevOps |
| **CC-2** | Documentation | コード変更に追随して設計ドキュメント (01〜09) を更新、README / CHANGELOG / ADR 追加 | 各実装担当 |
| **CC-3** | Security Review | 全 PR にセキュリティ観点レビュー（OWASP / インジェクション / 認可漏れ）。週次 threat model 更新 | セキュリティ |
| **CC-4** | Audit Trail | 設計判断ごとに ADR を追加 (ADR-018〜)、Q-XX 解決時に履歴記録 | 実装リード |
| **CC-5** | Metrics & Telemetry | 各 Phase 完了時のメトリクス計測 (LOC / カバレッジ / ベンチ結果) を `metrics/` に保存 | DevOps |
| **CC-6** | Stakeholder Sync | 週次デモ、隔週マイルストーンレビュー、月次経営報告 | PM |

---

## 4. Phase 1: PoC 実装前準備

期間: **2 週間** (3 タスク並列 + 1 タスク順次)

| タスク ID | 内容 | 期間 | 並列可 | 出力 |
|---|---|---:|:-:|---|
| **T01** | PoC スパイク 8 項目実施 | 14 d | △ | 8 スパイク結果レポート、Plan B 判定 |
| **T02** | 分類器辞書整備 (汎用層整理 + 業務固有層 AI 自動発見スケルトン、~~業務担当者ヒアリングは v1.0 で廃止~~、Q-16 解決済) | 5 d | ✅ | `config/dict/general.yaml`、`state/dict/business.dpapi` スケルトン、FR-35 AI 発見ジョブ雛形 |
| **T03** | gold-set 20 件作成 + train/eval split (Q-17 解決) | 5 d | ✅ | `tests/fixtures/classifier_goldset.yaml` |
| **T04** | PoC 環境構築 (Windows Server / gMSA / UNC / WFP) | 7 d | ✅ | 稼働可能な PoC 環境 |

**完了判定 (G1)**: スパイク 8/8 Pass または Conditional Pass。辞書・gold-set・環境が揃う。

---

## 5. Phase 2A: 基盤実装 (P0 / P1 / P9a)

期間: **1.5 週間** (順次実施、並列度低)

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T05** | **Phase 0**: プロジェクト初期化 (pyproject / import-linter / CI / Hexagonal パッケージ構造) | 5 d | T01 |
| **T06** | **Phase 1**: Scanner + DB 初期化 (SQLite 16 テーブル、マルチルート Read-Only、staging、差分検知) | 9 d | T05 |
| **T07** | **Phase 9a**: 認証基盤 (Argon2id + sessions + DPAPI 統合 + SID マッピング CLI `user-add` / `user-list`) | 7 d | T05 |

**G2 (基盤承認) 完了判定:**
- DB スキーマが Alembic で作成可
- `cli scan` が UNC + ローカルでダミー 1 万ファイルを巡回完了
- `cli user-add alice S-1-5-21-...-1104` でユーザ追加可、ログインテスト可
- import-linter 違反 0
- pytest 緑

---

## 6. Phase 2B: コア機能実装 (P2 / P3 / P4 / P5)

期間: **3 週間** (P2→P3→P4→P5 は順次)

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T08** | **Phase 2**: Markdown 変換 (markitdown / Office staging / 失敗ハンドリング) | 6 d | T06 |
| **T09** | **Phase 3**: FTS と機能抽出 (FTS5 トリガ / ルール抽出 / 5 カテゴリ分類 / 辞書バージョニング) | 9 d | T08, T02 |
| **T10** | **Phase 4**: 類似機能 + 影響範囲 (bk-tree / 共起事前計算 / 代表ファイル選定) | 9 d | T09 |
| **T11** | **Phase 5**: Wiki 生成 (atomic swap / features / folders / indexes) | 6 d | T10 |

**G3 (機能完成) 完了判定:**
- `cli daily` が完走 (scan → convert → index → extract → similarity → wiki)
- `cli search-feature "A機能"` が正しい結果を返す
- 分類器 F1 ≥ 0.7 (eval split)
- `wiki/features/` `wiki/folders/` `wiki/indexes/` が生成される

---

## 7. Phase 2C: アプリ層実装 (P6 / P7 / P8)

期間: **3 週間** (T13/T14 は T12 完了後に並走可)

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T12** | **Phase 6**: Query API (FastAPI、23 エンドポイント、step-up MFA、cursor 暗号化、レート制限) | 12 d | T11, T07, T15 |
| **T13** | **Phase 7**: Web UI (Jinja2 テンプレ化 27+17、HTMX、a11y Critical 6 件適用) | 12 d | T12 |
| **T14** | **Phase 8**: LLM 連携 (external 既定 / embedded Azure OpenAI、Pre/Post-condition) | 6 d | T12 |

---

## 8. Phase 2D: セキュリティ仕上げ (P9b / P9c)

期間: **2.5 週間** (Phase 2B と一部並走可)

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T15** | **Phase 9b**: ACL 3 層キャッシュ + `NtfsAclProvider` + Hybrid 同期 + `acl_invalidation_queue` | 10 d | T07, T06 |
| **T16** | **Phase 9c**: ハードニング (audit_log 外部 anchor sync / WFP プリフライト / ACL drift 検知 / DPAPI バックアップ AES-256) | 7 d | T15 |

**G4 (認可完成) 完了判定:**
- 認可バイパス 50 ケースが全部 403
- ACL 反映 SLA ≤ 5 分 (権限剥奪から検索結果除外)
- audit_log hash chain が anchor sync 1 時間ごと動作
- WFP プリフライトで起動拒否動作確認

---

## 9. Phase 3: PoC 検証

期間: **2 週間**

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T18** | 受入条件 1〜38 の E2E テスト実装と通過 (認可マトリクス pairwise + 夜間全網羅 / サイドチャネル統計 / Wiki 漏洩 / 障害注入 8 種) | 8 d | T13, T14, T16 |
| **T19** | アクセシビリティ最終検証 (axe-core CI、キーボード操作、NVDA / VoiceOver) | 5 d | T13 |
| **T20** | 監査担当レビュー + 承認取得 | 5 d | T16, T18 |

**G5 (PoC 受入) 完了判定:**
- 受入条件 1〜38 全パス
- nDCG@20 ≥ 0.75 / MRR ≥ 0.6 (gold-set)
- パフォーマンス: 温時 p95 ≤ 600ms / 冷時 ≤ 2,000ms
- WCAG 2.1 AA 達成
- 監査担当の正式承認

---

## 10. Phase 4: 本番昇格準備

期間: **3 週間**

| タスク | 内容 | 期間 | 依存 |
|---|---|---:|---|
| **T21** | 本番昇格再校正 (NFR-O-05): **FR-35 AI 自動発見ジョブの本番実行 + 管理者承認** (v1.0 で業務担当者ヒアリングから置換) / gold-set 50 件 / ランキング重み再調整 / NTFS 健全性スキャン | 10 d | T20 |
| **T22** | 本番デプロイ (環境構築 / バックアップジョブ / 監視・アラート / 初回大規模スキャン) | 7 d | T21 |
| **T23** | ユーザ向けドキュメント (ユーザマニュアル / 管理者ガイド / トラブルシューティング) | 7 d | T13 |

**完了**: M6 本番リリース

---

## 11. 品質ゲート (Go/No-Go 決定点)

各ゲートで以下を判定。Fail なら遡行修正:

| ゲート | 名称 | 通過条件 | 担当 |
|---|---|---|---|
| **G1** | スパイク承認 | 8 項目すべて Pass または Conditional Pass、Plan B 適用が必要なら設計修正 | 実装リード + アーキ |
| **G2** | 基盤承認 | DB スキーマ確定 / 認証動作 / Scanner 完走 / import-linter 緑 | 実装リード |
| **G3** | 機能完成 | `cli daily` 完走 / 検索結果返却 / F1 ≥ 0.7 | 実装リード + QA |
| **G4** | 認可完成 | 認可 50 ケース全パス / ACL SLA / WFP 動作 | セキュリティ + QA |
| **G5** | PoC 受入 | 受入条件 38 全パス / WCAG AA / 監査承認 | 監査 + PM |

各ゲートで **チェックリスト + 議事録** を残す。Fail 時は **エスカレーション**。

---

## 12. クリティカルパス分析

最長経路 (バッファ込み):

```
T01(14d) → G1 → T05(5d) → T06(9d) → T08(6d) → T09(9d) → T10(9d) → T11(6d) → G3
        → T12(12d) → T13(12d) → G4 → T18(8d) → T20(5d) → G5 → T21(10d) → T22(7d)

合計: 14 + 5 + 9 + 6 + 9 + 9 + 6 + 12 + 12 + 8 + 5 + 10 + 7 = 112 日 (約 16 週)
```

並列実施可能なタスク (短縮余地):

| タスク | 並列対象 | 短縮幅 |
|---|---|---:|
| T02 (辞書) / T03 (gold-set) / T04 (環境) | T01 と並走 | -14d (Phase 1 内) |
| T07 (認証) | T06 (Scanner) と並走 | -7d |
| T15 (ACL 3 層) | T08〜T11 と並走 | -10d |
| T14 (LLM) | T13 (UI) と並走 | -6d |
| T19 (a11y) | T18 (E2E) と並走 | -5d |
| T23 (Docs) | T22 (Deploy) と並走 | -7d |

**最適化後の最短期間**: 約 13 週 (3.25 ヶ月)
**バッファ込み推奨期間**: 16 週 (4 ヶ月)

---

## 13. リソース見積 (バッファ込み)

| ロール | 人数 | 工数 (人日) | 主担当 Phase |
|---|:-:|---:|---|
| 実装エンジニア (バックエンド) | 2 | **72** | P0/P1/P2/P3/P4/P5/P6/P8/P9a/9b/9c |
| 実装エンジニア (フロントエンド) | 1 | **24** | P7 + a11y |
| インフラエンジニア | 1 | **18** | T04 / T22 + WFP / NTFS |
| セキュリティ / 監査連携 | 1 | **12** | T16 / T20 + CC-3 |
| QA / テスター | 1 | **18** | T18 / T19 + 各 Phase の単体テスト支援 |
| プロジェクトマネージャ | 1 | **24** | 全 Phase + ゲート運営 + CC-6 |
| 業務担当者 (※v1.0 でヒアリング廃止、T21 で承認操作のみ) | - | **1** | T21 |
| **合計** | **6 人 + α** | **174 人日** | — |

各見積に **20% バッファ込み**（前ロードマップ 145 → 174）。

---

## 14. リスクとミティゲーション

| ID | リスク | Phase | 影響度 | 緩和策 |
|---|---|---|:-:|---|
| R-1 | スパイク 02 (FTS5 性能) Fail | P1 | 高 | Plan B: pre-filter 調整・worker 増・PostgreSQL 前倒し検討 |
| R-2 | スパイク 06 (audit hash chain 直列スループット) Fail | P1 | 高 | Plan B: バッチ window 拡大・writer ロック緩和 |
| R-3 | Windows runner の CI コスト | CC-1 | 中 | self-hosted runner を Phase 0 で検討、月次予算上限を Phase 0 で確定 |
| R-4 | 業務固有辞書の整備遅延 (T02、v1.0 で AI 自動発見化) | P1 | 中 | PoC は汎用辞書のみで開始、FR-35 AI 自動発見ジョブと再校正フェーズ (T21) で拡充 |
| R-5 | gold-set 作成の質 (T03) | P1 | 中 | クラウドソーシング前に PoC チームで 20 件を inspect |
| R-6 | AD 障害シナリオの再現困難 | P9c | 中 | Samba AD DC コンテナで近似、本番前に実機検証 |
| R-7 | Stitch UI と実装の乖離 (T13) | P7 | 中 | デザイントークン CI diff 検証で予防 |
| R-8 | 監査担当のレビュー遅延 (T20) | P3 | 中 | T01 開始時に監査担当を巻き込み、月次レビュー実施 |
| R-9 | DPAPI マシン故障時の鍵失効 | CC-3 | 低 | ADR-012 でリスク許容、target_roots 無傷で再構築 8h RTO |
| R-10 | サイドチャネル統計検出 (Welch t-test) の判定揺らぎ | P3 | 低 | サンプル数 N ≥ 200 を NFR-S-17 で確定 |

---

## 15. タスクリスト

タスクは TaskCreate で登録（次節）。

| ID | 名称 | Phase | 期間 (d) | 主担当 | 依存 |
|:-:|---|---|---:|---|---|
| T01 | PoC スパイク 8 項目実施 | P1 | 14 | BE+Perf | - |
| T02 | 分類器辞書整備 (汎用層 + AI 自動発見化, ~~Q-16~~ 解決済) | P1 | 5 | BE | - |
| T03 | gold-set 20 件作成 (Q-17) | P1 | 5 | QA | - |
| T04 | PoC 環境構築 | P1 | 7 | Infra | - |
| T05 | Phase 0 プロジェクト初期化 | P2A | 5 | BE | T01 |
| T06 | Phase 1 Scanner + DB | P2A | 9 | BE | T05 |
| T07 | Phase 9a 認証基盤 | P2A | 7 | BE+Sec | T05 |
| T08 | Phase 2 Markdown 変換 | P2B | 6 | BE | T06 |
| T09 | Phase 3 FTS + 機能抽出 | P2B | 9 | BE | T08, T02 |
| T10 | Phase 4 類似 + 影響範囲 | P2B | 9 | BE | T09 |
| T11 | Phase 5 Wiki 生成 | P2B | 6 | BE | T10 |
| T12 | Phase 6 Query API | P2C | 12 | BE | T11, T07, T15 |
| T13 | Phase 7 Web UI | P2C | 12 | FE | T12 |
| T14 | Phase 8 LLM 連携 | P2C | 6 | BE | T12 |
| T15 | Phase 9b ACL 3 層キャッシュ | P2D | 10 | BE+Sec | T07, T06 |
| T16 | Phase 9c ハードニング | P2D | 7 | BE+Sec | T15 |
| T17 | CC-1 DevOps 拡充 (CI/Mutation/Coverage) | 継続 | (継続) | DevOps | T05 |
| T18 | 受入条件 1〜38 E2E テスト | P3 | 8 | QA | T13, T14, T16 |
| T19 | axe-core CI 統合 + a11y 最終 | P3 | 5 | QA+FE | T13 |
| T20 | 監査担当レビュー + 承認 | P3 | 5 | Sec+監査 | T16, T18 |
| T21 | NFR-O-05 再校正 (本番昇格) | P4 | 10 | BE+業務 | T20 |
| T22 | 本番デプロイ + 監視 | P4 | 7 | Infra | T21 |
| T23 | ユーザ向けドキュメント | P4 | 7 | TechWriter | T13 |

---

## 16. 推奨実施パターン (PR サイクル)

各タスクは **1〜2 日単位の小さな PR** に分割して進めることを推奨:

```
タスク T06 (Phase 1 Scanner + DB, 9 日) の PR 分解例:
  PR-1 (Day 1-2): SQLite スキーマ + Alembic マイグレーション (folders/files/features)
  PR-2 (Day 3):   FTS5 トリガ
  PR-3 (Day 4-5): Scanner マルチルート対応 + 差分検知
  PR-4 (Day 6):   Read-Only 検証 (import-linter + テスト)
  PR-5 (Day 7-8): Office staging コピー (ADR-016)
  PR-6 (Day 9):   acl_invalidation_queue + 統合テスト
```

各 PR:
- ✅ pytest 緑
- ✅ import-linter 緑
- ✅ コードレビュー 1+
- ✅ ADR 追加 (該当時)

---

## 17. ファイル参照

| ID | パス | 役割 |
|---|---|---|
| REQ-001 | `01_requirements.md` v0.9 | 要件 |
| FD-001 | `02_functional_design.md` v0.3 | 機能設計 |
| API-001 | `03_api_design.md` v0.3 | API 設計 |
| ARCH-001 | `04_architecture.md` v0.3 | アーキ |
| SPIKE-001 | `05_poc_spike_plan.md` v0.3 | スパイク |
| TPL-001 | `06_jinja2_templatization_plan.md` v0.1 | UI テンプレ計画 |
| A11Y-001 | `07_a11y_verification_report.md` v0.1 | a11y |
| EX-001 | `08_feature_extraction_example.md` v0.1 | 抽出例 |
| ROAD-001 | `09_implementation_roadmap.md` v0.1 | ロードマップ (旧版) |
| **WF-001** | **`10_implementation_workflow.md` v0.1** | **本書（改訂版）** |
