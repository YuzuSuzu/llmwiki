# T22 本番デプロイ + 監視 完了報告書

## 1. エグゼクティブ・サマリ

- **実施日**: 2026-05-15
- **対象環境**: Windows 11 ローカル、3 ターゲット (C:\work\stamp / C:\work\onecome / E:\漫画)
- **自動化可能タスク完了**: 4/4 (T22-A 実機 scan / T22-B audit_viewer role / T22-C mkdocs build / T22-D NFR-P-04 再校正)
- **本番昇格判定**: **本承認** (T22-D で 1000 SID 100% 達成、Wilcoxon SciPy 一致全 pass)
- **残作業**: 5 件 (人手対応必須、別記)

## 2. T22-A 実機 scan + Wiki 生成

### 設定変更
- `config/default.yaml` の `target_roots` を 3 環境に書き換え
- `alembic.ini` の日本語コメントを英訳 (cp932 デコード問題回避)

### バッチ実行結果

| Phase | コマンド | 結果 |
|------|----------|------|
| DB upgrade | `alembic upgrade head` | `0001_initial_schema` → `0002_audit_action_calibrate_quality` |
| scan | `feature-locator scan -c config/default.yaml` | added=393 / errors=1 / roots=3 |
| convert | `feature-locator convert -c config/default.yaml` | converted=423 / failed=0 |
| index | `feature-locator index -c config/default.yaml` | files_with_body=0 (extractor が converted を直接読込) |
| extract | `feature-locator extract -c config/default.yaml` | **features=260 / mentions=600** / errors=0 |
| similarity | `feature-locator similarity -c config/default.yaml` | groups=25 / cooccurrence=2,665 / similar=3,531 |
| update-wiki | `feature-locator update-wiki -c config/default.yaml` | **features_rendered=260** / folders=126 / indexes=3 |

### 抽出された機能名サンプル (stamp プロジェクト)
- CatalogAPI / Junko-API / FastAPI / OpenAPI
- ブラシ機能 / 透過処理 / モード切替 / エラー処理 / 将来要件

→ Read-Only 巡回 + ACL 同期 + Markdown 変換 + 機能抽出 + 類似機能算出 + Wiki 生成の **全パイプラインが本番想定データで動作確認**。

### `daily` コマンドは未実装
- `feature-locator daily` は `NotImplementedError` (Phase 1〜5 完了後実装予定)
- 暫定で個別コマンドを順次実行 (上記)
- 実装は **T23 残作業** へ移譲

### `search-feature` CLI は未実装
- Web API 経由 (`POST /search-feature`) で動作
- CLI 実装は Phase 6 引継ぎ

## 3. T22-B audit_viewer role

- **新規 alembic migration**: `0003_add_audit_viewer_role`
- **新規 UserRole**: `AUDIT_VIEWER` (admin / general に加えて 3 つ目)
- **権限**: audit_log 閲覧のみ可、users/ACL 変更 403 Forbidden
- **依存関数**: `require_audit_role` (admin OR audit_viewer)
- **CLI**: `user-add --role {admin,general,audit_viewer}`
- **テスト**: 10 ケース、pytest 638 passed (既存 628 → +10、無破壊)
- **T20 監査要求解消**: 第三者監査担当が admin 権限なしで監査ログ閲覧可能

詳細: `doc/output/49_t22_audit_viewer_impl.md`

## 4. T22-C mkdocs build + 撮影手順書

- **mkdocs 1.6.1 / mkdocs-material 9.7.6** インストール
- **mkdocs.yml** 新規 (site_name / nav 9 エントリ / theme material / language ja)
- **build --strict**: **warnings 0 / errors 0** (0.48s)
- **リンク切れ修正**: 18 件 → 全件解消 (slugify Unicode 対応 + 1 箇所明示 anchor)
- **撮影手順書**: `doc/runbooks/t22_screenshot_capture.md` (8 枚、解像度 1280×800、PNG 300KB 以下、機能名マスキング基準)

詳細: `doc/output/51_t22_mkdocs_build.md`

## 5. T22-D NFR-P-04 1000 SID 実機計測

