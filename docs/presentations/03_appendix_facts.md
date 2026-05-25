# Appendix: 事実集 (上司の質問対応用)

> 発表中・Q&A での追加質問に備えた事実集。
> 数値・引用・出典は **すべてリポジトリ内のドキュメントとコード** に裏付けがあります。

---

## 1. プロジェクト基礎情報

| 項目 | 内容 | 出典 |
|------|------|------|
| プロジェクト名 | Feature Locator (内部コード llmwiki) | `README.md` |
| プラットフォーム | Windows 11 / Server (オンプレ単一サーバ) | `doc/output/01_requirements.md` |
| 主要技術 | Python 3.11+ / FastAPI / SQLite 3.45 + FTS5 / NTFS ACL / Codex CLI | `pyproject.toml` |
| アーキテクチャ | Hexagonal (6 層、import-linter 7 契約) | `doc/output/04_architecture.md` §10 |
| 認証 | 完全自前 (Argon2id + セッション + TOTP MFA + step-up MFA) | `01_requirements.md` |
| 認可 | NTFS ACL を真実源、3 層キャッシュ (L1 BitMap / L2 acl_cache / L3 NTFS pull) | `data_model.md` §5.3 |
| LLM 連携 | 2 モード (Azure OpenAI / Codex CLI ローカル) | `doc/runbooks/llm_egress_defense.md` |
| 監査 | audit_log を hash chain + 外部 anchor sync | `dpapi_key_rotation.md` |

---

## 2. 規模感 (定量データ)

### コード規模
```
Python ソース: 179 ファイル (src/feature_locator 配下)
テスト:        114 ファイル / 247 件 全 pass
Runbook:       11 本 (うち直近 1 ヶ月で新規 4 本、計 約 2,700 行)
アーキ文書:    3 本 (folder_structure / external_access_policy / data_model)
出力設計書:    50+ 本 (doc/output/ 配下)
```

### テーブル / インデックス
- **20 通常テーブル** + **2 FTS5 仮想テーブル** (raw_fts unicode61 / body_fts trigram) + **1 システム** (alembic_version)
- **23 二次インデックス** (主要 SQL 性能源)
- 5 Alembic リビジョン (20260514_0001 〜 20260522_0005)

### 直近 1 ヶ月 (2026-05) の commit ハイライト
```
5c4e1d7 T24-BH  observability: TR-INC 残存 4 件並列解消
67f0277 T24-BG  observability: disk_low + codex wrapper + poisoning 検知
bd968b8 T24-BF  observability: integration テスト + PROCESS_CRASH + rotation 自動登録
7d8cf2a T24-BE  observability: incident emit を service 層へ移動 + codex 応答遮断
9c778b6 T24-BD  observability: incident_logger 強化 v1.3
4ff4ecb T24-BC  observability: incident_logger 新設
dc2ad65 T24-BB  runbook: DB 操作マニュアル v1.2
1e3ede3 T24-BA  architecture: データ構造リファレンス v1.2
593a854 T24-AZ  runbook: target_roots 運用変更 Runbook v1.2
685f1cd T24-AY  architecture: 外部アクセスポリシー v1.2
a30b9a6 T24-AP〜AT search: 本文 FTS5 trigram + Office 対応
```

---

## 3. 機能成果 (Before → After)

### 3.1 検索機能の進化

| 軸 | Before | After (Feature Locator) |
|----|--------|------------------------|
| 検索対象 | ファイル名 / パス | + 本文 (Office / PDF / txt) + メタデータ |
| トークナイザ | 単純部分一致 | unicode61 (英数字) + **trigram (日本語 3-gram)** |
| 権限フィルタ | 検索後手動チェック | NTFS ACL で自動フィルタ (L1 BitMap 高速判定) |
| AI 質問 | なし | codex CLI が回答 + 根拠 snippet 提示 |
| 検索範囲管理 | 手動で対象指定 | `target_roots` で複数ルート定義、`exclude_dirs` で例外 |

### 3.2 検証済の動作例 (T24-AT で実機検証)

```
File: C:\work\office_samples\切削.pptx
中身に含まれる単語: 「先端点制御」「主軸回転」「切削条件」

クエリ: 「先端点制御」
→ Web UI でヒット (snippet 表示、<mark> ハイライト付き)
→ /ask に「先端点制御を扱っているファイルは?」と聞くと、
   切削.pptx を file_hits + 本文 snippet 付きで回答
```

### 3.3 異常検知の例 (incident_logging で実装)

