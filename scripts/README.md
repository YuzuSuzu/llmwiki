# scripts/

PowerShell / Python の運用補助スクリプト群。

| Script | 用途 | 出典 |
| --- | --- | --- |
| `dev_setup.ps1` / `dev_setup.sh` | 開発環境セットアップ (venv + pre-commit) | T05 |
| `setup_poc_env.ps1` | PoC 用 NTFS + WFP 構成 | T04 |
| `configure_gmsa.ps1` | gMSA サービスアカウント設定 | T04 / ADR-007 |
| `configure_ntfs_acl.ps1` | テスト用 NTFS ACL 設定 | T04 |
| `configure_wfp.ps1` | Windows Filtering Platform egress block 設定 | T04 / ADR-008 |
| `generate_dummy_data.py` | ダミーファイル生成 (Office/PDF 等) | T04 |
| `validate_goldset.py` | gold-set 検証 (CI) | T03 |
| **`backup.ps1`** | **T16 Phase 9c: state/ を AES-256 zip にバックアップ** | NFR-S-18 |
| **`restore.ps1`** | **T16 Phase 9c: バックアップ復元** | NFR-S-18 |

## backup.ps1 / restore.ps1 (T16 Phase 9c)

### 前提

- 7zip (`7z.exe`) が PATH にある場合: AES-256 + パスフレーズで真の暗号化
- 7zip が無い場合: 平文 zip にフォールバックし `WARNING` ログを出力
- パスフレーズは以下のいずれかで指定:
  1. 環境変数 `FL_BACKUP_PASS` (既定)
  2. `-PassphraseFile <path>` (DPAPI 復号済の平文 1 行ファイル、PoC 簡略化)

### 使い方

```pwsh
# 暗号化バックアップ
$env:FL_BACKUP_PASS = "<strong passphrase>"
pwsh -File scripts/backup.ps1

# 復元 (既存 state/ は state.<ts>.bak/ に退避)
pwsh -File scripts/restore.ps1 -BackupFile backup/20260514_120000.aes256.zip
```

### 未対応 / 残課題

- DPAPI 暗号化済パスフレーズ blob のサポート (`encrypt_passphrase.ps1`) は別タスク
- Group Policy 統合 (Scheduled Task 自動登録) は T22 本番デプロイで対応
- Cold backup (DB ロック中) → `sqlite3.OperationalError` 時の自動リトライは未実装