### A. NFR-P-04 1000 SID (L1_MAX_SIDS=500)
- 3 連続実行: **overall_hit_rate = 1.000 / 1.000 / 1.000** (CV=0)
- assertion を `>= 0.85` 暫定 → **`>= 0.95` strict 化** (NFR_P_04_HIT_RATE_MIN)
- L1_MAX_SIDS=500 推奨値を最終確定

### B. Wilcoxon tie correction (SciPy 一致)
- SciPy 1.17.1 install (scipy>=1.13,<2.0 を [dev] に追加)
- n=15 タイ多数ケースで scratch p = SciPy p (**絶対差 2.7e-17**, atol=0.01 を 14 桁クリア)
- 全 5 SciPy 比較テスト pass (前回 SKIP → 全 pass)

### C. heavy/medium 再現性
- medium Run1/Run2: p95=4.93/4.87 ms (**ラン間 CV=0.87%**)
- heavy (10k file, 10k req): p95=14.44 ms (**NFR-P-01 600ms 上限の 2.41% / 余裕 97.59%**)

### 最終判定 (`36_nfr_calibration_report.md` 更新済)
- **本承認** (条件 #1 NFR-P-04 達成、条件 #2/#3 は本番運用 6 ヶ月内継続改善)

詳細: `doc/output/50_t22_nfr_recalibration.md`

## 6. テスト最終結果

- **pytest**: 638 passed, 11 skipped (T21 完了時 623 → +15、無破壊)
- **ruff**: 新規ファイル 0 警告
- **mypy**: 51 errors (既存ベースライン、新規 0)
- **import-linter**: **7 contracts kept / 0 broken**

## 7. 残作業 (人手対応必須)

| # | 項目 | 担当 | 期限 |
|---|------|------|------|
| 1 | 実スクリーンショット撮影 8 枚 (撮影手順書あり) | 社内 IT | T22 翌週 |
| 2 | NVDA / VoiceOver スクリーンリーダ実機検証 | a11y 担当 | T22 翌週 |
| 3 | DPAPI 鍵失効リハーサル 1 回 (runbook あり) | 社内 IT | T22+1 月 |
| 4 | CI failure 通知 secret 設定 (Slack/GitHub) | DevOps | T22+1 週 |
| 5 | 第三者独立監査 (社内 CISO 室 or 外部監査法人) | CISO 室 | T22-2 週 |
| 6 | **Pre-flight Runbook (`doc/runbooks/preflight_checks.md`) を運用フローに組み込む** (T24-E 追加) | DevOps + デプロイ担当 | 即時 |
| 7 | **ACL 同期 Runbook (`doc/runbooks/acl_sync.md`) を deploy script に組み込む** (T24-F 追加、Issue #3 対応) | DevOps + デプロイ担当 | 即時 |
| 8 | **pywin32 セットアップ Runbook (`doc/runbooks/pywin32_setup.md`) を本番ホスト構築 SOP に組み込む** (T24-G 追加、Issue #4) | DevOps + 社内 IT | 即時 |

## 7a. Errata: Issue #1 (T24-C で発覚した migration 適用漏れ)

> **追記日**: 2026-05-17 (T24-E)
> **発見契機**: `doc/output/53_t24c_serve_verification.md` §5 Issue #1

### 7a.1 事象

T22 本番デプロイ後の `feature-locator user-list` 実行で `sqlite3.OperationalError: no such column: role` が発生した。原因は **`state/index.db` の alembic revision が `0002_audit_action_calibrate_quality` 止まり** で、`0003_add_audit_viewer_role` が未適用だったため。

### 7a.2 本報告書 §2 との不整合

本報告書 §2 「バッチ実行結果」表では DB upgrade を `0001_initial_schema → 0002_audit_action_calibrate_quality` と記載していたが、これは **T22-A 実機 scan を実施した時点のスナップショット** であり、T22-B (audit_viewer migration `0003` 追加) との時系列を取り違えて「適用済」と読める表現になっていた。実態としては T22-B で migration ファイルを追加した後、本番 DB に対する `alembic upgrade head` が再実行されていなかった。

### 7a.3 是正措置 (T24-E で実施済)

1. **新規 Runbook 起票**: `doc/runbooks/preflight_checks.md` を作成。`alembic upgrade head` を **本番デプロイの Pre-flight 必須 Step 1** として明文化。`alembic current` による二重検証 (Step 2) と `user-list` によるスモーク (Step 7) を gate 化。
2. **既存 Runbook 補強**: `doc/runbooks/t22_nfr_handoff.md` §7 サインオフ前チェックリスト先頭に Pre-flight 参照を追加。
3. **本報告書補強**: 本 §7a を errata として追加し、§7 残作業に「Pre-flight Runbook を運用フローに組み込む」を追記。

### 7a.4 同様の事故を防ぐための恒久対策

- デプロイ自動化スクリプト (CI/CD) に `alembic upgrade head` + `alembic current` の連続実行を **必須ジョブ** として追加 (将来の T25 以降スコープ)。
- 本報告書のような「適用済」表現を使う場合は **revision ID + 確認コマンドの出力スナップショット** を必ず併記する規約を T25 以降の deployment report テンプレートに反映する。

## 7b. Errata: Issue #3 (T24-C で発覚した ACL 同期未実施 → 検索 0 件)

> **追記日**: 2026-05-17 (T24-F)
> **発見契機**: `doc/output/53_t24c_serve_verification.md` §5 Issue #3

### 7b.1 事象

T22-A 本番 scan + extract 完了後、`feature-locator serve` 経由の Web UI / API で **全クエリが 0 件** を返した。同条件で `SearchService` を直接呼ぶと正常に 1〜N 件 hit するため、検索エンジン (FTS5 + ranker) 自体は問題なし。原因は `file_acls` / `feature_acls` テーブルが **0 件のまま** で、`AclQueryService.get_visible_file_ids` が空集合を返し、ACL middleware が `visible_file_ids=set()` を SearchService に渡していた点。

### 7b.2 本報告書 §2 との不整合

本報告書 §2 「バッチ実行結果」表は `scan → convert → index → extract → similarity → update-wiki` を列挙しているが、**`feature-locator acl-sync` 相当の手順が含まれていない**。実装上 `daily` コマンドの `DAILY_PHASES` にも `acl-sync` は含まれない (`src/feature_locator/cli.py:31-38`)。そのため T22-A の実機 scan 後、`file_acls` テーブルは **NTFS から push されないまま** 空の状態でサービス起動に至った。

### 7b.3 是正措置 (T24-F で実施済)

1. **新規 Runbook 起票**: `doc/runbooks/acl_sync.md` を作成。Hybrid 同期 (push on scan + pull verify) の概要、`acl-sync` / `acl-verify` / `acl-drift` の使用法、本番デプロイ後の必須実行ステップ、トラブルシュート (fail_mode 切替の判断基準を含む)、`scripts/check_acl_synced.py` による自動検証を集約。
2. **既存 Runbook 補強**: `doc/runbooks/preflight_checks.md` Step 5 に `acl_sync.md` への参照を追加し、`scripts/check_acl_synced.py` を Gate 化。
3. **検証用スクリプト追加**: `scripts/check_acl_synced.py` を新規作成 (Read-Only、PASS=0 / FAIL=1)。Pre-flight および CI に組込可能。
4. **本報告書補強**: 本 §7b を errata として追加し、§7 残作業 #7 に「ACL 同期 Runbook を deploy script に組み込む」を追記。

### 7b.4 同様の事故を防ぐための恒久対策 (本 Runbook スコープ外)

- `DAILY_PHASES` に `acl-sync` を追加する (`acl_sync.md` §9 AS-1)。または `ScannerService` 内部で `AclSyncRunner.run_full_sync()` を呼ぶ統合実装に変更する。
- `acl.fail_mode` 設定を `Config` クラスに取り込み、実装で実際に分岐させる (`acl_sync.md` §9 AS-2)。現状は YAML に書かれているが実装で参照されていない (Fail Closed はハードコード)。
- 「`file_acls` が完全に空」と「権限的に空」を実装で区別し、空の場合は警告ログ + メトリクス計上する (`acl_sync.md` §9 AS-5)。

## 7c. Errata: Issue #4 (T24-C で発覚した pywin32 未インストール)

> **追記日**: 2026-05-17 (T24-G)
> **発見契機**: `doc/output/53_t24c_serve_verification.md` §5 Issue #4

### 7c.1 事象

T24-C 検証ホストの venv で `pywin32 (win32crypt) not available; DpapiCredentialProvider disabled` 警告が発生。`FL_ENV` 未設定で起動したため本検証は通過したが、本番起動 (`FL_ENV=production`) 時は `_require_production_dpapi()` が `RuntimeError: FL_ENV=production requires pywin32 (win32crypt) to be installed; ...` を送出し uvicorn が立ち上がらない。pywin32 が無いと DPAPI による TOTP secret 保護のみならず、`NtfsAclProvider` (NTFS ACL 取得) / `LookupAccountSidResolver` (SID 解決) も不動作となるため、本番運用上の前提を満たさない。

### 7c.2 本報告書 §2 / §7 との不整合

本報告書 §2 の T22-A バッチ実行結果表 (alembic upgrade / scan / extract 等) は **pywin32 が前提として導入済の Windows 11 ローカル** で計測されたものだが、`pywin32` の導入手順は本報告書および §7 残作業の表にも明示されていなかった。pyproject.toml には `[project.optional-dependencies] windows = ["pywin32>=306; sys_platform == 'win32'"]` として依存定義済 (T16 以来) だが、本番ホストで `pip install -e ".[windows]"` を実行する手順が runbook 化されていなかった。

### 7c.3 是正措置 (T24-G で実施済)

1. **新規 Runbook 起票**: `doc/runbooks/pywin32_setup.md` を作成。インストール / post-install / 検証 / DPAPI ラウンドトリップ / トラブルシュート (post-install 非管理者 / conda 衝突 / venv-global 混在 / Python マイナーアップグレード / Defender 隔離) / production guard との関係を集約。
2. **既存 Runbook 補強**: `doc/runbooks/preflight_checks.md` Step 3 に `win32security` / `ntsecuritycon` の import 確認、および `DpapiCredentialProvider.protect/unprotect` ラウンドトリップ確認 (Step 3b) を追加。printable チェックリストも 3a/3b に分離。
3. **本報告書補強**: 本 §7c を errata として追加。

### 7c.4 同様の事故を防ぐための恒久対策

- 本番ホスト構築 SOP に `pip install -e ".[windows]"` + `pywin32_postinstall.py -install` (管理者 PowerShell) を **必須 Step** として組み込む。
- CI (`.github/workflows/ci.yml`) は既に `pip install -e ".[dev,windows]"` を採用済 (Windows runner)。CI 緑は本番ホストでの pywin32 動作の必要条件 (十分条件ではない、Defender / SID 等の環境差は残る)。
- pyproject.toml の依存定義は **現状の `[windows]` extras のまま維持**。main 依存に昇格しないのは、Linux CI (a11y-axe / tailwind-build / wiki-visibility-check) で `sys_platform == 'win32'` マーカーが効くものの、誤って `pip install -e .` のみで本番 install されたケースを検出可能にする (本番では `.[windows]` を **明示** することが運用上の gate 兼用) ため。

## 8. 将来課題 (T22 範囲外)

- `feature-locator daily` CLI 実装 (現在 NotImplementedError)
- `feature-locator search-feature` CLI 実装 (Phase 6 移譲済)
- mypy 既存 51 errors の整理 (8〜12 人日、評価書 `33_*.md`)
- gold-set 50 件への拡充 (6 ヶ月以内)
- LLM ストリーミング応答 / 複数モデルフェイルオーバ
- 動画チュートリアル / 多言語化 (英・中)

## 9. 関連成果物

- レポート: `doc/output/49〜52_*.md` (4 ファイル)
- ランブック: `doc/runbooks/t22_screenshot_capture.md`
- 設定: `config/default.yaml` (target_roots), `alembic.ini` (英訳), `mkdocs.yml` (新規)
- 実装: `src/feature_locator/db/migrations/versions/20260515_0003_add_audit_viewer_role.py`
- テスト: `tests/unit/auth/test_audit_viewer_role.py`
- 実機データ: `state/index.db` (260 features), `state/wiki/` (260 markdown), `state/raw/converted/` (423 md)
