# Runbook: pywin32 セットアップ (T24-G、Issue #4 対応)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-PYWIN32-001 |
| 対象 | Feature Locator v0.0.1 以降 (Windows 11 / Server 2022 本番ホスト) |
| 初版発行日 | 2026-05-17 (T24-G、Issue #4 対応) |
| 適用契機 | 本番ホスト新規構築 / venv 再作成 / Python マイナーアップグレード / `pywin32 (win32crypt) not available` 警告検出時 |
| 想定所要時間 | 約 5 分 (管理者 PowerShell 必須) |
| 関連 | `doc/runbooks/preflight_checks.md` Step 3 / `doc/runbooks/dpapi_key_rotation.md` / `doc/output/53_t24c_serve_verification.md` Issue #4 |

---

## 1. 目的と背景

Feature Locator は Windows 固定具象として **pywin32** に依存している。pywin32 が import できないと以下の機能が動かない:

| サブシステム | 利用モジュール | 影響 |
|---|---|---|
| TOTP secret 保護 (DPAPI) | `win32crypt` (`CryptProtectData` / `CryptUnprotectData`) | `DpapiCredentialProvider` 不動作 → admin 認証完全不能 (`_require_production_dpapi()` で `RuntimeError`) |
| NTFS ACL 取得 | `win32security` / `ntsecuritycon` | `NtfsAclProvider` がメソッド呼出時に `RuntimeError` → ACL 同期不可、`acl.fail_mode: closed` で検索結果 0 件 |
| SID 解決 | `win32security.LookupAccountSid` | `LookupAccountSidResolver` 不動作 → `user-add --auto-sid` 不可 |
| WFP / 将来拡張 | `win32event` 等 | LLM egress 制御等の将来機能で利用予定 |

T24-C 検証 (`doc/output/53_t24c_serve_verification.md` Issue #4) で **本検証ホストの venv に pywin32 が未導入** であることが判明した。検証は `FL_ENV=production` 未設定で起動したため通過したが、本番起動時は `_require_production_dpapi()` が `RuntimeError` を送出してサーバが起動できない。本 Runbook はその恒久対策として、本番ホストでの pywin32 導入手順を gate 化する。

---

## 2. 概要フロー

```
[1] 管理者 PowerShell 起動
        ↓
[2] venv 有効化 (.venv\Scripts\Activate.ps1)
        ↓
[3] pip install -e ".[windows]" (or pip install "pywin32>=306")
        ↓
[4] pywin32 post-install (管理者必須): pywin32_postinstall.py -install
        ↓
[5] 検証 (§5): win32crypt / win32security / ntsecuritycon の import
        ↓
[6] DPAPI 動作確認 (§6): protect → unprotect ラウンドトリップ
        ↓
[7] preflight_checks.md Step 3 を再実行
```

すべて成功するまで本番サーバを起動しない (gate 運用)。

---

## 3. 前提条件

- **OS**: Windows 11 22H2 以降、または Windows Server 2022 以降。
- **Python**: 3.11.x (`requires-python = ">=3.11,<3.13"`)、`.venv` 配下に作成済。
- **PowerShell**: **管理者として実行** (post-install で COM/DLL 登録に書き込みが必要)。
- **ネットワーク**: PyPI または社内ミラーへ到達可能。社内プロキシ環境では `pip` の `--proxy` または `pip.ini` を事前設定。
- **既存 conda 環境がないこと**: §7.2 の衝突を避ける。conda と venv の併用は禁止 (`where python` で venv の `python.exe` 1 件のみを確認)。

---

## 4. インストール手順

### 4.1 推奨: optional dependencies (`windows` extras) で導入

`pyproject.toml` に既に `[project.optional-dependencies] windows = ["pywin32>=306; sys_platform == 'win32'"]` が定義されているため、**こちらが正規ルート**。

```powershell
# 1. UTF-8 強制 (cp932 デコード障害の予防、本リポ標準)
$env:PYTHONUTF8 = "1"

# 2. リポジトリルートへ
cd C:\work\llmwiki

# 3. venv 有効化
.\.venv\Scripts\Activate.ps1

# 4. extras 'windows' (= pywin32) を導入
#    既に [dev] 等を導入済の場合は組み合わせて再 install してよい
pip install -e ".[windows]"

# 5. post-install (DLL/COM 登録、管理者 PowerShell 必須)
python .\.venv\Scripts\pywin32_postinstall.py -install
```

> `pywin32_postinstall.py` の出力末尾に `The pywin32 extensions were successfully installed.` が出れば成功。

### 4.2 単体導入 (緊急復旧用)

extras を経由せず pywin32 のみを入れ直したい場合 (例: §7.1 で post-install のみ再実行したい時):

```powershell
.\.venv\Scripts\pip.exe install --upgrade "pywin32>=306"
python .\.venv\Scripts\pywin32_postinstall.py -install
```

### 4.3 CI / dev / 本番 の使い分け

| 環境 | 推奨コマンド | 理由 |
|---|---|---|
| 本番 Windows ホスト | `pip install -e ".[dev,windows]"` (運用ツールも含む場合) または `pip install -e ".[windows]"` | DPAPI / NTFS ACL を実稼働で使用 |
| Windows CI (`.github/workflows/ci.yml` の lint-imports / ruff / mypy / pytest) | `pip install -e ".[dev,windows]"` (現行設定どおり) | pywin32 を含めて単体テストを実行 |
| Linux CI (a11y-axe / tailwind-build / wiki-visibility-check) | `pip install -e ".[dev]"` (extras `windows` を **付けない**) | `sys_platform == 'win32'` ガードにより Linux では skip されるが、明示的に extras を渡さないことで誤検知を予防 |
| 開発者 PC (macOS / Linux) | `pip install -e ".[dev]"` | DPAPI / NTFS は `FakeCredentialProvider` / `FakeAclProvider` に自動フォールバック (§8.2) |

---

## 5. 検証コマンド (import 確認)

### 5.1 単一行ヘルスチェック

```powershell
.\.venv\Scripts\python.exe -c "import win32crypt, win32security, ntsecuritycon; print('pywin32 OK', win32crypt.__file__)"
```

### 5.2 期待出力

```
pywin32 OK C:\work\llmwiki\.venv\Lib\site-packages\win32\win32crypt.pyd
```

- パスは venv 内 (`\.venv\Lib\site-packages\win32\`) を指していること。
- グローバル Python (`C:\Python311\Lib\site-packages\win32\`) を指している場合は §7.3 (venv と global の混在) を参照。

### 5.3 失敗パターン早見表

| 出力 / 例外 | 想定原因 | 一次対応 |
|---|---|---|
| `ModuleNotFoundError: No module named 'win32crypt'` | §4.1 Step 4 (`pip install`) 未実施 | §4.1 を再実行 |
| `ImportError: DLL load failed while importing win32crypt` | §4.1 Step 5 (`pywin32_postinstall.py -install`) 未実施または非管理者で実行 | §7.1 参照 |
| `pywin32 OK C:\Python311\Lib\site-packages\...` (venv 配下でない) | venv 非アクティブで global 環境に install された | §7.3 参照 |
| `pywin32 OK C:\Users\<u>\anaconda3\envs\...\win32crypt.pyd` | conda 環境が PATH に紛れている | §7.2 参照 |

---

## 6. DPAPI 動作確認 (protect/unprotect ラウンドトリップ)

import が通ることと、`CryptProtectData` が実際に呼べることは別問題 (DPAPI master key 不備で `CryptProtectData` 自体が失敗するケースがある)。本 Step は **実コードで使う API パス** をそのままなぞる。

### 6.1 ラウンドトリップ確認スクリプト (1 行)

```powershell
.\.venv\Scripts\python.exe -c "from feature_locator.infrastructure.credential.dpapi_provider import DpapiCredentialProvider; p = DpapiCredentialProvider(); plain = b'totp-secret-roundtrip-check'; blob = p.protect(plain, scope='machine'); assert p.unprotect(blob) == plain; print('DPAPI roundtrip OK', len(blob), 'bytes')"
```

### 6.2 期待出力

```
DPAPI roundtrip OK 188 bytes
```

`bytes` 数はマシン / OS バージョンで変動する (おおむね 150〜250 bytes)。値そのものよりも **例外なく `OK` 行が出ること** を確認する。

### 6.3 `FL_DPAPI_ENTROPY` を設定している環境

本番で `FL_DPAPI_ENTROPY` を設定している (Major-T16-3 推奨設定) 場合、§6.1 のスクリプトは現在の `FL_DPAPI_ENTROPY` 値で entropy 付き protect/unprotect を実施する。既存 DB の TOTP secret は **過去の entropy で wrap されている** ため、entropy 変更時は `doc/runbooks/dpapi_key_rotation.md` Phase B の手順で TOTP 再登録が必要。

### 6.4 失敗時の対応

| 例外 | 想定原因 | 対応 |
|---|---|---|
| `RuntimeError: pywin32 not available; cannot DPAPI protect` | §4.1 か §7.1 が未完了 | §5 から再確認 |
| `RuntimeError: CryptUnprotectData failed: ...` | DPAPI master key の破損 / SID 変更 / entropy 不一致 | `doc/runbooks/dpapi_key_rotation.md` Phase A〜C を実施 |
| `pywintypes.error: (5, 'CryptProtectData', 'アクセスが拒否されました。')` | サービスアカウント (gMSA 等) で user scope を呼び出した | `scope='machine'` を使う、または gMSA の user profile 初期化を実施 |

---

## 7. トラブルシュート (Windows 特有の落とし穴)

### 7.1 post-install を管理者で実行していない

**症状**: `import win32crypt` 時に `ImportError: DLL load failed` または `pywintypesXX.dll を読み込めません` (XX は Python マイナー番号、例 `pywintypes311.dll`)。

**原因**: `pywin32_postinstall.py -install` が `pywintypesXX.dll` / `pythoncomXX.dll` を `C:\Windows\System32\` (または `SysWOW64`) に登録するため、非管理者では失敗して静かに skip されることがある。

**対応**:

```powershell
# PowerShell を「管理者として実行」で起動し直す
cd C:\work\llmwiki
.\.venv\Scripts\Activate.ps1
python .\.venv\Scripts\pywin32_postinstall.py -install
```

成功すると以下が出力される:

```
Copied pywintypes311.dll to C:\Windows\System32
Copied pythoncom311.dll to C:\Windows\System32
Registered: Python.Interpreter
The pywin32 extensions were successfully installed.
```

### 7.2 conda 環境との衝突

**症状**: `python -c "import win32crypt; print(win32crypt.__file__)"` が `C:\Users\<u>\anaconda3\envs\<env>\Lib\site-packages\win32\win32crypt.pyd` を指す。

**原因**: PowerShell の `$env:Path` 先頭に conda の `Scripts\` が入り込み、`python` が conda 側を解決している。`(.venv)` プロンプトが出ていても conda が優先される場合がある。

**対応**:

```powershell
# どの python が解決されるかを確認
Get-Command python | Select-Object Source

# venv の python.exe を絶対パスで明示
.\.venv\Scripts\python.exe -c "import sys; print(sys.executable)"
```

`sys.executable` が `.venv\Scripts\python.exe` でない場合は、PowerShell プロファイル (`$PROFILE`) で conda 自動 activate を無効化するか、**作業セッションで一度だけ** PATH を矯正する:

```powershell
$env:Path = ".\.venv\Scripts;" + $env:Path
.\.venv\Scripts\Activate.ps1
```

### 7.3 venv と global Python の混在

**症状**: `pip install pywin32` を実行したが、`(.venv)` プロンプトが出ていない状態で実行してしまい、`C:\Python311\Lib\site-packages\` に入った。venv 内の Python では import 失敗。

**原因**: `Activate.ps1` を実行しないまま `pip` を叩いた。または別ターミナルで venv 外の `pip` を使った。

**対応**:

```powershell
# venv の pip.exe を絶対パスで使う (Activate を忘れても確実)
.\.venv\Scripts\pip.exe install --upgrade "pywin32>=306"
.\.venv\Scripts\python.exe .\.venv\Scripts\pywin32_postinstall.py -install
```

global 側にも誤って入っている場合は `python -m pip uninstall pywin32` (global Python で) を実施し、PATH の取り違えを根絶しておく。

### 7.4 Python マイナーバージョンアップ後の post-install 忘れ

**症状**: Python 3.11 → 3.12 (※本リポは 3.13 未満) や 3.11.5 → 3.11.9 のように Python を入れ替えた後、`DLL load failed` が再発。

**原因**: `pywintypesXX.dll` の `XX` (例 `pywintypes311.dll`) は Python マイナーバージョンに紐付くため、Python 更新時は post-install 再実行が必須。

**対応**: §4.2 (単体導入) を再実行する。venv そのものを作り直した方が確実なケースも多い。

### 7.5 Windows Defender / EDR による DLL 隔離

**症状**: `pywintypes311.dll` が `C:\Windows\System32\` から消えている。post-install 直後は動くが、再起動後に `DLL load failed` 発生。

**原因**: 一部 EDR / アンチウィルスが PyInstaller / pywin32 系の DLL をマルウェアと誤検知して quarantine する事例がある。

**対応**: 社内 IT に依頼し、`C:\work\llmwiki\.venv\Lib\site-packages\pywin32_system32\` と `C:\Windows\System32\pywintypes*.dll` / `pythoncom*.dll` を除外対象に登録する。

---

## 8. 開発環境 (Linux / macOS) で skip する条件

### 8.1 pyproject.toml のマーカー

`pyproject.toml` で pywin32 は `sys_platform == 'win32'` ガード付き:

```toml
[project.optional-dependencies]
windows = [
  "pywin32>=306; sys_platform == 'win32'",
]
```

Linux / macOS で `pip install -e ".[windows]"` を実行しても **マーカーで除外** されるため pywin32 は導入されない。エラーにはならない。

### 8.2 自動フォールバック

非 Windows / pywin32 不在環境では以下のフォールバックが効く:

| 本番具象 | フォールバック (dev / CI) | 場所 |
|---|---|---|
| `DpapiCredentialProvider` | `FakeCredentialProvider` (XOR + 静的キー、**本番禁止**) | `src/feature_locator/application/admin/user_admin_service.py::_default_totp_secret_storage` |
| `NtfsAclProvider` | `FakeAclProvider` (in-memory ACL) | `src/feature_locator/application/acl_service.py::build_acl_services` |
| `LookupAccountSidResolver` | `FakeSidResolver` | テスト fixture |

これにより `pytest` / `ruff` / `mypy` を Linux / macOS でも実行可能。**本番 (`FL_ENV=production`) では `_require_production_dpapi()` がフォールバック検知時に `RuntimeError` を上げてサーバ起動を拒否する** ため、Fake が本番 DB に流出する経路はない (Major R2-M-2 ガード)。

### 8.3 ユニットテストの skip 条件

`tests/unit/hardening/test_dpapi_provider.py` は `_PYWIN32_CRYPT_AVAILABLE` フラグで条件分岐し、pywin32 不在環境では実 DPAPI ラウンドトリップを skip する (`pytest.skip("pywin32 not available")`)。`@pytest.mark.skip` で常時無効化しているわけではなく、**Windows + pywin32 を満たす環境では必ず実行される** (testing.md ルール準拠)。

### 8.4 CI 上の Windows runner 設定

`.github/workflows/ci.yml` は `runs-on: windows-latest` を採用し、Python ジョブ (lint-imports / ruff / mypy / pytest) では `pip install -e ".[dev,windows]"` で pywin32 を導入する。Linux で走る a11y-axe / wiki-visibility-check / tailwind-build は extras `windows` を **意図的に付けない** (該当 job 内コメント `# Linux 環境では pywin32 を除外` を参照)。

CI で pywin32 が読めないと以下が即座に失敗するため、CI 緑であれば本番ホストでも (§4 を実施した上で) ほぼ確実に動作する:

- `test_protect_unprotect_round_trip_on_real_pywin32` (実 DPAPI のラウンドトリップ)
- mypy: `win32security` / `win32crypt` の `import-not-found` 抑止 (`type: ignore[import-not-found]`)

---

## 9. production guard との関係

### 9.1 `_require_production_dpapi()` の発動条件

`src/feature_locator/api/app.py::_require_production_dpapi()` は `create_default_app()` 内で `FL_ENV in {production, prod}` のとき呼ばれる。発動条件は **2 段階**:

1. `_PYWIN32_CRYPT_AVAILABLE is False` → `RuntimeError: FL_ENV=production requires pywin32 (win32crypt) to be installed; ...`
2. (1) を通過しても `_default_totp_secret_storage()._provider` が `FakeCredentialProvider` だった → `RuntimeError: FL_ENV=production refuses FakeCredentialProvider; ...`

本番起動の前に本 Runbook §5〜§6 を成功させておけば、両条件とも安全側に倒れる。

### 9.2 dev 切替方法

本番 guard を **意図的に外して** dev / 検証起動する場合 (例: pywin32 不在 Linux で API 単体を立ち上げて smoke 試験する):

```powershell
# FL_ENV を unset (= dev 扱い、guard 不発動)
Remove-Item Env:FL_ENV -ErrorAction SilentlyContinue

# あるいは明示的に dev を設定
$env:FL_ENV = "dev"
```

このとき `FakeCredentialProvider` が活性化され、TOTP secret は **静的 XOR キー** (`feature_locator_test_dpapi_key__`) で wrap される。**この DB を本番に持ち込んではならない**。`audit_log` でも該当起動時の `provider=FakeCredentialProvider` が記録される (T20 監査で確認可能)。

### 9.3 `migrate-totp --apply` との関係

`feature-locator migrate-totp --apply` は pywin32 不在環境では強制 abort される (CLI 側ガード、`src/feature_locator/cli.py` の該当ハンドラ参照)。`--allow-fake-provider` フラグを明示しない限り、Fake で wrap した値が DB に書かれることはない (R2-C-1)。

---

## 10. 完了確認チェックリスト (printable)

```
[ ] §4 インストール: pip install -e ".[windows]" が exit 0
[ ] §4 post-install: pywin32_postinstall.py -install を管理者で実行、Successfully installed メッセージ
[ ] §5.1 import 確認: win32crypt / win32security / ntsecuritycon すべて import 成功
[ ] §5.2 パス確認: win32crypt.__file__ が .venv\Lib\site-packages\win32\ 配下
[ ] §6.1 DPAPI ラウンドトリップ: 例外なく "DPAPI roundtrip OK" を出力
[ ] §9.1 guard 確認: FL_ENV=production で uvicorn 起動 → エラーなく Application startup complete
[ ] preflight_checks.md Step 3 を改めて実行し PASS
```

すべて埋まったら `audit_log` に `action="pywin32_setup_verified"` を `feature-locator audit append` で記録する (`doc/runbooks/preflight_checks.md` §10 と同じ承認フロー)。

---

## 11. 参照

- `doc/runbooks/preflight_checks.md` (本番 Pre-flight、Step 3 で pywin32 import を gate 化)
- `doc/runbooks/dpapi_key_rotation.md` (DPAPI master key 失効時の復旧)
- `doc/output/53_t24c_serve_verification.md` §5 Issue #4 (本 Runbook の起票契機)
- `doc/output/52_t22_deployment_report.md` §7a (T22 deployment errata)
- `doc/output/35_t19_t20_improvements_round2.md` (R2-M-2: `_require_production_dpapi()` 新規追加経緯)
- `src/feature_locator/api/app.py::_require_production_dpapi` (production guard 実装)
- `src/feature_locator/infrastructure/credential/dpapi_provider.py` (DPAPI 具象)
- `src/feature_locator/infrastructure/acl/ntfs_acl_provider.py` (NTFS ACL 具象)
- `src/feature_locator/application/admin/user_admin_service.py::_default_totp_secret_storage` (フォールバック分岐)
- `pyproject.toml` `[project.optional-dependencies].windows` (依存定義)
- `.github/workflows/ci.yml` (Windows runner + extras `[dev,windows]` 設定)

---

*Runbook 起票: technical-writer (T24-G, 2026-05-17) / Issue #4 対応*
