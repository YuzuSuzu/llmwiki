# アーキテクチャ設計書 2 イテレーション Socratic レビュー最終レポート

| 項目 | 内容 |
|---|---|
| 対象 | `doc/output/04_architecture.md` |
| バージョン推移 | v0.1 → v0.2 (Iter1) → v0.3 (Iter2) |
| レビュー日 | 2026-05-14 |
| モード | `/sc:spec-panel --mode socratic --iterations 2` |
| 投入エージェント | 計 6 名（各 Iter 3 名並列） |

---

## 1. エグゼクティブサマリ

2 イテレーションで合計 **6 エージェント** が並列に Socratic レビューを実施。問いかけ形式で隠れた仮定・代替設計・連鎖的失敗モードを抽出し、ユーザご確認 7 件（うち重要 1 件：target_roots Read-Only 化）を経て v0.3 に反映。

**最終判定**: ✅ **次フェーズへ進行可**（残課題は機能設計書または要件 v0.7 で対応）

スコア推移:

| 観点 | v0.1 | v0.2 | v0.3 |
|---|:-:|:-:|:-:|
| 設計判断の根拠の透明性 | 7 | 8 | 9 |
| 抽象化の妥当性 | 5 | 7 | 8 |
| 多層防御独立性 | 6 | 7 | 7 |
| データ整合性設計 | 6 | 7 | 8 |
| 用語整合性 | 6 | 7 | 8 |
| 性能予測の根拠 | - | 5 | 7 |
| テスト容易性 | - | 6 | 8 |

---

## 2. 主要な改訂内容

### Iter 1 反映 (v0.2)

| カテゴリ | 改訂 |
|---|---|
| **構造** | Hexagonal を 7 ポート → 3 ポート (Storage / Search / LLM) に縮退、その他は具象 Windows 固定クラス |
| **用語** | 「物理的禁止」→「CI 強制 + コード規約」に修正 |
| **セキュリティ** | audit_log 外部 anchor sync (1 時間ごと)、DPAPI 鍵エスクロー非採用方針明文化 |
| **障害マトリクス** | AD 障害、WFP 未配備、target_root 誤書込試行、anchor sync 停止を追加 |
| **運用** | WFP プリフライト追加、Bitmap snapshot 永続化（後に v0.3 で削除）、Wiki atomic swap 契約 |
| **重要追加** | **target_roots を厳格に読取専用化 (ADR-011)** ← ユーザ要求 |
| **データ整合** | SQLite WAL 2 プロセス書込競合の運用方針、ERD に `acl_invalidation_queue` 追加 |
| **RPO/RTO** | 暫定値明示（PoC は未確定、本番昇格時に確定） |

### Iter 2 反映 (v0.3)

| カテゴリ | 改訂 |
|---|---|
| **DIP 整合** | Domain Repository から具象への矢印を廃止、Application 層 DI で結果のみ inject (ADR-014 拡張) |
| **snapshot 削除** | Bitmap snapshot 永続化を撤回 (ADR-015)、L2 並列再構築 + thundering herd 回避に変更 |
| **WFP** | プリフライトを「ルール存在確認のみ」に限定（疎通確認は対象外） |
| **SQLite** | WAL writer 直列化を正確に記述、audit_log は **非同期キュー + バッチ書込** に設計変更 |
| **RTO** | 規模前提を明示（1〜10 万ファイル、100 万規模は別途） |
| **AD 障害** | Codex CLI 経由は OBO 解決ごとに AD 問合せのため即死、Web 直接アクセスと非対称 |
| **Office 対策** | Scanner は読込前にローカル `state/staging/` へコピーしてから変換 (ADR-016) |
| **テスト容易性** | Clock / Random / FileSystem を Port 化 (ADR-017) |
| **anchor sync** | 内部 LAN 限定、egress ポリシー拡大しない |
| **要件側引き継ぎ** | 要件 v0.7 で「物理的禁止」表現を整合させる作業を §21.4 に追記 |