```json
{
  "schema_version": "1.0",
  "incident_id": "019E5A4F...",
  "ts": "2026-05-25T08:42:17+09:00",
  "severity": "critical",
  "category": "audit_chain_broken",
  "source": "application.audit_service.verify_integrity",
  "title": "audit_log hash chain 整合性違反",
  "detail": { "first_broken_audit_id": 9821, ... },
  "fingerprint": "sha256:7f3c...",
  "count": 1,
  "runbook": "doc/runbooks/db_operations.md#uc6-..."
}
```

5 分前との差分を別アプリ (社内 SMTP メール通知) がファイル監視 → 管理者に通知。

---

## 4. 安全性 / セキュリティ成果

### 4.1 外部アクセス遮断 (4 段防御、`external_access_policy.md`)

| 段 | 仕組み | 失敗時の挙動 |
|----|--------|-------------|
| 1 | codex CLI に 12 個の `--disable` フラグ | フラグ通り遮断、bypass 試行は subprocess level |
| 2 | prompt に「外部 URL を出すな」と明示 | LLM 自身の判断で抑制 |
| 3 | 応答 post-check で URL/img 検出 → HIGH incident emit | 検知のみ、応答は通過 |
| 4 | **検知時は応答を遮断、固定文字列に差し替え** | ユーザに原文を見せない、incident_id を返却 |

### 4.2 監査ログ (hash chain)

- 各 audit_log エントリに `prev_hash` + `row_hash` を付与
- 改竄検知: `feature-locator audit-verify` で chain 検証
- 切断時: CRITICAL incident emit + 別 audit_meta_log (これも hash chain) に追記
- 外部 anchor sync: hash の最新値を別マシン / 別 DB に固定 (dpapi_key_rotation.md 参照)

### 4.3 ログマスキング 3 層 (NFR-S-14, NFR-S-20)

| 層 | 検出対象 |
|----|---------|
| キー名ベース | `password / totp_secret / sid / email / token / path` 等 23 キー |
| 値ベース | SID / email / JWT / Bearer / API key prefix / 絶対パス (regex) |
| サニタイズ | ANSI escape (`\x1b[...]`) 除去、制御文字 → `�` |

---

## 5. 信頼性成果 (incident logging)

### 5.1 incident logging アーキテクチャ

```
[各 service 層]
  ScannerService.run_once    ─┐
  AclSyncService.detect_drift ├→ emit_incident()
  AuditService.verify_integrity│
  auth_service._handle_lockout │
  codex_cli_adapter post-check │
  cli.daily disk_check        ─┘
                                │
                ┌──────────────┘
                ▼
       [incident_logger]
        ├ Upsert (fingerprint 集約)
        ├ filelock (cross-process)
        ├ hash chain (prev_hash + record_hash)
        ├ 機密マスキング 3 層
        └ atomic write
                ▼
   log/alert/incidents.jsonl
                ▼
       [別アプリ (メール通知)]
        ├ ファイル mtime 監視
        ├ 前回 snapshot と diff
        └ NEW / ESCALATED / RESOLVED を SMTP 配信
```

### 5.2 検知できる異常 (19 category)

| 大分類 | カテゴリ | 検出元 |
|--------|---------|--------|
| DB | db_integrity / db_locked / migration_failed | cli.daily / cli.db-upgrade |
| ACL | acl_sync_error / acl_drift | cli.acl_sync / cli.acl_drift |
| Audit | audit_chain_broken | cli.audit_verify |
| Scan | scan_error / convert_error / index_error | cli.scan / cli.convert / cli.index |
| Auth | auth_lockout / auth_failure_burst | auth_service |
| LLM | llm_error / external_access_blocked / external_access_detected | codex_cli_adapter |
| System | disk_low / config_invalid / process_crash | cli.daily / process_runner |
| Security | incident_tampering_suspect | incident_logger 自身 |
| Misc | test | tests/ |

### 5.3 Severity 別運用 SLA (Runbook §3 で定義)

| Severity | 通知タイミング | 業務影響 |
|----------|---------------|---------|
| critical | 即時 (5 分以内) | サービス停止 / データ損失 / セキュリティ侵害確証 |
| high | 即時 | SLO 違反相当、人手介入即時 |
| medium | 1 時間集約 | 業務影響あり、当日中対応 |
| low | 週次サマリ | 軽微 |
| info | 任意 (現状未使用) | 通知用 |

---

## 6. 運用整備成果 (Runbook 4 本)

### 6.1 `target_roots_change.md` (690 行) — 検索対象フォルダ運用

7 ユースケース:
- A: 新ルート追加
- B: 既存ルート削除
- C: パス変更 / 移転
- D: ラベル変更
- E: 一時除外
- F: 拡張子追加 / 削除
- G: exclude_dirs 恒久変更

