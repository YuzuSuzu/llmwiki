# 要件定義 再 DR（統合レビュー）

| 項目 | 内容 |
|---|---|
| 対象 | `doc/output/01_requirements.md` v0.1 |
| 前提 | ユーザ確定 7 決定（後述） |
| 参加レンズ | Security / Backend / Quality / Root-Cause / Performance |
| レビュー日 | 2026-05-14 |
| 次工程 | v0.2 反映 → `02_functional_design.md` |

---

## 0. 確定前提（ユーザ回答済）

1. アクセス拒否 → **エラーを返す**（隠蔽不採用）
2. ACL 粒度 → **機能単位 + ファイル単位**
3. ACL の真実の源 → **NTFS ACL**
4. PoC → **ダミーデータ先行**
5. 外部 LLM → **完全禁止**（Codex CLI ターミナル接続のみ可）
6. IdP → **存在しない、完全自前認証**
7. **機能名そのものも機密**

---

## 1. エグゼクティブサマリ（経営判断レベル）

**現状の v0.1 のままでは設計に進めない。**5 つのレンズすべてが、以下 3 件を「実装着手前に絶対に決めるべき」と指摘した。

### 🔴 Blocker（着手前に決定必須）

| # | 論点 | レンズ | 一行要約 |
|---|---|---|---|
| **B-1** | **Codex CLI と「外部 LLM 完全禁止」の論理矛盾** | Security / Root-Cause | Codex CLI は Anthropic クラウドへ送信する。stdout に機能名・スニペットが入った瞬間に外部送信成立 |
| **B-2** | **「機能名機密」と `/similar-features` の根本対立** | Root-Cause | 機能名が機密なら「A に似た B（機密）」を答えること自体ができない。US-02 の意味再定義が必要 |
| **B-3** | **「NTFS ACL = 真実の源」と「完全自前認証」のマッピング不在** | Root-Cause / Backend / Security | 自前ユーザ ID ↔ Windows SID のマップ表が新たな真実の源になり、前提を破壊する |

これら 3 件の決定なしには、機能設計・API 設計・アーキテクチャは破綻する可能性が高い。

---

## 2. 全レンズ共通の合意点（クロスバリデーション済）

複数エージェントが独立に到達した結論:

| # | 合意点 | 指摘レンズ |
|---|---|---|
| C-1 | **多層防御必須**（API + DB + OS ACL の 3 層） | Security / Backend |
| C-2 | **FTS5 の機能名平文格納がインデックス自体を機密化させる** | Security / Quality / Root-Cause |
| C-3 | **`raw/converted/` `wiki/` `state/index.db` は OS レベルでサービスアカウント専用化必須** | Security / Backend / Quality / Root-Cause |
| C-4 | **NTFS ACL 同期は Hybrid（push on scan + pull verify w/ TTL 60s〜5min）** | Backend / Performance |
| C-5 | **ACL チェックは類似計算 _前_ に適用**（後フィルタはスコア分布で漏洩） | Security / Performance / Quality |
| C-6 | **Codex CLI は依頼ユーザのトークンで動くべき**（Confused Deputy 回避） | Security / Backend |
| C-7 | **`answer_logs` は hash chain による改ざん検知必須**、機密スニペットは保存禁止 | Security / Backend / Quality |
| C-8 | **Fail Closed**（ACL ストア障害時は全クエリ 503） | Security / Backend |
| C-9 | **エラー応答は 403/404 を統一フォーマット化**（情報量サイドチャネル防止） | Quality / Security |
| C-10 | **NFR-P-01 (500ms) はコールド時に達成不能** → 温時/冷時の二段定義に分離 | Performance |

---

## 3. 重大リスク（カテゴリ別）

### 3.1 認可・ACL

| ID | リスク | 推奨対処 |
|---|---|---|
| R-A1 | FTS5 仮想表に RLS が効かず直接 `MATCH` で全件横断可能 | FTS5 結果を必ず `INNER JOIN file_acls` でフィルタ。`raw_fts` への直接アクセスを Repository 層で物理的に塞ぐ |
| R-A2 | 機能単位 ACL を「ファイル ACL の積集合」から自動導出するロジックが未定義 | `feature_acls` を `feature_mentions` 経由でファイル ACL から導出する明示的ジョブ |
| R-A3 | NTFS ACL の継承・拒否 ACE・グループ多段展開が未考慮 | `GetEffectiveRightsFromAcl` で実効権限のみを使用、生 ACE は使わない |
| R-A4 | 自前認証ユーザ ID と Windows SID のマッピング層が未定義 | `users.sid` カラムを必須化、未マップユーザは全拒否 |

