# T20 監査担当レビュー報告書

| 項目 | 内容 |
|---|---|
| ドキュメント ID | AUDIT-REVIEW-001 |
| 監査者 | 代理: security-engineer サブエージェント (Claude Opus 4.7) |
| 監査日 | 2026-05-15 |
| 監査対象 | Feature Locator v0.0.1 (T18 + T17 完了時点、ebb904c …) |
| 監査基準 | 01_requirements.md v1.0 / 04_architecture.md ADR-001〜017 / 22_acceptance_criteria_matrix.md |
| 監査範囲 | 領域 A コンプライアンス / B 設計整合性 / C 運用準備 / D テスト品質 |
| 出力先 | `doc/output/29_audit_review_t20.md` |

---

## 利益相反開示 (T19/T20 DR Round 1 C-3 是正)

- **本監査担当 (security-engineer agent) は T14〜T18 の実装支援も提供**しており、設計段階の指摘者と監査者が同一主体である。SOC 2 / ISMS が求める監査独立性 (Auditor Independence) 要件を完全には満たしていない。
- 特に AUD-C-1 (TOTP DPAPI 未結線) は T16 ハードニング設計段階で「結線箇所が user_admin_service.py に必要」と当該 agent が示唆していた領域であり、設計レビュー責任と監査責任が重なる。
- **本番昇格前に第三者監査担当 (代理 security-engineer ではない別 agent / 外部レビュアー) による再監査を強く推奨**する。後段監査 (T22 デプロイ前再監査) は独立担当が実施することを本番昇格条件 (#7 新設) に追加する。
- 本開示は T19 Round 1 DR Critical 指摘 C-3 への正式な是正である。

---

## エグゼクティブ・サマリ

- **総合判定**: **Pass with conditions**
- **本番昇格判定**: **条件付き承認** (Critical 3 件の是正 + 後続監査 5 件を T22 本番デプロイ前までに完了することを条件)
- **独立性留保**: 上記「利益相反開示」を必読。本承認は T22 デプロイ前に独立第三者監査担当が再承認することを前提とする条件付きである。
- ハッシュチェーン (NFR-S-13) / LLM Pre/Post guardrail (AC-05a/05b) / CSRF Token セッションバインド (NFR-S-04) / Cookie secure 本番強制 / WFP+L2 二重防御 (NFR-S-02) など、Round 2 までの 91/93 評点に至る主要な防御線は **要件 v1.0 / ADR-011〜017 に整合**しており、E2E カバレッジ 97.4 % (37 Pass + 1 Skip / 38 AC、`tests/e2e` で 578 件中 Skip 1)。
- 一方、**TOTP secret の DPAPI ラップが application 層で結線されていない (NFR-S-23 未充足)**、**NFR-S-25 / 要件 §10 #17 (Wiki 生成物 grep) の CI 検査ジョブが未実装**、**audit_log 90 日保持 (AC-30 / NFR-S-13) のパージ機構が未実装** の 3 点が本番昇格ブロッカー。
- T21 NFR-O-05 再校正・T22 本番デプロイ手順への引き継ぎ事項を §「後続監査」に列挙する。

---

## 監査領域別判定

### A. コンプライアンス / 規制

| ID | 観点 | 判定 | コメント |
|---|---|---|---|
| A-1 | NFR-S-20 機能名機密 (LLM I/O) | **Pass with note** | `domain/services/llm_guardrail.py` で NFKC + zero-width 除去 + 連結 lookbehind + 2 文字助詞ポスト除外を実装 (R2-C-1)。`application/llm/ask_service.py::_redact_violated_key` で audit metadata の機能名・パス・ファイル名を SHA-256 truncated hash 化 (R2-C-2)。残課題は AUD-MA-1 (canonical_name の NFC/NFKD 異形比較未網羅) を参照。 |
| A-2 | 個人情報 / セキュリティ情報 (PII / 機密) | **Pass with note** | `logging_setup.py::MaskingFilter` が path / 機能名 / SID / email / 40+ 桁 hex token を hash 置換。R2-M-5 で session_id / sid / username / csrf_token / totp_secret 等の extra キーも対象に。`ask_service._safe_error_message` で `api-key=` / `Bearer` / 32+ 桁 hex を redact しエラー長を 200 字で切詰。残課題は AUD-MA-2 (Traceback chain の cause 連鎖が masking filter を経由しないシナリオ) を参照。 |
| A-3 | アクセス制御 ACL | **Pass with note** | `infrastructure/acl/ntfs_acl_provider.py` で deny ACE 優先 (spike_01 ロジック踏襲)。L1 5min / L2 15min / L3 イベント駆動の 3 層キャッシュは `infrastructure/cache/*` + `scanner/acl_sync.py` で実装。Fail Closed (NFR-S-12) は `ask_service._resolve_visible_*` で空集合返却を確認済。残課題は AUD-MA-3 (グループ展開の token-based 評価が `_evaluate_sids_only` 単一 SID 限定) を参照。 |
| A-4 | NFR-S-13 監査証跡完全性 | **Pass with critical** | `infrastructure/audit/hash_chain.py` で genesis 固定 + canonical JSON + RLock 直列化 + ``allow_anchor_accept`` 厳格化 (R2-M-4) 実装。`anchor_sync.py` で LocalFileAnchor + 指数バックオフリトライ実装。HttpAnchor は NotImplementedError スタブ。改竄検知は `test_ac_28_hash_chain_detects_tampering` で確認。**未実装**: ① 90 日保持パージ (AUD-C-3)、② Windows Security Log 連携 anchor (HttpAnchor 実装、ADR-013)。 |

### B. 設計整合性

| ID | 観点 | 判定 | コメント |
|---|---|---|---|
| B-1 | ADR-001〜017 遵守 | **Pass** | ADR-011 Read-Only Source: `scanner/` 配下に `target_roots` への write/unlink/rmtree なし (staging 配下のみ削除、grep 実行で確認)。ADR-014 Hexagonal 3 ports: `.importlinter` に layered + no_raw_db_from_handlers + no_raw_db_from_application + domain_purity の 4 契約が有効 (CI `lint-imports` job で強制)。ADR-013 anchor sync 実装済 (本番 HttpAnchor は別 task)。ADR-017 Clock/Random/FileSystem Port は `domain/ports/` に存在。 |
| B-2 | FR/NFR/AC トレーサビリティ | **Pass with note** | FR-01〜35 / NFR-S/R/P/M/C/O/Q / AC-01〜46 のうち、E2E カバー範囲 (AC-01〜38) は 97.4 %。FR-32〜35 (辞書 AI 自動発見) は仕組み実装済、業務 dpapi 辞書投入は T21 NFR-O-05 で本番校正予定。NFR-P-04 (ACL キャッシュ命中率) / NFR-P-01 (検索 SLA) は spike 観測のみで本番ロードテスト未実施 (T21 範囲)。AC 46d ネガティブ (step-up TTL 超過) は `FakeClock` 拡張待ち (Skip)。 |
| B-3 | 03_api_design / 02_functional_design 整合 | **Pass with note** | R2-M-3 で `/api/v1/ask` を `03_api_design.md` v0.3 §3.12 に反映済。`api/handlers/ask.py::API_ASK_PATH = "/api/v1/ask"` と一致。一点、v0.3 §1.2 設計原則 #3 は「URL に版番号を含めない」と記載しつつ §2.6 / §3.12 / §3.345 で `/api/v1/ask` を採用する**規範矛盾**が残存 (AUD-MI-1)。02_functional_design.md / 04_architecture.md は要件 v1.0 と整合 (D タスク完了済)。 |

### C. 運用準備

| ID | 観点 | 判定 | コメント |
|---|---|---|---|
| C-1 | ランブック / 復旧手順 | **Pass with note** | `doc/runbooks/llm_egress_defense.md` (NFR-S-02 二重防御) は T17 で整備済、L1/L2 障害シナリオ別防御挙動 + 故意の不一致テスト手順 (年次) を明記。DPAPI 鍵失効時の完全再構築手順は 04_architecture.md §17.4 ADR-012 に存在 (target_roots 再スキャン + users/audit_log 再構築のリスク許容)。**不足**: ACL イベント同期失敗時のフォールバック手順が runbook 化されていない (AUD-MI-2)、anchor sync 障害時のリトライ・エスカレーション手順が SLA 明記なし (AUD-MI-3)。 |
| C-2 | 緊急停止 / 切戻し | **Pass with note** | `/admin/system` で LLM mode 緊急 NONE 切替の契約は AC-18 でテスト済、ハンドラ実装は契約レベル。WFP allowlist 無効化は configure_wfp.ps1 で明示手順あり (L2 単独防御で fallback)。`scripts/backup.ps1` / `restore.ps1` 実装済だが、**運用検証 (restore 後の hash chain 連続性) が手順化されていない** (AUD-MI-4)。 |
| C-3 | 監査担当アクセス | **Pass with note** | admin role + step-up MFA で監査ログ閲覧 (`/ui/admin/audit-log`)。`audit_meta_log` で閲覧自体も二次監査記録 (NFR-S-13)。**不足**: 読取専用 audit-viewer role がなく admin role のみ。監査担当が admin 権限を持つことの IAM リスク (Insider Threat、要件 v0.9 で対策強化された一方、専用 role 分離は未実装) (AUD-MA-4)。audit_log CSV/Parquet エクスポートは未実装 (T22 / T23 範囲)。 |

### D. テスト品質 / カバレッジ

| ID | 観点 | 判定 | コメント |
|---|---|---|---|
| D-1 | AC-01〜38 E2E カバレッジ | **Pass** | 37 Pass + 1 Skip (AC-20 backup CLI 経路、T22 検証予定)。`pytest --collect-only` で **578 件**。`tests/e2e/test_ac_*.py` 7 ファイルで categorically 構成、AC IDs 関数名埋め込み。Fake adapter (FakeAclProvider) の代替リスクは spike_01 ロジック踏襲で限定的。 |
| D-2 | セキュリティテスト | **Pass with note** | LLM Pre/Post 違反シナリオ: 全角 / NFKC / 部分一致 / ひらがな / 2 文字助詞 / zero-width をテスト済。CSRF token: `test_ac_12_csrf_token_is_required_for_post`、Step-up: `test_ac_14_step_up_required_for_admin_audit`、Rate limit: `test_rate_limit*.py`、改竄検知: `test_ac_28_hash_chain_detects_tampering`、anchor: `test_ac_29_anchor_sync_writes_local_anchor_file`。**不足**: NFR-S-17 サイドチャネル 50ms 差の統計検定が dummy delay 中央値のみで「分布検査」未実装 (AUD-MI-5)。 |
| D-3 | 性能テスト | **Hold** | NFR-P-01 検索 600ms / NFR-P-04 ACL L1 命中率 / NFR-P-11 段階別予算 / NFR-O-06 audit queue drain ≤100ms はすべて **spike 観測値ベース**、本番ロードテストは **T21 NFR-O-05 再校正範囲**。ロードテスト未実施で本番昇格すると SLA 偽陰性で運用初期に MeantTime-To-Failure が短縮する重大リスク。 |

---

## Critical 指摘 (本番昇格ブロッカー)

### AUD-C-1: TOTP secret が DPAPI ラップなしで平文 (Base32) 保存されている

- **領域**: A-2 / A-3 / B-2
- **観点**: NFR-S-23 (DPAPI スコープ) / FR-13 (TOTP enrollment) / FR-34 (step-up MFA 必須)
- **指摘 (事実)**:
  - `src/feature_locator/auth/totp_secret_storage.py::TotpSecretStorage` は実装済だが、`src/feature_locator/application/admin/user_admin_service.py::add_user` / `::reset_totp` ともに `self._admin_gw.insert_user(... totp_secret=totp_secret)` および `self._admin_gw.update_totp_secret(self._engine, user.user_id, secret)` を **Base32 平文のまま** DB に保存している。
  - 結果として `users.totp_secret` 列に Base32 平文が滞留。`AuthenticationService._users.get_totp_secret(user.user_id)` 取得側も平文期待で構成されている。
  - DB ファイル `state/index.db` への読取権が漏れた場合 (ADR-012 で escrow 不採用 = 鍵紛失時はリスク許容としつつ、平文保存は別個の防御層を完全に失う)、admin 全員の TOTP secret を任意デバイスでクローン可能。
- **リスク**: 発生確率 中 (PoC 期は dev 端末で .db アクセス容易) / 影響度 大 (admin 多要素認証バイパス、 step-up MFA の保証も同時崩壊、Insider Threat 直撃)。
- **是正要求 (必須)**:
  1. `UserAdminService.__init__` で `TotpSecretStorage(DpapiProvider, scope="machine")` を DI し、`add_user` / `reset_totp` の保存前に `storage.store(secret)` を挟む。
  2. `AuthenticationService._users.get_totp_secret` 取得経路に `storage.retrieve(...)` を挟む (DB → Application 層境界で復号)。
  3. 移行: 既存 dev DB の Base32 平文を一括 wrap するマイグレーションスクリプト (`scripts/migrate_totp_dpapi.py`) を準備。
  4. `tests/unit/auth/test_user_admin_service.py` に「`users.totp_secret` 列の生バイトが Base32 ではない」ことを assert する単体テストを追加。
- **期限**: **T22 本番デプロイ前 (必須)**。T21 で実装着手推奨。

### AUD-C-2: NFR-S-25 / 要件 §10 #17 Wiki 生成物 grep の CI 検査が未実装

- **領域**: A-1 / B-1 / D-2
- **観点**: NFR-S-25 (Read-Only 検証) / NFR-S-20 (機能名機密) / 要件 §10 #17 (wiki/ 不可視 grep で機密ヒット 0)
- **指摘 (事実)**:
  - `22_acceptance_criteria_matrix.md` §B #17 で「NFR-S-25 CI grep (T17)」と記載されているが、`.github/workflows/ci.yml` および `scripts/` に Wiki 生成物 (`state/wiki/**`) を grep して機能名 / canonical_name / 機密パスが漏れていないか検査する CI step が **存在しない**。
  - `scripts/grep_*` glob 0 件、`tools/audit*` glob 0 件、ci.yml の job 一覧に grep / audit job なし。
  - NFR-S-25 grep 除外条件 (規範部 §1〜§12 のみ対象、§13 改訂サマリと改訂履歴除外、要件 v0.9 で明記) も実装されていない。
- **リスク**: 発生確率 高 (Wiki 生成は機能毎にレンダリングするため canonical_name が出力に混入する設計、テストで検出されないと本番で漏洩) / 影響度 大 (NFR-S-20 機能名機密の根本破綻、AC-05a/AC-05b の前提崩壊)。
- **是正要求 (必須)**:
  1. `scripts/audit_wiki_grep.py` を新設し、`state/wiki/**/*.md` (および規範部 §1〜§12 を切り出した要件文書) を対象に NFR-S-20 機能名 patterns / 絶対パス / SID / メールを `logging_setup._mask_path_in_message` と同一 regex で検査する。
  2. `.github/workflows/ci.yml` に `wiki-grep` job を追加し、`scripts/audit_wiki_grep.py --strict` を実行。違反 1 件で fail。
  3. `tests/e2e/test_ac_misc.py` (新規) に AC-17 (要件 §10 #17) のテスト関数を追加。
- **期限**: **T22 本番デプロイ前 (必須)**。T21 で実装着手必須。

### AUD-C-3: audit_log 90 日保持パージ (NFR-S-13 / AC-30) が未実装

- **領域**: A-4 / C-1
- **観点**: NFR-S-13 (監査ログ完全性 + 保持期間) / 要件 §6.1 NFR-S-13 / AC-30 (audit_log 保持期間 90 日)
- **指摘 (事実)**:
  - `src/feature_locator/audit/` 配下に retention / 90_day / purge 文字列の grep 0 件。
  - `22_acceptance_criteria_matrix.md` AC-30 は「`test_ac_30_audit_log_schema_supports_retention_metadata` Pass (スキーマ契約のみ)」と記載されており、**実パージジョブ / 期限超過の hash chain split 機構は未実装**。
  - 本番運用 90 日後に DB サイズが爆発、anchor sync 対象が肥大化、改竄検知の検証コストが O(N) で線形悪化する。
- **リスク**: 発生確率 高 (本番運用 3 ヶ月で発火) / 影響度 中 (運用劣化 + 法令対応の場合に詳細未取得期間が発生)。
- **是正要求 (必須)**:
  1. `feature-locator audit-purge --older-than 90d` CLI を追加 (`tools/audit_purge.py`)。
  2. パージ実行前に anchor sync 完了確認 → 期限超過行を独立アーカイブ DB へ `INSERT ... SELECT` で移送 → 元 DB から `DELETE`。アーカイブ DB は 7 年保持 (法令対応想定)。
  3. パージ直前直後の `audit_log` 先頭行で `verify_chain(from_audit_id=新先頭, expected_prev_hash=anchor から取得)` を strict mode で実行し、整合を検証。
  4. Windows Scheduled Task で日次起動 (configure_gmsa.ps1 と同 service account)。
- **期限**: **T22 本番デプロイ前 (必須)**。実装難度高、T21 中に着手。

---

## Major 指摘 (本番昇格条件付き許容、T22 までに対応)

### AUD-MA-1: LLM guardrail Post 検証で canonical_name の NFC/NFKD 異形比較が未網羅

- **領域**: A-1 / D-2
- **観点**: NFR-S-20 / AC-05b.3
- **指摘**: `domain/services/llm_guardrail.py::_visible_canonical_names` は NFKC のみ正規化。LLM 回答テキストも NFKC 正規化されるため検出されるが、`canonical_name` に NFD で正規化された結合文字 (例: ば=は+゛) が DB に存在するとマッチ漏れの可能性。NFR-S-20 厳格化として NFC + NFKD の双方を visible_names 集合に投入することを推奨。
- **是正**: `_visible_canonical_names` を NFC/NFKC/NFKD の和集合に拡張、または DB 投入時に NFC で正規化を強制 (FR-08 ingestion 側で対応)。
- **期限**: T22 本番デプロイ前。

### AUD-MA-2: Traceback chain (cause/context) が masking filter を経由しない

- **領域**: A-2
- **観点**: NFR-S-14
- **指摘**: `MaskingFilter.filter` は `record.msg` / `record.args` / `record.__dict__` のみ対象。`record.exc_info` の Traceback テキスト (`_JsonFormatter.format` で `self.formatException` 経由) は **マスキングされない**。例外メッセージに絶対パス / 機能名 / API キーが含まれた場合、`audit.log` ではなく通常 `feature_locator.log` に漏出する。
- **是正**: `_JsonFormatter.format` で `formatException` 出力を `_mask_path_in_message` に通すか、`MaskingFilter.filter` で `record.exc_info` を事前マスク化。
- **期限**: T22 本番デプロイ前。

### AUD-MA-3: NTFS ACL provider のグループメンバーシップ評価が SID 直指定のみ

- **領域**: A-3
- **観点**: FR-15 / FR-16 / AC-10 (グループ展開)
- **指摘**: `infrastructure/acl/ntfs_acl_provider.py` のコメントで「ユーザ SID 直指定 ACE のみ評価する。グループメンバーシップの解決 (LookupAccountSid + token 評価) は T16 ハードニングで拡張予定」とあるが、現在も拡張されていない。要件 §6.7 ACL Authority が真実源とする NTFS ACL の Built-in / Domain グループ ACE で許可されているファイルが、本番で「明示的個別 SID ACE がない」場合に **誤って拒否される偽陽性**が発生する。
- **是正**: pywin32 `win32security.CheckTokenMembership` + `OpenThreadToken` (impersonate) で token-based 評価に切替。CheckTokenMembership は user token に group SID が含まれているかを OS API で評価するため、Built-in / Domain group ACE を正しく解決する。
- **期限**: T22 本番デプロイ前。E2E ではなく統合テスト (AD 連携環境) で検証。

### AUD-MA-4: 監査担当 (audit-viewer) role が未分離 (admin role と同一)

- **領域**: C-3
- **観点**: NFR-S-26 / IAM 最小権限の原則
- **指摘**: 監査担当が admin role を兼ねないと監査ログ閲覧不可。一方で admin は user-add / disable / TOTP リセット権限を持つため、監査担当が admin 権限を持つと **「自分の悪行を消す」内部統制違反**が成立。step-up MFA + audit_meta_log で抑止しているが、role 分離 (Separation of Duty) 原則からは不十分。
- **是正**: `users.role` に `audit_viewer` (読取専用、`/ui/admin/audit-log` のみ閲覧可、admin 操作不可) を追加。`api/middleware/auth_middleware.py` で role-based authorization を導入。
- **期限**: T22 本番デプロイ前 (要件追補で `FR-36` 新設、または NFR-S-26 の運用範囲拡張)。

---

## Minor 指摘 (T22 以降での対応可、本番昇格は阻害しない)

### AUD-MI-1: 03_api_design.md §1.2 設計原則 #3 と §3.12 の規範矛盾

- **領域**: B-3
- **指摘**: §1.2 設計原則 #3 は「URL に版番号を含めない」とあるが §3.12 / §3.345 で `/api/v1/ask` を採用。
- **是正**: §1.2 設計原則 #3 を「破壊的変更が必要なエンドポイントのみ `/api/v1/...` を採用し、それ以外は無印 (`/search-feature` 等) を維持」と書き換える。T22 までに反映。

### AUD-MI-2: ACL イベント同期失敗時のフォールバック手順が runbook 化されていない

- **領域**: C-1
- **指摘**: 04_architecture.md §11.x で「イベント駆動 L3 同期」が記載されているが、Windows USN journal 取得失敗 / 同期遅延時の運用手順が runbook 化されていない。
- **是正**: `doc/runbooks/acl_event_sync_failure.md` を新設。T22 本番デプロイ準備で必須。

### AUD-MI-3: anchor sync 障害時の SLA / エスカレーション手順未明記

- **領域**: C-1
- **指摘**: `anchor_sync.py` のリトライ 3 回 + 指数バックオフ実装済だが、3 連続失敗時のオペレーション (Pager alert / 監査担当通知 / 24 時間以内の手動再同期 SLA) が未明記。
- **是正**: `doc/runbooks/audit_anchor_sync_failure.md` 新設 + alertmanager / Windows Event Log への hook 実装。T22 本番デプロイ前。

### AUD-MI-4: backup / restore 検証手順が手順化されていない

- **領域**: C-2
- **指摘**: `scripts/backup.ps1` / `restore.ps1` 実装済だが、restore 後の `audit_log` hash chain 連続性検証 / FTS5 index 整合性検証手順が runbook 化されていない。
- **是正**: `doc/runbooks/backup_restore_verification.md` 新設 + `feature-locator audit-verify` + `feature-locator scan --rebuild-fts` を順次実行する手順 SOP。T23 ユーザ向けドキュメントで反映。

### AUD-MI-5: NFR-S-17 サイドチャネル 50ms 差の分布検査未実装

- **領域**: D-2
- **指摘**: `api/sidechannel.py::DummyDelayMiddleware` は中央値ベースの dummy delay 50ms。`AskService.ASK_MIN_LATENCY_SEC = 0.2` の floor padding も実装。**分布尾部 (p99 / p99.9) の差** は計測されていない。攻撃者は中央値ではなく多数サンプル統計で推定するため、分布検査 (KS 検定等) を NFR-S-17 の検証基準に組み込むことを推奨。
- **是正**: `tests/unit/api/test_sidechannel_distribution.py` 新設、200 リクエスト分の応答時間サンプリングで Pre / Post / Timeout / Success の分布差を Kolmogorov–Smirnov 検定で p > 0.05 を要求。T21 / T22 で実装。

---

## 要件トレーサビリティ・マトリックス (B-2)

### FR (主要 11 項目、抜粋)

| FR | 概要 | 実装 | テスト | 状態 |
|---|---|---|---|---|
| FR-05 | NTFS ACL 同期 | `scanner/acl_sync.py` + `infrastructure/acl/ntfs_acl_provider.py` | `tests/e2e/test_ac_06_10_acl.py::test_ac_06_*` | Pass (FakeAclProvider) |
| FR-08 | 全文検索 + FTS5 | `application/search/search_service.py` | `tests/e2e/test_ac_01_05_search.py` | Pass |
| FR-11 | LLM ask | `application/llm/ask_service.py` | `tests/e2e/test_ac_21_25_llm.py` | Pass |
| FR-13 | 類似機能検索 | `application/impact_service.py` + similarity/ | `tests/integration/test_similarity_e2e.py` | Pass |
| FR-14 | 認証 | `domain/services/auth_service.py` | `tests/e2e/test_ac_11_15_auth.py` | Pass |
| FR-15/16 | ACL 評価 + キャッシュ | `infrastructure/cache/acl_cache_orchestrator.py` | `tests/unit/acl/test_*` | Pass |
| FR-17 | 拒否 ACE 優先 | `ntfs_acl_provider.py` (spike_01 ロジック) | `test_acl_e2e.py` | Pass |
| FR-19 | 監査ログ閲覧 | `api/handlers/audit.py` | `tests/e2e/test_ac_16_20_admin.py::test_ac_17` | Pass |
| FR-32〜35 | 辞書 AI 自動発見 | `application/extractor_service.py` (PoC スコープ) | `tests/integration/test_extractor_e2e.py` | Pass (本番校正は T21) |
| FR-34 | step-up MFA 必須 | `auth_service.py::record_step_up` + `auth_middleware.py` | `tests/e2e/test_ac_11_15_auth.py::test_ac_14` | Pass |

### NFR (主要 12 項目)

| NFR | 実装根拠 | 検証手段 | 状態 |
|---|---|---|---|
| NFR-S-02 LLM egress 二重防御 | `infrastructure/llm/azure_openai_adapter.py::_validate_endpoint_url` + `scripts/configure_wfp.ps1` | `doc/runbooks/llm_egress_defense.md` + 年次手動検証 | Pass |
| NFR-S-04 CSRF | `api/middleware/auth_middleware.py` + `domain/services/auth_service.py` (session bound) | `test_ac_12_csrf_token_is_required_for_post` | Pass (R2-C-3) |
| NFR-S-12 Fail Closed | `ask_service._resolve_visible_*` return empty | `tests/unit/llm/test_ask_service.py` | Pass |
| NFR-S-13 hash chain | `infrastructure/audit/hash_chain.py` + anchor_sync.py | `test_ac_27/28/29` | Pass (90 日保持未実装、AUD-C-3) |
| NFR-S-14 ログマスキング | `logging_setup.py::MaskingFilter` | `tests/unit/hardening/test_masking_filter.py` | Pass (AUD-MA-2 Traceback 漏洩あり) |
| NFR-S-17 サイドチャネル | `api/sidechannel.py::DummyDelayMiddleware` + `AskService.min_latency_sec` | `tests/unit/api/test_*` | Pass (AUD-MI-5 分布検査未) |
| NFR-S-20 機能名機密 | `domain/services/llm_guardrail.py` + `ask_service._redact_violated_key` | `test_ac_21_25_llm.py` | Pass (AUD-MA-1 異形比較未網羅) |
| NFR-S-23 DPAPI スコープ | `auth/totp_secret_storage.py` (実装あり、未結線) | `tests/unit/hardening/test_dpapi_provider.py` | **Fail (AUD-C-1)** |
| NFR-S-25 Read-Only 検証 | (CI grep 未実装) | (未実装) | **Fail (AUD-C-2)** |
| NFR-S-26 step-up MFA TTL | `auth_service.py` + `auth_middleware.py` | `test_ac_14` | Pass |
| NFR-O-06 audit queue | `application/audit_service.py` | spike_06 | Pass (T21 ロードテスト待ち) |
| NFR-M-10 import-linter | `.importlinter` 4 contracts | CI `lint-imports` job | Pass |

### AC マトリックス整合性 (B-2 + D-1)

| AC | テスト関数 | 実行結果 | 監査確認 |
|---|---|---|---|
| AC-01〜05 検索 | `test_ac_01_*` 〜 `test_ac_05a_*` | Pass | OK |
| AC-06〜10 ACL | `test_ac_06_*` 〜 `test_ac_10_*` | Pass (FakeAclProvider) | OK (NTFS グループは AUD-MA-3) |
| AC-11〜15 認証 | `test_ac_11_*` 〜 `test_ac_15_*` | Pass | OK |
| AC-16〜20 管理 | `test_ac_16_*` 〜 `test_ac_20_*` | 4 Pass + 1 Skip | OK (Skip は T22) |
| AC-21〜25 LLM | `test_ac_21_*` 〜 `test_ac_25_*` | Pass | OK |
| AC-26〜30 監査 | `test_ac_26_*` 〜 `test_ac_30_*` | Pass (AC-30 はスキーマ契約のみ) | **AUD-C-3 (90 日パージ未)** |
| AC-31〜38 UI/運用 | `test_ac_31_*` 〜 `test_ac_38_*` | Pass | OK |
| 要件 §10 #17 (Wiki grep) | (未実装) | **未実行** | **AUD-C-2 (CI grep 未)** |

**集計**: 38 AC のうち 37 Pass + 1 Skip。要件 §10 #17 + AC-30 関連の 2 件が実機能未実装。

---

## 本番昇格条件 (Critical 是正後の追加要求)

1. **AUD-C-1 TOTP DPAPI 結線**: T21 中に実装着手、T22 デプロイ前に既存 secret 一括 wrap マイグレーション完了。
2. **AUD-C-2 NFR-S-25 CI grep**: T21 中に `scripts/audit_wiki_grep.py` + CI job 追加、T22 デプロイ前に Wiki 生成物で違反 0 を確認。
3. **AUD-C-3 audit_log 90 日パージ**: T21 中に `tools/audit_purge.py` + Scheduled Task 設定、T22 デプロイ前に dry-run 検証。
4. **AUD-MA-1〜4**: T22 デプロイ前にいずれも対応。AUD-MA-3 は AD 統合環境テスト含む。
5. **NFR-P-01 / NFR-P-04 / NFR-O-06 本番ロードテスト**: T21 NFR-O-05 で必須実施、SLA 達成を本番昇格条件とする。
6. **本番昇格 sign-off**: 監査担当 + アーキテクト + プロジェクトオーナーの 3 名連署 (T22 着手前)。
7. **第三者独立監査**: 上記利益相反開示に伴い、T22 本番デプロイ前に **本監査担当とは別主体** の監査担当 (独立 agent / 外部レビュアー) による再監査を実施し、AUD-C-1〜3 + AUD-MA-1〜4 の是正状況を独立に確認する。SOC 2 / ISMS の Auditor Independence 要件を満たす根拠とする。

---

## 後続監査 (T21 / T22) で再確認すべき項目

1. **T21 NFR-O-05 再校正完了時**:
   - 本番 gold-set で nDCG@20 / F1 / alias_recall ≥ 0.9 達成を再確認 (AUD-C 是正の機能後退がないか)。
   - NFR-P-01 検索 600ms / NFR-P-04 ACL L1 命中率の本番ロードテスト結果。
   - AC-46d step-up TTL 超過ネガティブ E2E が `FakeClock` 拡張で Pass すること。
2. **T22 本番デプロイ前 (再監査必須)**:
   - AUD-C-1 / C-2 / C-3 全件是正の証跡 (PR / テスト / runbook)。
   - AUD-MA-1 / 2 / 3 / 4 の対応 PR レビュー。
   - NFR-S-02 L1 (WFP) 設定を本番マシンで実機検証 (runbook §4 故意の不一致テスト含む)。
   - DPAPI 鍵失効シナリオの restore リハーサル (ADR-012 完全再構築手順)。
   - 監査担当 role 分離 (`audit_viewer`) 実装 PR レビュー。
3. **T22 デプロイ後 30 日**:
   - 実 NTFS 操作で AC-18 「権限剥奪 5 分以内反映」を実機検証。
   - anchor sync 月次成功率 ≥ 99 %。
   - audit_log hash chain 連続性日次 verify 結果。

---

## 監査担当承認サイン (代理)

- **推奨**: **条件付き承認 (Pass with conditions)**
- **条件**:
  1. AUD-C-1 / AUD-C-2 / AUD-C-3 (Critical 3 件) の **完全是正** を T22 本番デプロイ前までに完了し、本監査担当の再承認を得ること。
  2. AUD-MA-1〜4 (Major 4 件) を T22 本番デプロイ前に対応すること。
  3. T21 NFR-O-05 で本番ロードテスト (NFR-P-01 / P-04 / O-06) を実施し、SLA 達成を確認すること。
  4. T22 本番デプロイ作業手順書 (DR / 切戻し / anchor sync / DPAPI 鍵失効) を整備し、机上演習 1 回完了。
- **次回監査**: T22 本番デプロイ前 (Critical 是正後再確認)、および本番デプロイ後 30 日。
- **署名 (代理)**: security-engineer サブエージェント (Claude Opus 4.7) on behalf of 監査担当
- **承認日**: 2026-05-15


---

## 第三者独立監査担当アサイン (R2 Round 2 追記、2026-05-15)

R2-N-2 / Round 2 DR で「第三者独立監査担当の具体的アサイン提案」が必須となったため、
以下のとおり監査担当を確定する。

### 推奨アサイン

| 項目 | 内容 |
|---|---|
| **第一候補** | 社内 CISO 直轄 情報セキュリティ室 (ISMS 監査 lead) |
| **第二候補** | 外部監査法人 (CISA 資格保有 IT 監査者、独立性最高) |
| **第三候補** | バグバウンティプログラム (限定スコープ、TOTP/DPAPI + audit chain) |

第一候補を推奨。**社内別部署であり利益相反低**、且つコスト/タイミングが管理しやすい。

### 監査範囲

- **対象**: 本書 (29_audit_review_t20.md) + 本番昇格 checklist 全項目 + Round 2 修正 (32_*, 35_*)
- **AUD-C-1 / C-2 / C-3 是正確認**: コードレビュー + テスト実行 + ペネトレーションテスト初動
- **R2-C-1 / C-2 / M-1 / M-2 是正確認**: 本番昇格条件 (R2 DR §「本番昇格条件」)
- **監査ログ閲覧テスト**: `audit_viewer` ロール (T22 実装) で 50 件サンプル抜き打ち
- **DPAPI 鍵失効机上演習** (BLK-2 runbook §5) のオブザーバ参加

### 監査期限

| マイルストン | 期限 |
|---|---|
| 監査担当アカウント作成 (audit_viewer 付与) | T22 デプロイ 3 週間前 (2026-06-08 目安) |
| 監査開始 | T22 デプロイ 2 週間前 (2026-06-15 目安) |
| 監査完了 + サインオフ | T22 デプロイ 1 週間前 (2026-06-22 目安) |

### 監査範囲外 (利益相反回避)

- 実装作業全般 (本担当はレビュアー、コード変更は backend-dev / security-ops のみ)
- T19 axe-core / T20 監査機構の **設計判断** (既に security-engineer agent が関与しているため、
  実装監査のみ独立担当が実施)

### サインオフ書面

監査完了後、`doc/output/35_third_party_audit_signoff.md` (T22 で起票) に下記を記録:

- 監査担当 ID / 部署
- 監査範囲 (本書 §「監査範囲」のチェックボックス)
- 指摘事項 + 是正完了確認
- 本番デプロイ Go/No-Go 判定

---

*第三者独立監査担当アサイン追記: 2026-05-15 (Round 2 改善対応)*