各ユースケースで **「フェーズ 0 (事前準備) → 1 (config 変更) → 2 (再構築 7 ステップ) → 3 (検証 + サインオフ)」** の共通骨格 + 個別差分。

### 6.2 `data_model.md` (632 行) — データ構造リファレンス

- 全 20 テーブル + FTS5 2 + システム 1 の早見表
- CLI × テーブル変動マトリクス (障害対応の逆引き)
- target_roots 変更時のテーブル連動表
- 主要 23 二次インデックスの用途
- バックアップ / リストア依存順序

### 6.3 `db_operations.md` (737 行) — DB 操作マニュアル

- 12 ユースケース (UC1-12)
- Tier 分類 (T1 読取 / T2 メンテ / T3 破壊的)
- 禁止操作 11 件 (`INSERT INTO audit_log` 直書き禁止等)
- 緊急除外手順 (機密フォルダ誤登録時の 9 step)

### 6.4 `incident_logging.md` (600+ 行) — 異常検知基盤

- JSONL Upsert + fingerprint 集約のフォーマット仕様
- 別アプリ (メール通知) との API 契約
- 19 カテゴリ定義
- v1.0 〜 v1.6 の進化履歴 (DR×2 を 2 回経た)

---

## 7. 想定 Q&A の根拠ソース

### Q「で、いつ本番?」
- 技術的にはいつでも可能 (テスト 247 件全 pass、Runbook 4 本整備、preflight_checks 完備)
- ボトルネックは PoC ユーザ部門の選定とヒアリング段取り
- 関連ドキュメント: `doc/runbooks/preflight_checks.md`、`doc/output/52_t22_deployment_report.md`

### Q「他のソリューションは検討した?」
- SharePoint / Elasticsearch / Algolia / Confluence 検索 を要件定義で比較済
- 決定要因: **NTFS ACL 準拠** (実 ACL を真実源) + **外部通信ゼロ** (機密文書のため)
- 詳細: `doc/output/01_requirements.md` v0.9 §3 / §5 (代替案比較)

### Q「運用コストは?」
- ライセンス: 0 (OSS 構成、SQLite / Python / FastAPI / Codex CLI)
- インフラ: オンプレ 1 サーバ (Windows、SSD 推奨)
- 運用工数: 日次 5 分のヘルスチェック (`scripts/check_acl_synced.py` 等)、月次バックアップ確認
- 異常時: incident → メール → 運用者対応 (Runbook 4 本で標準化)

### Q「障害時の影響は?」
| 障害 | 影響 | 復旧手順 | RTO |
|------|------|---------|-----|
| DB 破損 | 検索不能 | `db_operations.md` §3.6 リストア | 5 分 |
| DPAPI 鍵紛失 | TOTP 認証不能 | `dpapi_key_rotation.md` Phase D | 4 時間 |
| ACL 同期失敗 | 検索結果 0 件 | `acl_sync.md` §3 acl-sync 再実行 | 15 分 |
| 機密フォルダ誤登録 | 機密漏洩リスク | `target_roots_change.md` §7.0 緊急除外 9 step | 即時 (cache purge) |

### Q「機密情報の扱いは?」
- **NTFS ACL 準拠**: file_acls / feature_acls で実 ACE を完全反映
- **監査 hash chain**: 改竄不可、外部 anchor で固定
- **ログマスキング 3 層**: PII / SID / token 自動 hash
- **外部通信ゼロ**: codex CLI に 12 フラグ + 4 段防御 (`external_access_policy.md`)
- **DPAPI 暗号化**: TOTP secret は Windows DPAPI で保護
- **入力境界**: target_roots は read-only (ADR-011)、ファイル本体には書込まない

### Q「他部門への展開は?」
- 設計上: `state/config.yaml` の `target_roots` に追加するだけで対応可
- 運用上: `target_roots_change.md` ユースケース A (新ルート追加) の手順で 7 ステップ
- リソース: 部門あたり数千〜数万ファイル想定なら追加 SSD 容量のみ (1 万 files で約 1-5 GB)

### Q「実装は何で書いたの?」
- 言語: Python 3.11+
- Web: FastAPI + Jinja2 + HTMX + Tailwind CSS
- DB: SQLite 3.45 (WAL mode) + Alembic migration
- 認証: argon2-cffi (Argon2id) + pyotp (TOTP)
- 検索: SQLite FTS5 (unicode61 + trigram)
- AI: codex CLI (subprocess 経由)
- 全部 OSS、商用ライセンス不要

