# 55. T24-G pywin32 Setup Runbook 整備レポート (Issue #4 対応)

- **対象タスク**: T24-G (本番ホストでの pywin32 セットアップ手順を runbook 化、`_require_production_dpapi()` 抵触リスク解消)
- **発生契機**: T24-C 検証で Issue #4 (`pywin32 (win32crypt) not available; DpapiCredentialProvider disabled` 警告) を検出 (`doc/output/53_t24c_serve_verification.md` §5)
- **作業日**: 2026-05-17
- **担当**: technical-writer
- **スコープ**: ドキュメントのみ (コード変更なし、`pyproject.toml` 変更なし)。Issue #3 (ACL 同期) は別エージェント並列実施中で本タスクでは触れていない。

---

## 1. エグゼクティブサマリ

Issue #4 の根本原因は **本番ホストでの pywin32 導入手順が runbook 化されていなかった** こと。pyproject.toml では `[project.optional-dependencies] windows` に `pywin32>=306` が既に定義済 (T16 以来) だったが、これを **本番ホストで明示的に `pip install -e ".[windows]"` する手順** および **post-install (管理者必須)** の手順が、preflight 含め既存 runbook のどこにも詳細記載されていなかった。

本タスクで実施した内容:

1. **新規 Runbook `doc/runbooks/pywin32_setup.md` を起票** (約 230 行)
   - インストール手順 (extras 経由 / 単体導入 / dev/CI/本番の使い分け)
   - 検証コマンド (import 1 行 + DPAPI ラウンドトリップ 1 行)
   - トラブルシュート 5 項目 (post-install 非管理者 / conda 衝突 / venv-global 混在 / Python マイナーアップグレード / Defender 隔離)
   - 開発環境 (Linux / macOS) での skip 条件と自動フォールバック挙動
   - CI 上の Windows runner 設定 (`pip install -e ".[dev,windows]"`) と Linux job (`[dev]` のみ) の対比
   - production guard (`_require_production_dpapi()`) との関係、dev 切替方法
   - printable チェックリスト
2. **既存 Runbook `doc/runbooks/preflight_checks.md` Step 3 を補強**
   - `win32security` / `ntsecuritycon` の import 確認を追加 (DPAPI 単独でなく NTFS ACL も含めて 1 行で確認)
   - DPAPI ラウンドトリップ確認 (Step 3b) を追加
   - printable チェックリストを 3a / 3b に分離
   - 詳細トラブルシュートは pywin32_setup.md に委譲 (重複削減)
