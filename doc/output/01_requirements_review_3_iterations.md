# 要件定義書 3 イテレーション critique レビュー最終レポート

| 項目 | 内容 |
|---|---|
| 対象 | `doc/output/01_requirements.md` |
| バージョン推移 | v0.3 → v0.4 (Iter1) → v0.5 (Iter2) → v0.6 (Iter3) |
| レビュー日 | 2026-05-14 |
| モード | `/sc:spec-panel --mode critique --iterations 3` |
| 投入エージェント | 計 9 名（各 Iter 3 名並列）|

---

## 1. エグゼクティブサマリ

3 イテレーションで合計 **9 エージェント** が並列に critique を実施。Critical 論点 17 件、Major 論点 31 件、Minor 論点 14 件を抽出。全項目を v0.4 / v0.5 / v0.6 に順次反映。

**最終スコア（v0.6 推定）:**

| 観点 | v0.3 | v0.4 | v0.5 | v0.6 |
|---|:-:|:-:|:-:|:-:|
| Clarity（明瞭性） | 5 | 7 | 8 | **9** |
| Completeness（網羅性） | 5 | 6 | 8 | **9** |
| Testability（検証可能性） | 4 | 5 | 7 | **8** |
| Consistency（内部整合） | 5 | 6 | 8 | **9** |

**最終判定**: ✅ **次フェーズ (機能設計書 `02_functional_design.md`) へ進行可**

---

## 2. イテレーション別実施内容

### Iteration 1: 構造的・致命的論点

**投入エージェント**: requirements-analyst / system-architect / quality-engineer

**主要指摘 (Critical / Major):**
- US-06 受入基準の重複（3 エージェント共通指摘）
- 分類器・代表ファイル選定アルゴリズム未確定なのに受入条件で動作必須化
- NFR-P-01 と NFR-P-09 の合算 SLA 未定義
- AC が定性的、Given-When-Then 化されていない
- ACL Authority の単一責務境界が要件上未定義
- target_root 抽象に UNC 実装詳細リーク（StorageBackend 抽象化必要）
- NFR-M-05 ミューテーション 80% / NFR-M-07 マトリクス E2E が CI 非現実的

**ユーザ確定事項**:
1. 分類器を v0.4 で具体化
2. 合算 p95 ≤ 600ms
3. プライマリ US + 認可関連を GWT 化
4. StorageBackend 拡張想定あり（SharePoint 等）

**v0.4 反映**: US-06 重複削除 / プライマリ US の GWT 化 / StorageBackend (FR-31) / 分類器 (FR-32) / 代表ファイル選定 / 600ms 合算 / NFR-M 緩和 / ACL Authority 章 / nDCG@20 ベンチ。

### Iteration 2: 詳細詰め (Security / Backend / Root-Cause)

**投入エージェント**: security-engineer / backend-architect / root-cause-analyst

**主要指摘:**
- AC-05b post-condition 違反時の挙動が二重定義（全体破棄 vs 部分マスク）
- AC-05a.2「egress ゼロ」の検証方法不十分（OS ファイアウォール必要）
- EgressPolicy ワイルドカードの脆弱性（DNS リバインド / SNI スプーフ）
- AccessControlledRepository「物理的禁止」の実装保証未定義
- AC-10.2 編集距離計算の責務レイヤ・計算量爆発リスク
- gold-set の循環参照（機能名機密 vs CI 平文）
- 代表ファイル選定の決定性破綻（タイブレーク未定義）
- NFR-P-01 合算 600ms の算術破綻（マージン重複加算）
- 受入条件 #22 が "500ms" 残置（v0.4 改訂漏れ）

**ユーザ確定事項**:
1. LLM 検証失敗 → 全体破棄 + 汎用エラー + リトライ禁止
2. egress 制御 → WFP + 厳格 FQDN + IP 制限
3. DB 境界 → import-linter + CI ブロック
4. 性能予算 → NFR-P-01 補足に明記