### 3.2 サイドチャネル

| ID | リスク | 推奨対処 |
|---|---|---|
| R-S1 | 類似スコアの統計差分から機密機能の存在推測 | スコアは要求ユーザの可視部分集合のみで再計算、グローバル値返却禁止 |
| R-S2 | 応答時間差（FTS5 ヒット vs miss）からの推測 | 一定時間応答 / ダミー遅延の挿入、p95 差を 50ms 以内に正規化 |
| R-S3 | エラーメッセージの 403 vs 404 差分 | エラー応答を統一（403 のみ、本文に内部情報を含めない） |
| R-S4 | スニペット境界に隣接する機密記述の混入 | スニペット生成時に機能 ID ベースで切り出し、隣接 300 字内の他機能露出をチェック |
| R-S5 | `wiki/indexes/feature_to_folder_index.md` が全機能を一覧化 | wiki/ は **ユーザ別生成 or API 経由配信のみ**、ファイル直公開禁止 |

### 3.3 データ整合性

| ID | リスク | 推奨対処 |
|---|---|---|
| R-D1 | TOCTOU（チェック後の権限変更） | レスポンス送信直前の最終 `AccessCheck`、TTL ≤ 60s |
| R-D2 | インデックス更新と ACL 同期のレース | 同一 WAL トランザクション、または `mentions.indexed_at` vs `acls.synced_at` 比較で古い方優先 deny |
| R-D3 | ACL ドリフト（NTFS 変更が DB に反映されない） | `acl_sync_state.ntfs_sd_hash` で差分検知、日次 drift スキャン |
| R-D4 | NTFS の「実は壊れている」（孤児 SID、Everyone:Full、循環継承） | PoC で再現不可。本番投入前に NTFS 健全性スキャンを別ジョブ化 |

### 3.4 性能

| ID | リスク | 推奨対処 |
|---|---|---|
| R-P1 | NTFS pull のみで 10 万ファイル × クエリ毎は 5〜20 秒級 | 3 層キャッシュ（プロセス内 Bitmap / SQLite acl_cache / 事前計算ジョブ） |
| R-P2 | コールドキャッシュ時に NFR-P-01 (500ms) 不達 | 温時 500ms / 冷時 2,000ms の二段 NFR に分離 |
| R-P3 | `feature_similarity` の都度再計算は CPU 重い | 上位 K のみ ACL 適用後に再ソート、全件再計算は避ける |

### 3.5 監査・運用

| ID | リスク | 推奨対処 |
|---|---|---|
| R-O1 | `answer_logs` が機密の集積化 | hash chain + 別アカウント所有の append-only ファイル + 機密スニペットは ID のみ保存 |
| R-O2 | PoC 受け入れ条件に監査条項ゼロ → 本番昇格レビュー却下リスク | PoC 段階で監査担当を巻き込み、認証・暗号化・ログ保護条項を v0.2 に含める |
| R-O3 | バックアップに `state/index.db` `raw/converted/` を平文で含むと漏洩 | AES-256 暗号化、鍵は DPAPI 保護 |

---

## 4. v0.2 に追加すべき要件（統合版）

### 4.1 新 FR

| ID | 機能 | 出典 |
|---|---|---|
| FR-14 | 完全自前認証（Argon2id + セッション + CSRF + ロックアウト + TOTP 管理者必須） | Sec |
| FR-15 | NTFS ACL Hybrid 同期（push on scan + pull verify TTL 60s〜5min） | BE / Perf |
| FR-16 | ユーザ ↔ Windows SID マッピング管理（`users.sid` 必須、未マップは全拒否） | BE / RCA |
| FR-17 | 機能単位 ACL 自動導出（ファイル ACL の積集合、`feature_mentions` 経由） | BE |
| FR-18 | On-Behalf-Of トークン伝播（Codex CLI / `tools/*.py` 経由） | Sec / BE |
| FR-19 | 監査ログ閲覧 API（管理者専用、hash chain 検証付き） | Sec / BE |
| FR-20 | ACL drift 検知ジョブ（日次 NTFS SD ハッシュ突合） | BE / Quality |
| FR-21 | バックアップ暗号化（AES-256、鍵は DPAPI 保護） | Sec |