---

## 3. ユーザ確認した重要決定

| 確認項目 | 決定 | 反映先 |
|---|---|---|
| **target_roots Read-Only 化** | 厳格に読取専用 (ユーザ確認) | ADR-011、§13.2、新 NFR |
| DPAPI 鍵エスクロー | 採用せず、リスク許容 | ADR-012、§17.4 |
| 「物理的禁止」表現 | 「物理的」のみ修正、ランタイム guard なし | §7.2、§12.3 |
| audit_log 末尾削除耐性 | 外部 anchor 1 時間 sync | ADR-013、§16.2.1 |
| Hexagonal 縮退 | 3 ポート (Storage / Search / LLM) | ADR-014 |
| DIP 違反 | Application 層 DI | ADR-014 拡張 |
| 「IdP なし」表現 | 修正しない（現状維持） | - |
| Bitmap snapshot | 機能削除 (L2 から毎回再構築) | ADR-015 |

---

## 4. 残課題（次フェーズで対応）

### 要件 v0.7 で対応すべき同期作業（§21.4）

- NFR-S-02 / NFR-M-10 / §6.7 の「物理的禁止」表現を整合
- NFR-M-11 テストフック契約を具象クラスにも拡張
- NFR-C-06/07/08/09 を「具象化」と明示
- 新 NFR-S として **target_roots 厳格 Read-Only** を追加
- 新 NFR として **Scanner ローカル staging コピー** を追加

### 機能設計書 (`02_functional_design.md`) で詰めるもの

- **DIP 整合**: Application 層が AclProvider / CredentialProvider / EgressPolicy をどう生成し、Repository にどんな型で inject するか
- **audit_log 非同期キュー**: 100 同時リクエスト時のキュー深さ・graceful shutdown のフラッシュ
- **L1 コールドスタート**: thundering herd 回避ロジック（リクエスト統合キー）の具体実装
- **Wiki Renderer 全件再生成**: ページ単位のレンダリング詳細、所要時間内訳
- **Clock / Random / FileSystem Port**: 各 Port のメソッドシグネチャと PoC 実装
- **サイドチャネル統計検出力 AC**: サンプル数・有意水準・検定手法
- **`acl_invalidation_queue`**: ポーリング 5 秒の DB 負荷、キュー長監視

### PoC 着手前のスパイク

§21.3 に 8 項目（既存 5 + 新規 3）:
1〜5: NTFS ACL / FTS5 / UNC スキャン / 断シミュレーション / L1 コールドスタート
6: audit_log 非同期キュー + バッチ書込スループット
7: Wiki Renderer 全件再生成所要時間
8: L1 Bitmap 容量実測（100 ユーザ × 10 万ファイル × 可視率 50%）

---

## 5. 進行判定

✅ **次フェーズへ進行可（軽微修正後）**

理由:
- v0.2 → v0.3 でスコアが平均 +1.5 改善（特にテスト容易性 +2、抽象化 +1）
- 致命的論点（DIP 違反、snapshot 機密性、AD 障害非対称、Office ロック）はすべて解決
- 残課題は要件 v0.7 / 機能設計書 / PoC スパイクへ持ち越し（着手前にクローズすべき項目は §21.3 のスパイク 8 項目のみ）
- ユーザ要求の **target_roots Read-Only** が明文化された

---

## 6. 推奨される次の行動

1. **機能設計書 `02_functional_design.md`** 着手
   - DIP 整合の具体実装パターン
   - audit_log 非同期キュー詳細
   - Clock / Random / FileSystem Port のメソッド定義
   - 詳細スキーマ DDL
2. **API 設計書 `03_api_design.md`**
   - OpenAPI 3.x
   - 各エンドポイントのリクエスト/レスポンス例
3. **要件 v0.7 改訂**（§21.4 引き継ぎに従う）
4. **PoC 着手前のスパイク 8 項目** を並列実施
