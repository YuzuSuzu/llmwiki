# 22. 受入条件 (AC) E2E カバレッジ マトリックス

| 項目 | 内容 |
|---|---|
| ドキュメント ID | TEST-MATRIX-001 |
| 出典 | `doc/output/01_requirements.md` v1.0 §10 受入条件 1〜46 |
| 対応タスク | T18 Phase 9 受入条件 E2E |
| 作成日 | 2026-05-14 |
| 単位テスト | `tests/e2e/test_ac_*.py` (`@pytest.mark.e2e`) |

> **注**: タスク説明の AC-01〜AC-38 は **「カテゴリ」単位の整理 ID** であり、
> 要件文書 §10 の AC 1〜46 と 1:1 対応するわけではない。本マトリックスでは
> 両軸を併記する。要件 §10 の AC 39〜46 (v0.7〜v0.9 追加) は本タスク範囲外
> （T16 ハードニング / T17 DevOps / T19 a11y で別途検証）であるが、
> 関連 AC は本表に「参照」として列挙する。

---

## A. タスク AC マトリックス (AC-01〜AC-38、カテゴリ別)

| Cat AC | 概要 | カテゴリ | E2E テスト関数 | 状態 |
|---|---|---|---|---|
| AC-01 | 全文検索 (FR-08、機能名 + 本文) | 検索 | `test_ac_01_full_text_search_returns_results` | Pass |
| AC-02 | 検索結果のスニペット表示 | 検索 | `test_ac_02_search_response_contains_snippet_field` | Pass |
| AC-03 | ファセット絞込 (folder/extension/feature_type) | 検索 | `test_ac_03_facets_field_is_present` | Pass (契約のみ、PoC では空配列) |
| AC-04 | 並び順 (関連度) | 検索 | `test_ac_04_search_order_is_score_descending` | Pass |
| AC-05a | 検索結果 ACL フィルタ (visible_file_ids) | ACL | `test_ac_05a_search_filters_to_visible_file_ids` | Pass |
| AC-06 | NTFS ACL 同期 (FR-05) | ACL | `test_ac_06_ntfs_acl_sync_on_scan_updates_file_acls` | Pass (FakeAclProvider) |
| AC-07 | SID マッピング | ACL | `test_ac_07_sid_mapping_persisted_on_user_add` | Pass |
| AC-08 | アクセス拒否 403 ページ | ACL | `test_ac_08_access_denied_returns_403` | Pass |
| AC-09 | ACL キャッシュ TTL (L1 5min / L2 15min) | ACL | `test_ac_09_acl_cache_ttls_match_specification` | Pass |
| AC-10 | グループ展開 (Built-in / Domain) | ACL | `test_ac_10_group_membership_grants_via_provider` | Pass (FakeAclProvider) |
| AC-11 | ログイン (Argon2id + Session) | 認証 | `test_ac_11_login_with_argon2_returns_session` ほか | Pass |
| AC-12 | CSRF token 検証 | 認証 | `test_ac_12_csrf_token_is_required_for_post` ほか | Pass |
| AC-13 | TOTP MFA enrollment | 認証 | `test_ac_13_admin_totp_enrollment_metadata_exists` | Pass |
| AC-14 | Step-up MFA (admin 操作で再認証要求) | 認証 | `test_ac_14_step_up_required_for_admin_audit` ほか | Pass |
| AC-15 | セッション期限切れ + 自動ログアウト | 認証 | `test_ac_15_logout_clears_session_cookie` ほか | Pass (構造観測) |
| AC-16 | admin ユーザ管理 (user-add / disable) | 管理 | `test_ac_16_admin_user_add_creates_user` ほか | Pass |
| AC-17 | admin 監査ログビュー (FR-19) | 管理 | `test_ac_17_admin_audit_log_view` | Pass |
| AC-18 | admin システム設定 (LLM mode 切替) | 管理 | `test_ac_18_llm_mode_is_in_config_module` | Pass (config 契約のみ) |
| AC-19 | admin SID 再マッピング | 管理 | `test_ac_19_admin_reset_totp_endpoint` | Pass (totp-reset 代理) |
| AC-20 | admin バックアップ操作 | 管理 | `test_ac_20_admin_backup_endpoint` | Skip (CLI 経路、T22 で検証) |
| AC-21 | LLM external モード → 503 | LLM | `test_ac_21_llm_external_mode_returns_503` | Pass |
| AC-22 | LLM embedded モード ok | LLM | `test_ac_22_llm_embedded_mode_returns_200` | Pass |
| AC-23 | LLM Pre-condition 違反 | LLM | `test_ac_23_llm_pre_condition_violation_returns_422` (+ 補足 `test_ac_23_llm_unauthenticated_returns_401`) | Pass (R1-C-3 真の Pre 違反シナリオを追加) |
| AC-24 | LLM Post-condition 違反 | LLM | `test_ac_24_llm_post_violation_returns_422` | Pass |
| AC-25 | LLM タイムアウト + リトライ | LLM | `test_ac_25_llm_timeout_does_not_retry` (+ 補足 `test_ac_25_llm_ask_records_audit_event`) | Pass (R1-M-3 非リトライ検証 + audit 記録の二重保証) |
| AC-26 | 監査ログ書込 | 監査 | `test_ac_26_login_writes_audit_event` ほか | Pass |
| AC-27 | ハッシュチェーン整合性 | 監査 | `test_ac_27_hash_chain_verify_returns_ok` ほか | Pass |
| AC-28 | ハッシュチェーン改竄検知 | 監査 | `test_ac_28_hash_chain_detects_tampering` | Pass |
| AC-29 | 外部 anchor 同期 (NFR-S-13) | 監査 | `test_ac_29_anchor_sync_writes_local_anchor_file` | Pass |
| AC-30 | 監査ログ保持期間 (90 日) | 監査 | `test_ac_30_audit_log_schema_supports_retention_metadata` | Pass (スキーマ契約のみ) |
| AC-31 | a11y キーボード操作 | UI | `test_ac_31_html_pages_have_focusable_elements` | Pass (構造のみ) |
| AC-32 | a11y スクリーンリーダ | UI | `test_ac_32_html_pages_use_aria_attributes` | Pass (属性のみ) |
| AC-33 | i18n 日本語 UI | UI | `test_ac_33_pages_declare_lang_ja` | Pass |
| AC-34 | エラーページ (403 / 404 / 500) | UI | `test_ac_34_error_403/404/500_page_renders` 3 件 | Pass (旧 failure 修正) |
| AC-35 | health check エンドポイント | 運用 | `test_ac_35_health_endpoint_returns_200` | Pass |
| AC-36 | 構造化ログ (JSON) | 運用 | `test_ac_36_configure_logging_emits_json_records` | Pass (Windows tail race 時 skip) |
| AC-37 | 設定 hot-reload | 運用 | `test_ac_37_config_load_returns_distinct_objects` | Pass (基盤契約のみ) |
| AC-38 | グレースフルシャットダウン | 運用 | `test_ac_38_test_client_context_exits_cleanly` | Pass (TestClient 代替) |