### 4.2 新 NFR (Security)

| ID | 内容 |
|---|---|
| NFR-S-05 | 認証必須（匿名アクセス禁止） |
| NFR-S-06 | フォルダではなく **ファイル + 機能** 単位 ACL を全クエリで適用 |
| NFR-S-07 | アクセス拒否は **403 統一エラー**、404 と区別しない |
| NFR-S-08 | `raw/converted/` `wiki/` `state/index.db` は OS レベルでサービスアカウント排他 |
| NFR-S-09 | `wiki/` は **API 経由配信のみ**、ファイル直公開禁止 |
| NFR-S-10 | 類似機能の ACL フィルタは類似計算 _前_ に適用 |
| NFR-S-11 | 外部 LLM 送信完全禁止（egress ファイアウォールで強制、Codex CLI は別ポリシー） |
| NFR-S-12 | Fail Closed（ACL ストア / users DB 障害時は 503） |
| NFR-S-13 | `answer_logs` は hash chain、機密スニペット本体は保存禁止（feature_id のみ） |
| NFR-S-14 | ログマスキング（ファイル名・スニペット・機能名は平文ログ禁止、ID のみ） |
| NFR-S-15 | AI エージェント Delegation（依頼ユーザの On-Behalf-Of トークン強制） |
| NFR-S-16 | FTS5 機能名秘匿: 候補は (a) SQLCipher で DB 全体暗号化、(b) HMAC ハッシュトークン化、(c) OS ACL + 物理隔離 のいずれか採用 |
| NFR-S-17 | サイドチャネル正規化: 応答時間差 p95 ≤ 50ms |
| NFR-S-18 | シークレット保管: パスワードハッシュ・セッション署名鍵・hash-chain 鍵は DPAPI 保護、`.env` 平文禁止 |
| NFR-S-19 | PoC データ分離契約: ダミーディレクトリ外のスキャン追加は明示承認、CI でガード |

### 4.3 新 NFR (Reliability / Performance / Maintainability)

| ID | 内容 |
|---|---|
| NFR-R-04 | Fail Closed（再掲） |
| NFR-R-05 | ACL 反映 SLA: 権限剥奪から検索結果反映まで ≤ 5 分（L1 キャッシュ TTL と一致） |
| NFR-R-06 | インデックス更新と ACL 同期のトランザクション整合性 |
| NFR-P-01' | `/search-feature` p95: **温時 ≤ 500ms / 冷時 ≤ 2,000ms** の二段定義に修正 |
| NFR-P-04 | 可視 file_id 集合構築: 10 万ファイル × 1 ユーザで ≤ 200ms（Bitmap 演算） |
| NFR-P-05 | NTFS ACL 差分再評価: 1,000 ファイル変更で ≤ 30 秒 |
| NFR-M-05 | ACL 関連コードのカバレッジ: 行 95% / 分岐 90% / ミューテーション 80% |
| NFR-M-06 | 認可バイパス系ネガティブテスト 50 ケース以上 CI 必須 |
| NFR-O-01 | PoC スキーマと本番スキーマを同一に保つ（差分はデータのみ） |
| NFR-O-02 | PoC 段階で監査担当レビューを通すこと（受入条件に追加） |

### 4.4 新スキーマ（v0.2 概要、詳細は `02_functional_design.md` で）

| テーブル | 役割 |
|---|---|
| `users` | user_id, sid (Windows SID), display_name, status |
| `sessions` | session_id, user_id, token_hash, expires_at |
| `file_acls` | file_id, sid, perm (allow/deny), source, synced_at |
| `feature_acls` | feature_id, sid, perm, derived_from (派生元) |
| `folder_acls` | folder_id, sid, perm, inherited |
| `acl_sync_state` | path, ntfs_sd_hash, last_synced_at |
| `audit_log` | hash chain (prev_hash, row_hash) で改ざん検知 |
| `redacted_answer_logs` | feature_id のみ保存、スニペット本文は保存禁止 |

---

## 5. PoC 受け入れ条件の追加（v0.2 反映案）

現 13 条に以下を追加:

