# ローカル PC スモークテストガイド (T04 補完)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | LOCAL-001 |
| バージョン | 0.1 |
| 作成日 | 2026-05-14 |
| 目的 | **Windows Server / AD / UNC が無い開発者 PC でも、PoC の一部を smoke test できるようにする** |
| 範囲 | 純粋なローカル単体検証のみ。**NTFS ACL / gMSA / WFP / UNC は対象外** |
| 関連 | `09_implementation_roadmap.md` v0.2 Phase 1.4 / `05_poc_spike_plan.md` v0.3 |

---

## 1. 何が確認できるか

| カテゴリ | ローカル PC で確認可 | 実機（Win Server + AD + UNC）必須 |
|---|:-:|:-:|
| ダミーデータ生成 (NFR-S-20 整合) | ✅ | – |
| Alembic SQLite 初期化 (16 テーブル + FTS5) | ✅ | – |
| gold-set 自己検証 (T03) | ✅ | – |
| import-linter 境界契約 | ✅ | – |
| ruff / mypy / pytest | ✅ | – |
| 機能名抽出 (Phase 3 実装後) | ✅（Markdown 入力） | – |
| FTS5 + Bitmap pre-filter ベンチ | ✅（ローカルファイル） | △（NTFS ACL なしのため簡易） |
| NTFS ACL 整合性 / Effective Rights | ❌ | ✅ |
| gMSA / WFP / DPAPI マシン鍵 | ❌ | ✅ |
| UNC スループット | ❌ | ✅ |
| SID マッピング / Hybrid ACL 同期 | ❌ | ✅ |
| 障害注入 8 シナリオ | △（5 件まで擬似可） | ✅ |

---

## 2. セットアップ手順 (10 分)

### 2.1 開発環境準備

```powershell
# 1. リポジトリクローン後
cd C:\work\llmwiki

# 2. dev_setup スクリプト実行 (venv 作成 + 依存インストール)
.\scripts\dev_setup.ps1

# 3. venv 有効化
.\.venv\Scripts\Activate.ps1

# 4. CI 品質チェック (lint + type + boundary)
make check
```

### 2.2 ダミーデータ生成 (T04 補完)

```powershell
# 10 機能 × 3 ファイル = 30 ファイル を state/dummy_test/ に生成
python scripts/generate_dummy_data.py `
    --root state/dummy_test `
    --features 10 `
    --files-per-feature 3 `
    --seed 20260514

# 生成物確認
Get-ChildItem state\dummy_test -Recurse -File | Measure-Object
```

期待: `state/dummy_test/ProjectAlpha/docs/{requirements,design}` 等のフォルダ階層に Markdown ファイル群、`manifest.json` も生成。

### 2.3 SQLite スキーマ初期化

```powershell
# Alembic で 16 テーブル + FTS5 トリガを適用
make db-upgrade

# 適用結果確認
make db-current

# テーブル一覧 (任意)
python -c "import sqlite3; c=sqlite3.connect('state/index.db'); print([r[0] for r in c.execute('SELECT name FROM sqlite_master WHERE type=\"table\" ORDER BY name')])"
```

期待: 16 テーブル + `raw_fts` 仮想テーブル + 3 トリガが生成される。

### 2.4 gold-set 自己検証 (T03)

```powershell
python scripts/validate_goldset.py
```

期待: `[PASS] gold-set 検証 OK` (errors 0, warnings 0)。

`--strict` を付ければ warning も fail 扱いに。

---

## 3. ローカル PC では確認できない項目（実機必須）

| 項目 | 必要環境 | 対応場所 |
|---|---|---|
| **NTFS ACL Effective Rights** | Windows Server + AD + gMSA | PoC スパイク 01 |
| **UNC SMB スループット** | 別マシン + 共有 | PoC スパイク 03 |
| **gMSA password 自動回転** | AD ドメイン | T07 認証基盤 |
| **WFP egress 制御** | Windows Server + AD | T16 ハードニング |
| **DPAPI マシン鍵** | 一意のマシン ID | T16 |
| **ネットワーク断シミュレーション** | 複数マシン | PoC スパイク 04 |

これらは「ローカル smoke で OK → 実機で再検証」の二段構えで進めます。

---

## 4. CI への組み込み (GitHub Actions Windows runner、T17)

`.github/workflows/ci.yml` で以下を自動実行可能:

```yaml
- name: gold-set validation (T03)
  run: python scripts/validate_goldset.py --strict

- name: Generate dummy data (T04 smoke)
  run: |
    python scripts/generate_dummy_data.py --root state/dummy_test --features 5 --files-per-feature 2 --seed 1

- name: DB migration (T06)
  run: |
    python -m alembic upgrade head
    python -m alembic current
```

これにより、**PR 毎に T02/T03/T04 の自動化部分が CI で回る** ようになります。

---

## 5. 開発者の Day-1 チェックリスト

- [ ] `.\scripts\dev_setup.ps1` 実行（10 分）
- [ ] `.\.venv\Scripts\Activate.ps1` で venv 有効化
- [ ] `make check` 緑（lint + type + boundary）
- [ ] `python scripts/validate_goldset.py` 緑
- [ ] `python scripts/generate_dummy_data.py --root state/dummy_test --features 10 --files-per-feature 3 --seed 1` 成功
- [ ] `make db-upgrade` 緑 (SQLite 16 テーブル + FTS5 トリガ生成)
- [ ] `make db-current` で revision `0001_initial_schema` 表示
- [ ] `make test` 緑（spike 除外で空テスト通過）

このチェックリストが全部緑なら、**Phase 2 (T08 Markdown 変換、T09 FTS+抽出) の実装に着手可能**。

---

## 6. 制約と注意

- **NFR-S-19 PoC データ分離契約**: `state/dummy_test/` 以外のスキャンを許可するには、PR で明示承認が必要。CI には `--root state/dummy_test` 以外を許さないガードが推奨（T17 で実装）。
- **NFR-S-20 機能名機密**: `generate_dummy_data.py` は **架空ダミー語彙のみ** を使用。実機能名を `target_roots` に追加する場合、`config/default.yaml` の編集と合わせて監査ログ記録を有効化すること。
- **state/ は .gitignore で除外済**: ローカルで生成したものはコミットしない。

---

## 7. 関連ファイル

| ファイル | 役割 |
|---|---|
| `scripts/dev_setup.ps1` / `.sh` | 開発環境セットアップ |
| `scripts/generate_dummy_data.py` | ダミーデータ生成 (NFR-S-20 準拠) |
| `scripts/validate_goldset.py` | gold-set 自己検証 (T03) |
| `scripts/setup_poc_env.ps1` | **本番実機向け** PoC 環境構築 (Windows Server + AD 必須) |
| `scripts/configure_*.ps1` | 本番実機向け NTFS ACL / WFP / gMSA 設定 |
| `tests/fixtures/classifier_goldset.yaml` | gold-set 20 件 (PoC 初版) |
| `src/feature_locator/scanner/dict_discovery.py` | FR-35 AI 自動発見ジョブ スケルトン |