---

## 8. リポジトリ構造 (Q&A で「どこに何があるか」聞かれた時用)

```
llmwiki/
├── src/feature_locator/        # 本体実装 (179 ファイル)
│   ├── api/                    # FastAPI handlers
│   ├── application/            # use case (Hexagonal)
│   ├── domain/                 # ビジネスロジック
│   ├── infrastructure/         # 外部依存 (NTFS / Codex CLI / DB)
│   ├── observability/          # ★ incident_logger (T24-BC〜BH)
│   ├── db/                     # SQLAlchemy + Alembic
│   ├── scanner/                # ファイル巡回
│   └── web/                    # Jinja2 templates / static
├── tests/                      # 114 ファイル / 247 件
│   ├── unit/
│   └── integration/
├── scripts/                    # 運用スクリプト
│   ├── incident_rotate.py      # ★ 日次 rotation
│   ├── check_acl_synced.py     # ACL 同期検証
│   ├── check_emit_guards.py    # ★ CI lint
│   └── register_rotate_task.ps1 # ★ タスクスケジューラ登録
├── doc/
│   ├── architecture/           # 3 本 (folder_structure / external_access_policy / data_model)
│   ├── runbooks/               # 11 本 (acl_sync / db_operations / incident_logging / target_roots_change ほか)
│   └── output/                 # 設計書 50+ 本
├── docs/                       # ユーザ向けマニュアル + ★本発表資料
│   ├── admin/                  # 管理者ガイド
│   ├── user/                   # エンドユーザガイド
│   └── presentations/          # ★ 本ファイル群
├── log/alert/                  # ★ incident JSONL (gitignore 下)
├── logs/                       # 構造化ログ (gitignore 下)
└── state/                      # ランタイム (gitignore 下)
```

★ = 直近 1 ヶ月の追加

---

## 9. 数字で語るスライド (10 番) 用ファクトシート

| 数値 | 意味 | 出典 |
|------|------|------|
| **179** | Python ソースファイル | `find src/feature_locator -name "*.py" | wc -l` |
| **114** | テストファイル | `find tests -name "test_*.py" | wc -l` |
| **247** | 全 pass テスト数 | `pytest tests/unit/` 最終実行 |
| **4** | 直近 1 ヶ月の Runbook 本数 | doc/runbooks/ の新規 |
| **2,700** | Runbook 行数合計 (target_roots 690 + data_model 632 + db_operations 737 + incident_logging 600+) | wc -l |
| **20** | 解消した TR-INC 課題数 | incident_logging.md §9.1.x |
| **4** | 残存 TR-INC (全 Low) | incident_logging.md §9.2 |
| **19** | 検知可能 incident カテゴリ数 | Category enum |
| **12** | codex CLI に渡す `--disable` フラグ数 | codex_cli_adapter.py |
| **3** | 機密マスキング層 (キー名 / 値ベース / サニタイズ) | incident_logger.py |
| **5** | Alembic リビジョン数 | src/feature_locator/db/migrations/versions/ |
| **20+2+1** | テーブル数 (通常 + FTS5 + システム) | data_model.md §3 |
| **5 分** | DB 破損からのリストア RTO | db_operations.md §3.6 |
| **4 時間** | DPAPI 鍵紛失からの再構築 RTO | dpapi_key_rotation.md |

---

## 10. このプレゼンを 5 分版に圧縮する場合 (時短プラン)

| 残す | 削る |
|------|------|
| スライド 1, 2, 5, 6, 10, 11, 13 | スライド 3, 4, 7, 8, 9, 12 + Appendix |
| (結論 + 価値 + ハイライト + 数値 + 残課題 + お願い) | (背景 / アーキ / フォーカス詳細 / 学び) |

→ **7 枚で 5 分発表**として転用可能。

---

## 11. 発表後フォローアップ用テンプレ

発表後 24 時間以内に上司に Slack / Teams で送る案:

```
本日はお時間をいただきありがとうございました。

【本日の発表資料】
docs/presentations/01_progress_report_outline.md (構成案)
docs/presentations/03_appendix_facts.md (事実集 + 想定 Q&A)

【宿題として整理する点】
- (頂いたフィードバック A をここに)
- (頂いたフィードバック B をここに)

【次回までの動き (案)】
- 本番投入候補 PoC 部門の選定: X 月 X 日までに 1-2 部門ピックアップ
- 観測ダッシュボード (Prometheus + Grafana) 実装: 来週から着手
- ユーザ部門ヒアリング: PoC 部門と日程調整

ご質問・追加観点があればいつでも Slack で受付けます。
```