```
14. 認証なしの匿名アクセスは全 API で 401 を返す
15. ユーザ A が ACL 未許可ファイルのパスを直接指定しても 403
16. state/index.db を OS の別ユーザで開いても拒否される
17. wiki/ 配下を「不可視ユーザ視点」で grep して機密機能名のヒットがゼロ
18. NTFS で権限剥奪後、5 分以内に検索結果から該当ファイルが消える
19. answer_logs の hash chain が破壊された場合に検知できる
20. Codex CLI からの呼び出しでも依頼ユーザの ACL が適用される
21. 監査担当のレビューを通過している
```

---

## 6. ユーザ再確認すべき決定事項（v0.2 着手前）

### Q-A. Codex CLI のスコープ厳密化（最優先）

ユーザは「外部 LLM 完全禁止だが Codex CLI 接続は OK」と回答。しかし **Codex CLI は Anthropic クラウドへ stdout を送信** する。以下のどれが意図か?

- (a) Codex CLI **に渡してよいのは「機能 ID + フォルダ ID」のみ**、機能名・スニペット・ファイル名は禁止
- (b) Codex CLI への送信は容認（つまり「外部 LLM 完全禁止」は OpenAI 等の他社 API のみを意味する）
- (c) Codex CLI を使うのは **管理者のみ + 機密度 Internal 以下のみ**
- (d) Codex CLI 経由でも機能名・スニペットを送ってよい（実質ザル）

### Q-B. 「類似機能」の意味再定義

機能名が機密の前提下では `/similar-features` が成立しない。以下のどれを採るか?

- (a) `/similar-features` は **要求ユーザが両方とも可視な機能だけ** を返す（機密同士の類似は隠れる）
- (b) `/similar-features` を **PoC では実装しない**、US-02 を後回し
- (c) 類似機能は **機能 ID で返し、機能名は別 API で個別解決**（ID 経由で 1 件ずつ ACL チェック）

### Q-C. 自前認証ユーザ × Windows SID マッピング方式

- (a) 管理者が `users.sid` を手動登録（小規模向け）
- (b) Windows ドメインの net user / `LookupAccountName` で自動解決
- (c) サービスアカウントで全 NTFS 読取、ユーザ ID で論理フィルタのみ（NTFS ACL を真の源にしない実質案）

### Q-D. FTS5 機能名秘匿の方式

- (a) **SQLCipher** で DB 全体暗号化（最も簡易、性能低下あり）
- (b) **HMAC ハッシュトークン化**（全文検索品質低下、スニペットは別暗号化テーブル）
- (c) **物理隔離 + OS ACL のみ**（DB は平文だがサービスアカウント排他、運用負担小）

---

## 7. PoC で計測すべきベンチマーク（Performance より）

着手前に以下のスパイクを実施し、設計の前提を確定する:

1. **NTFS ACL 評価スループット**: `GetEffectiveRightsFromAcl` を 1 万 / 10 万ファイル × 1〜100 並列で ms/file 計測
2. **FTS5 + Bitmap pre-filter**: 可視率 10%/50%/90% × コーパス 1 万/10 万 の 6 条件 p50/p95/p99
3. **L1 キャッシュミス時の劣化曲線**: ACL 1,000 件変更直後の `/search-feature` p95 を 1 分刻みで追跡

---

## 8. 次のアクション

1. **ユーザ判断**: Q-A / Q-B / Q-C / Q-D に回答
2. **v0.2 反映**: 上記回答 + 本ドキュメントの追加要件を `01_requirements.md` に反映
3. **スパイク**: §7 のベンチマークを PoC 着手前に実施
4. **`02_functional_design.md` 着手**: マッピング層・ACL エンフォースメント・スキーマ詳細を固める

---

## 参考: 各レンズの個別レポートサマリ

| レンズ | 最重要指摘 |
|---|---|
| **Security** | FTS5 平文インデックスが「機能名機密」を貫通する。SQLCipher / HMAC / OS ACL のいずれか必須 |
| **Backend** | 多層防御 + Hybrid ACL 同期。`AccessControlledRepository` 経由でしか `feature_mentions` を読めない物理境界を作る |
| **Quality** | ACL マトリクス E2E をユーザ A/B/C × フォルダ Alpha/Beta/Gamma で毎 PR 実行。wiki/ の不可視ユーザ視点 grep を CI 必須化 |
| **Root-Cause** | Codex CLI 矛盾、機能名機密 × 類似検索の対立、NTFS × 自前認証のマッピング不在、の 3 大論理矛盾 |
| **Performance** | NFR-P-01 を温時/冷時の二段に分離。3 層キャッシュ（Bitmap / SQLite acl_cache / 事前計算）必須 |
