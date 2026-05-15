# Runbook: DPAPI 鍵失効 / 再構築 (NFR-S-23 / ADR-012)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-DPAPI-001 |
| 対象 | Feature Locator v0.0.1 以降 |
| 関連要件 | NFR-S-23 (DPAPI スコープ) / ADR-012 (TOTP secret 保護) / AUD-C-1 |
| 整備日 | 2026-05-15 (T20 Round 1 DR BLK-2 対応) |
| 想定 RTO | 4 時間 |
| 想定 RPO | Wiki 生成成果物のみ保持 (target_roots 自体は read-only で無損失) |

---

## 1. 適用シナリオ

以下のいずれかで Windows DPAPI master key が解読不能になった場合に本手順を適用する。

1. **マシン SID 変更**: イメージ複製 / Sysprep 後の SID 振り直しで machine scope の DPAPI blob が復号不能になる。
2. **OS 再インストール**: 元 OS の DPAPI master key (`C:\Windows\System32\Microsoft\Protect\<SID>\`) を保持していない再構築。
3. **DPAPI master key 破損**: ディスク障害 / ファイル削除事故 / マルウェア影響。
4. **service account 変更**: gMSA の差し替え (user scope に変えた場合は user master key が必要)。
5. **`FL_DPAPI_ENTROPY` 環境変数の値変更**: optional entropy が一致しないと unwrap 失敗。

いずれも DB 上の `users.totp_secret` が **すべて復号不可** になる前提で復旧する。

---

## 2. 即時対応 (検出から 30 分以内)

1. `audit-verify` を実行し hash chain 整合性を最後に成功した anchor まで確認する。
   ```pwsh
   python -m feature_locator.cli audit-verify --from <last_known_good_audit_id>
   ```
2. service を停止する (in-flight 認証セッションを drain)。
   ```pwsh
   Stop-Service FeatureLocatorWeb
   ```
3. すべての admin ユーザの TOTP を一度 disable する (DB 直接更新)。
   ```sql
   UPDATE users SET totp_secret = NULL, updated_at = CURRENT_TIMESTAMP
    WHERE is_admin = 1;
   ```
4. アクティブセッションを invalidate する。
   ```sql
   DELETE FROM sessions WHERE expires_at > CURRENT_TIMESTAMP;
   ```

---

## 3. 復旧手順 (target RTO 4 時間)

### Phase A — 環境鎮静 (30 分)

| Step | 内容 | コマンド / 注意 |
|---|---|---|
| A-1 | 全 admin に「再 enrollment が必要」を通知 | メール + Teams |
| A-2 | 監査ログを退避 (新規 write は止まっている) | `Copy-Item state/index.db backup/index_<timestamp>.db` |
| A-3 | `state/audit/anchor/` の最新 anchor 確認 | `Get-Content state/audit/anchor/*.json` |

### Phase B — DPAPI 再生成 (60 分)

| Step | 内容 | コマンド / 注意 |
|---|---|---|
| B-1 | machine SID が変わったか確認 | `Get-WmiObject Win32_ComputerSystemProduct \| Select UUID` + `whoami /user` |
| B-2 | DPAPI master key ディレクトリ再生成を確認 | `Get-ChildItem C:\Windows\System32\Microsoft\Protect\` |
| B-3 | `FL_DPAPI_ENTROPY` 環境変数を再設定 (旧値が分かれば旧値で 1 回 unwrap 試行) | Windows 環境変数 GUI もしくは `[Environment]::SetEnvironmentVariable(...)` |
| B-4 | smoke test: ダミー secret を wrap/unwrap | `python -c "from feature_locator.auth.totp_secret_storage import TotpSecretStorage; from feature_locator.infrastructure.credential.dpapi_provider import DpapiCredentialProvider; s = TotpSecretStorage(DpapiCredentialProvider()); print(s.retrieve(s.store('TESTSECRET12345')))"` |

### Phase C — admin 再登録 (90 分)

| Step | 内容 | コマンド / 注意 |
|---|---|---|
| C-1 | 初期 admin を再登録 (CLI) | `python -m feature_locator.cli user-add root --admin --password '...'` |
| C-2 | 認証アプリ (Authenticator / 1Password) に QR を登録 | `feature-locator user-add` 出力の provisioning URI を貼り付け |
| C-3 | 残りの admin に対し `user-totp-reset` を実行 | `python -m feature_locator.cli user-totp-reset <username>` |
| C-4 | 各 admin に provisioning URI を **手交渉/対面** で配布 (email 禁止) | NFR-S-23 漏洩防止 |
| C-5 | 全 admin TOTP セットアップ完了を確認 | `select count(*) from users where is_admin=1 and totp_secret is not null` |

### Phase D — ACL / Wiki 再生成 (60 分)

| Step | 内容 | コマンド / 注意 |
|---|---|---|
| D-1 | ACL snapshot を再取得 | `python -m feature_locator.cli acl-sync --config config/config.yaml` |
| D-2 | `feature_acls` populate を強制再実行 | `python -m feature_locator.cli extract --config config/config.yaml` |
| D-3 | Wiki を atomic swap で再生成 | `python -m feature_locator.cli update-wiki --config config/config.yaml` |
| D-4 | Wiki visibility check で漏洩なしを確認 | `python scripts/check_wiki_visibility.py --wiki-root state/wiki --acl-snapshot state/acl_snapshot.json` |

### Phase E — 監視復旧 (30 分)

| Step | 内容 | コマンド / 注意 |
|---|---|---|
| E-1 | hash chain split anchor を確認 | `Get-ChildItem state/audit/archive/*.anchor.json` |
| E-2 | service 再起動 | `Start-Service FeatureLocatorWeb` |
| E-3 | smoke E2E: login → /search → /ask | 監査担当 + アーキテクトの 2 名で実施 |
| E-4 | 復旧完了報告書を T20 監査担当に提出 | 復旧時刻 + RTO / 残存リスク |

---

## 4. 復旧時間目標 (RTO / RPO)

| 指標 | 値 | 根拠 |
|---|---|---|
| **RTO** | 4 時間 | Phase A〜E 合計 270 分 + 余裕 30 分 |
| **RPO** | 0 (Wiki 生成成果物のみ) | target_roots 自体は read-only なので無損失。`users.totp_secret` は再 enrollment で再構築 (失効した secret 自体は破棄)。 |
| **検証担当** | 監査担当 + アーキテクト 2 名 | NFR-S-13 監査独立性確保 |

---

## 5. 机上演習 (T22 本番デプロイ前 1 回必須)

T20 監査の本番昇格条件 #4 として、本 runbook の机上演習を **1 回** 実施する。
演習内容:

1. 上記 Phase A〜E を時計を見ながら手順書通り実行 (実環境または検証 VM)。
2. RTO 達成可否を計測。
3. 各 Phase で詰まったポイントを runbook へフィードバック。
4. 演習報告書を T20 監査担当に提出して sign-off を得る。

---

## 6. 残存リスク

| ID | リスク | 対策 |
|---|---|---|
| R-1 | machine SID 変更時に `FL_DPAPI_ENTROPY` を旧値で再取得不能 | entropy は別途 vault / KeePass に二重保管 |
| R-2 | 復旧中に新規 admin 認証ができない期間が発生 | Phase C-1 の初期 admin 登録を最優先 |
| R-3 | DB に古い base32 平文と DPAPI ラップ済が混在しうる | `feature-locator migrate-totp` で全件 wrap 化済か事前確認 |

---

## 7. 参照

- ADR-012 (TOTP secret 保護方針): `doc/output/04_architecture.md`
- NFR-S-23 (DPAPI スコープ): `doc/output/01_requirements.md`
- AUD-C-1 (TOTP DPAPI 未結線是正): `doc/output/29_audit_review_t20.md`
- 関連 CLI: `feature-locator migrate-totp` / `feature-locator user-totp-reset`