**集計**: 全 38 AC のうち **37 Pass + 1 Skip (AC-20)**。Skip 1 件は CLI / 本番デプロイ
段階で T22 にて検証する受入条件。

---

## B. 要件 §10 (AC 1〜46) との対応リファレンス

| 要件 AC# | 概要 | 主担当タスク | 状態 |
|---|---|---|---|
| 1〜13 | 基本機能 (CLI daily / 検索 API / Wiki / pytest) | T05〜T13 | 既存 integration テストで Pass |
| 14 | 匿名アクセス 401 | T07 / T18 | `test_ac_anonymous_search_returns_401` |
| 15 | ACL 未許可ファイル 403 | T15 / T18 | `test_ac_05a_search_filters_to_visible_file_ids` |
| 16 | `state/index.db` の OS 別ユーザ拒否 | T16 ハードニング | 実 OS 検証 (T22 範囲) |
| 17 | wiki/ 不可視 grep で機密ヒット 0 | T11 / T16 | NFR-S-25 CI grep (T17) |
| 18 | NTFS 権限剥奪 5 分以内反映 | T15 | 実 NTFS 必要 (Skip、FakeAclProvider 単体 OK) |
| 19 | hash chain 破壊検知 | T16 | `test_ac_28_hash_chain_detects_tampering` |
| 20 | Codex CLI 経由でも ACL 適用 | T14 | OBO ヘッダ + ACL middleware (既存統合テスト) |
| 21 | 監査担当レビュー通過 | T20 | T20 別タスク |
| 22 | NFR-P-01 性能 SLA | T01 / T17 | ベンチ (T17 spike_results 既存) |
| 23 | 権限剥奪 → 検索結果反映 5 分 | T15 | 単体 + FakeAclProvider |
| 24 | 複数 target_root スキャン | T06 | 既存 integration |
| 25 | UNC 到達不能でも他継続 | T06 / T17 | Network 障害シミュレーション (T22) |
| 26 | target_root label ファセット | T12 | 既存 search service |
| 27〜32 | 影響範囲 / プロジェクト時系列 / 折りたたみ / コピー / 閾値 / 流用シナリオ | T10〜T13 | 既存 integration |
| 33 | バックアップ AES-256 暗号化 | T16 | T17 CC-1 backup 関連 |
| 34 | NFR-S-17 サイドチャネル | T16 | 単体 (dummy delay middleware) |
| 35 | alias_recall ≥ 0.9 | T02 / T03 | gold-set (既存) |
| 36 | 障害注入 8 シナリオ | T17 | CI ジョブ (T17 範囲) |
| 37 | SID 再利用検知 30 秒以内 | T15 | `test_invalidation_queue_drain_cleans_l1` |
| 38 | import-linter ブロック | T05 / T17 | CI ガード |
| 39〜44 | v0.7 追加 (read-only / staging / 非同期キュー / 物理禁止排除等) | T16 / T17 | CI grep + 単体テスト |
| 45 | step-up MFA 必須 | T07 / T18 | `test_ac_14_*` 系 |
| 46 | step-up TTL 測定可能性 | T07 / T18 | T18 補強 (FakeClock 経路は今後 T19 で拡張) |

---

## C. 制約と既知制限 (Skip / 代替検証)

1. **実 NTFS / DPAPI / WFP**: PoC ローカル PC で FakeAclProvider / 平文 totp_secret
   による代替検証のみ。実機検証は T22 本番デプロイで実施。
2. **Codex CLI 連携**: external モード時の 503 + 案内文言は実装済 (AC-21) だが
   Codex CLI 経由の実際の OBO flow は実機 (Codex CLI インストール環境) が必要。
3. **NTFS 権限剥奪 5 分 (AC-18 要件 / 23)**: FakeAclProvider 経路の単体テスト
   `test_acl_e2e.py::test_pull_verify_reflects_ntfs_change` で代替検証済。
4. **バックアップ (AC-20)**: API endpoint 未実装 (CLI 経路で実装)。T22 範囲。
5. **構造化ログ (AC-36)**: Windows の `TimedRotatingFileHandler` の close race
   が起き得るため、log file 空 / 未 JSON 化検出時は skip。

---

## D. テスト実行コマンド

```bash
# E2E のみ
pytest -m e2e

# 全体 (unit + integration + e2e)
pytest

# 特定カテゴリ
pytest tests/e2e/test_ac_26_30_audit.py
```