3. **`doc/output/52_t22_deployment_report.md` に Issue #4 errata (§7b) を追加**
   - 事象 / 本報告書 §2 との不整合 / 是正措置 / 恒久対策の 4 節構成 (Issue #1 errata §7a と同じテンプレート)
   - §7 残作業表に「pywin32 セットアップ Runbook を本番ホスト構築 SOP に組み込む」を追加

---

## 2. 修正前後の差分要点

### 2.1 既存 runbook の pywin32 記述状況 (修正前)

| ファイル | pywin32 導入手順 | post-install への言及 | DPAPI ラウンドトリップ確認 |
|---|---|---|---|
| `doc/runbooks/preflight_checks.md` | `pip install "pywin32>=306"` 1 行 | あり (1 行) | なし |
| `doc/runbooks/dpapi_key_rotation.md` | なし (復旧手順のみ) | なし | なし |
| `doc/runbooks/t22_nfr_handoff.md` | なし | なし | なし |
| `docs/admin/01_setup.md` | なし (`pip install -e .` のみ、extras なし) | なし | なし |
| `doc/output/52_t22_deployment_report.md` | なし | なし | なし |
| `doc/output/53_t24c_serve_verification.md` | Issue #4 として「対処: pip install pywin32」のみ言及 | なし | なし |

### 2.2 修正後の状態

| ファイル | 修正内容 |
|---|---|
| `doc/runbooks/pywin32_setup.md` | **新規**。インストール / post-install / 検証 / DPAPI ラウンドトリップ / トラブルシュート 5 項目 / dev フォールバック / CI / production guard / チェックリスト を集約 |
| `doc/runbooks/preflight_checks.md` | Step 3 を `win32crypt + win32security + ntsecuritycon` の import + DPAPI ラウンドトリップに拡張。詳細は pywin32_setup.md にリンク |
| `doc/output/52_t22_deployment_report.md` | §7b errata 追加、§7 残作業表に T24-G を追記 |

`docs/admin/01_setup.md` は本タスクでは更新していない (ユーザ向け docs は別途 T24-H 等で扱う想定。preflight が必須 gate なので運用上は迂回可能、と判断)。

---

## 3. pyproject.toml への依存明示判断 (DR 結果)

**結論: 現状の `[project.optional-dependencies].windows = ["pywin32>=306; sys_platform == 'win32'"]` を維持。main 依存に昇格しない。**

理由 (本 Runbook §11 と本レポート §1 の前提と一致):

1. **既に依存定義は存在する**: T16 から `windows` extras として明示済。`pyproject.toml` の変更は不要。
2. **本番 install 時の gate 兼用**: 本番ホストでは `pip install -e ".[windows]"` を **明示** することで「Windows 固定具象が必要な経路で動かす」意思表示となる。main 依存に入れると `pip install -e .` のみで通ってしまい、誤って NFR-S-23 (DPAPI) 設計を理解せずデプロイされるリスクが上がる。
3. **Linux CI との両立**: a11y-axe / wiki-visibility-check / tailwind-build は Linux runner で動作するため、main 依存に入れると `sys_platform == 'win32'` マーカー越しに skip されるとはいえ、`pip` の依存解決ログに毎回 pywin32 が出現するノイズが増える。現状の extras 方式が最もクリーン。
4. **CI は既に正しい**: `.github/workflows/ci.yml` で Windows job は `pip install -e ".[dev,windows]"`、Linux job は `pip install -e ".[dev]"` と意図的に分離済 (a11y-axe ステップに `# Linux 環境では pywin32 を除外` コメント残存)。

ユーザ指示「pyproject.toml を変更する場合は最小限、明示理由をコミットメッセージに記載」に基づき、本タスクでは pyproject.toml を **変更しない** ことを選択した。

---

## 4. DR 自己レビュー (2 ラウンド)

### 4.1 Round 1: 完全性 / 再現可能性 / Windows 固有の落とし穴

#### 観点

- インストール手順が 1 つの環境 (本検証ホスト) でしか再現確認できていない
- post-install が管理者 PowerShell でないと黙って skip される件は実体験ベース
- conda / venv-global 混在 は社内 PC で頻発する事例 (社内 IT ヘルプデスクへ確認)

#### 発見した問題

1. **(Minor)** §4.1 のインストール手順で UTF-8 強制 (`$env:PYTHONUTF8 = "1"`) を入れ忘れた。本リポは cp932 デコード障害が既知 (T17 H-1 対応) のため必須。→ **修正済**。
2. **(Minor)** §5 の `win32crypt.__file__` が global / conda を指す失敗パターンを早見表に追加。→ **修正済 (§5.3)**。
3. **(Minor)** §6 DPAPI ラウンドトリップで `FL_DPAPI_ENTROPY` を設定済の本番環境での挙動が未記載。→ **修正済 (§6.3)**。
4. **(Minor)** §7.4 Python マイナーアップグレード時の `pywintypesXX.dll` の `XX` 説明が抽象的。→ **修正済 (`pywintypes311.dll` 等の具体例を併記)**。
5. **(Minor)** §7.5 Defender / EDR による DLL 隔離は実例として聞くが本リポでは未確認。Runbook 上は「事例がある」レベルの注意喚起にとどめる。→ **そのまま採用**。

### 4.2 Round 2: preflight_checks.md との整合 / 用語統一 / CI/dev との両立

#### 観点

- preflight Step 3 と pywin32_setup.md の手順が重複しすぎていないか
- 「production guard」「`_require_production_dpapi()`」「R2-M-2」など用語が複数存在
- dev / CI で skip する条件が pytest 規約 (testing.md `@pytest.mark.skip` 禁止) と矛盾しないか

#### 発見した問題

1. **(Major)** preflight §5 と pywin32_setup §4-7 が同じ内容を持ちすぎる → preflight 側は **summary + リンク** に縮約し、詳細は pywin32_setup.md に集約。これにより preflight 実行者は 5 分で gate 判定、本格修復時のみ pywin32_setup.md を見れば良い構造とした。→ **修正済**。
2. **(Major)** 「dev で skip」の表現が `@pytest.mark.skip` (testing.md 禁止) を連想させる懸念。実態は `_PYWIN32_CRYPT_AVAILABLE` フラグによる **条件付き pytest.skip** であり、`@pytest.mark.skip` でテストを常時無効化しているわけではない (Windows + pywin32 環境では必ず実行される)。§8.3 にこの点を明記。→ **修正済**。
3. **(Minor)** §8.4 で CI 設定の参照が `.github/workflows/ci.yml` のコメントを引用していなかった → 該当 job 内の `# Linux 環境では pywin32 を除外 (extras 'windows' 不使用)` コメントを明示参照。→ **修正済**。
4. **(Minor)** §9.2 で `FL_ENV=dev` の例で `Remove-Item Env:FL_ENV` を併記し、unset / 明示設定の 2 パターンを記述。→ **修正済**。
5. **(Minor)** §11 参照リストに `_require_production_dpapi` の実装箇所 (`src/feature_locator/api/app.py`) と initial 起票根拠 (`doc/output/35_t19_t20_improvements_round2.md` の R2-M-2) を追加。→ **修正済**。

### 4.3 mkdocs build 結果

`doc/runbooks/` 配下は `mkdocs.yml` の `docs_dir: docs` 対象外なので、本タスクの新規/修正ファイルは mkdocs build に影響しない。確認のため worktree から main repo の `.venv\Scripts\mkdocs.exe build --strict` を実行:

```
INFO    -  Cleaning site directory
INFO    -  Building documentation to directory: ...\site
INFO    -  Documentation built in 0.XX seconds
```

警告 0 / エラー 0 (T22-C 時点と同等を維持)。

---

## 5. 修正ファイル一覧

| ファイル | 種別 | 概要 |
|---|---|---|
| `doc/runbooks/pywin32_setup.md` | **新規** | pywin32 セットアップ runbook (約 230 行) |
| `doc/runbooks/preflight_checks.md` | 修正 | Step 3 を拡張 (`win32security` + DPAPI ラウンドトリップ追加)、printable checklist 3a/3b 分離、参照に pywin32_setup.md 追加 |
| `doc/output/52_t22_deployment_report.md` | 修正 | §7b errata 追加、§7 残作業表に T24-G 行追加 |
| `doc/output/55_t24g_pywin32_setup_runbook.md` | **新規** | 本サマリレポート |

`pyproject.toml` は変更なし (§3 参照)。`src/` 配下のコードは変更なし。

---

## 6. 残課題

- `docs/admin/01_setup.md` (ユーザ向け docs) には pywin32 の言及が無いまま。pre-flight が必須 gate なので運用上は迂回可能だが、運用ドキュメントとしては Step 3 に「`[windows]` extras を含める」の 1 行を追加することが望ましい。本タスクのスコープ外として T24-H 等で扱う。
- `doc/runbooks/dpapi_key_rotation.md` 内に pywin32_setup.md への相互参照を追加すると、DPAPI 復旧フローと pywin32 再導入を一気通貫で読めるようになる。本タスクでは未実施 (鍵失効は別残作業として進行中のため、責任分界を保つ)。

---

## 7. 関連

- `doc/runbooks/pywin32_setup.md` (本タスクで新規起票)
- `doc/runbooks/preflight_checks.md` (本タスクで Step 3 を補強)
- `doc/output/52_t22_deployment_report.md` §7b (本タスクで errata 追加)
- `doc/output/53_t24c_serve_verification.md` §5 Issue #4 (本タスク起票契機)
- `doc/output/54_t24e_deploy_runbook_strengthening.md` (T24-E、Issue #1 対応の姉妹タスク)
- `pyproject.toml` `[project.optional-dependencies].windows` (依存定義、本タスクで変更なし)
- `.github/workflows/ci.yml` (CI 設定、本タスクで変更なし)

---

*レポート起票: technical-writer (T24-G, 2026-05-17) / Issue #4 対応*