**v0.5 反映**: AC-05b 全体破棄ポリシー / WFP egress / import-linter (NFR-M-10) / NFR-P-11 予算配分表 / AclProvider・BackendCredentialProvider 抽象分離 / 編集距離 Unicode + 事前計算 / タイブレーク規則 / 障害注入 8 シナリオ / gold-set ダミー限定 / SID 再利用検知 / 辞書バージョニング / 共起事前計算 / 本番昇格再校正フェーズ。

### Iteration 3: 最終仕上げ (Writing / Performance / SMART)

**投入エージェント**: technical-writer / performance-engineer / requirements-analyst

**主要指摘:**
- NFR-S-17 と NFR-P-11 マージン重複加算リスク
- NFR-P-11 ACL 50ms に NTFS pull verify が収まらない
- FR-21 / NFR-S-17 / NFR-Q-07 が孤立要件（受入条件未参照）
- Q-16 (分類器辞書 owner) / Q-17 (gold-set owner) が PoC ブロッカー
- 改訂履歴の単一セル長文
- 目次 TOC 欠落
- NFR-Q-08 CI 並列度 / 回帰閾値未定義
- NFR-S-22 SID 再利用パージ SLA 未定義
- NFR-C-09 ローテーション間隔未定義

**ユーザ確定事項**:
1. Q-16: PoC チームが初期語彙、業務固有は本番昇格時に業務担当者
2. Q-17: PoC チームがダミー語彙で初版 (20 件)、クラウドソーシングで 50 件へ

**v0.6 反映**:
- 目次 TOC + 読み手別クイックリファレンス
- 改訂履歴整形
- NFR-S-17 マージン共有明文化、NFR-P-11 並列化許容 + L2 ヒット前提
- FR-21 / NFR-S-17 / NFR-Q-07 を AC 化、受入条件 33〜38 追加
- NFR-Q-08 CI 並列度 + 回帰閾値 -5%
- NFR-Q-09 train/eval split
- NFR-S-22 パージ SLA 30 秒
- NFR-C-09 ローテーション 90 日
- NFR-O-05 完了判定指標 5 項目
- NFR-M-09 各シナリオ別表
- NFR-R-04 削除（重複）
- 受入条件 #22 を「NFR-P-01 を満たす」に短縮
- 用語集 OBO 略称
- Q-09 / Q-16 / Q-17 解決マーク
- 付録 A v0.6 化（dpapi_scope / pull_verify_mode / wfp_strict / dictionary_version 等）

---

## 3. 残オープン論点（次フェーズ持ち越し可）

| ID | 論点 | 持ち越し先 |
|---|---|---|
| Q-06 | デプロイ環境 | 04_architecture.md |
| Q-08 | スケジューラ | 02_functional_design.md |
| Q-10 | TOTP MFA の実装範囲 | 02_functional_design.md |
| Q-11 | Web UI Explorer 起動方式 | 02_functional_design.md |
| Q-14 | ファセット件数の表示単位 | 02_functional_design.md |

これらはいずれも PoC 着手のブロッカーではない。

---

## 4. 進行判定

✅ **次フェーズ (機能設計書) へ進行可**。理由:

1. Critical 論点はすべて v0.6 で解消
2. 孤立要件 (FR-21 / NFR-S-17 / NFR-Q-07) を受入条件にマップ
3. SMART 違反 6 件をすべて修正
4. Q-16 / Q-17 が確定し、PoC オーナーシップ明確
5. v0.4 → v0.5 → v0.6 で 4 観点すべて改善（平均 +3 ポイント / 観点）

---

## 5. 推奨される次の行動

1. **`02_functional_design.md`** 着手
   - モジュール構成（StorageBackend / AclProvider / SearchEngine / AccessControlledRepository）
   - データフロー図（マルチルートスキャン / Hybrid ACL 同期 / 共起事前計算 / 代表ファイル選定）
   - シーケンス図（ログイン / 検索 / 影響範囲調査 / Codex CLI 経由）
   - 画面遷移 + Web UI ワイヤーフレーム
2. **スパイク実施**（PoC 着手前）
   - NTFS `GetEffectiveRightsFromAcl` のスループット
   - FTS5 + Bitmap pre-filter の p95
   - UNC SMB スキャンスループット
3. **オープン論点 Q-06 / Q-08 / Q-10 / Q-11 / Q-14** を機能設計書内で AC 化
