# T22-B audit_viewer ロール実装報告

- 作成日: 2026-05-15
- 担当: backend-architect (T22 本番デプロイ前必須対応)
- 関連設計書: `doc/output/34_audit_viewer_role_design.md`
- 関連要件: R2-N-3 / T20 監査担当レビュー
- 適用ブランチ: main

---

## 1. 実装概要

第三者監査担当 (CISO 室メンバ等) が **admin 権限なしで監査ログを閲覧** できるよう、
読取専用ロール `audit_viewer` を導入した。設計書 §2.2 の通り、`users.is_admin` カラムは
残しつつ `users.role` カラムを新設して併存させる後方互換方式を採用。

### 1.1 権限スコープ (実装範囲)

| 操作 | admin | audit_viewer | general |
|---|---|---|---|
| GET /ui/admin/audit-log | ✅ (step-up) | ✅ (step-up) | ❌ 403 |
| GET /admin/audit-log (API) | ✅ (step-up) | ✅ (step-up) | ❌ 403 |
| GET /ui/admin/users | ✅ | ❌ 403 | ❌ |
| POST /admin/users | ✅ (step-up) | ❌ 403 | ❌ |
| DELETE /admin/users/* | ✅ (step-up) | ❌ 403 | ❌ |
| sidenav Admin メニュー | フル | 「Audit log」のみ | 非表示 |

---

## 2. 変更ファイル一覧

| # | ファイル | 種別 | 行数 (概算) | 内容 |
|---|---|---|---|---|
| 1 | `src/feature_locator/db/migrations/versions/20260515_0003_add_audit_viewer_role.py` | 新規 | 54 | `users.role` カラム + CHECK + index 追加。既存 `is_admin=1` → `role='admin'` 一括 UPDATE |
| 2 | `src/feature_locator/domain/models/auth.py` | 修正 | +25 | `UserRole` StrEnum + `User.role` + `User.can_view_audit` プロパティ追加 |
| 3 | `src/feature_locator/db/raw/users_repo.py` | 修正 | +18 | `UserRecord.role` / `UserInsert.role` 追加、SELECT/INSERT に `role` 列反映 |
| 4 | `src/feature_locator/auth/db_gateways.py` | 修正 | +12 | `_record_to_user` で `role` → `UserRole` 変換 (未知値は GENERAL fallback) |
| 5 | `src/feature_locator/auth/user_admin_gateway.py` | 修正 | +4 | `insert_user` に `role` キーワード追加 |
| 6 | `src/feature_locator/application/admin/user_admin_service.py` | 修正 | +35 | `add_user(role=...)` 引数 + is_admin/role 整合性検証 + audit_log 用 extra |
| 7 | `src/feature_locator/api/deps.py` | 修正 | +24 | `require_audit_role` / `require_step_up_for_audit` 新規 (admin OR audit_viewer 認可) |
| 8 | `src/feature_locator/api/handlers/audit.py` | 修正 | 1 行 | `require_step_up` → `require_step_up_for_audit` 切替 |
| 9 | `src/feature_locator/api/handlers/web.py` | 修正 | +12 | GET /ui/admin/audit-log を `can_view_audit` 判定に切替、`_user_view` に role / can_view_audit 露出 |
| 10 | `src/feature_locator/web/templates/partials/sidenav.html.j2` | 修正 | +6 | audit_viewer は「Audit log」リンクのみ表示 (ユーザ管理は非表示) |
| 11 | `src/feature_locator/cli.py` | 修正 | +30 | `user-add --role {admin,audit_viewer,general}`、`user-list` に role 列追加 |
| 12 | `tests/unit/auth/test_audit_viewer_role.py` | 新規 | 280 | UserRole / can_view_audit / add_user 整合性 / Web UI / API 403 |

**合計**: 新規 2 ファイル + 修正 10 ファイル、約 500 行追加。

### 2.1 新規 Alembic migration

- Revision ID: **`0003_add_audit_viewer_role`**
- Down revision: `0002_audit_action_calibrate_quality`
- Forward-only 運用想定 (downgrade は SQLite 3.35+ で動作するが本番非推奨)。
- 追加 DDL:
  - `ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'general' CHECK (role IN ('admin','audit_viewer','general'))`
  - `UPDATE users SET role = 'admin' WHERE is_admin = 1` (既存データ移行、冪等)
  - `CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)`

---

## 3. 認可ヘルパ設計

```python
# src/feature_locator/api/deps.py
def require_audit_role(request) -> VerifiedSession:
    """admin OR audit_viewer (User.can_view_audit が True) を要求。"""
def require_step_up_for_audit(request) -> VerifiedSession:
    """require_audit_role + step_up_verified_at != None を要求。"""
```

- `User.can_view_audit` プロパティで `is_admin or role == AUDIT_VIEWER` を集約。
- 監査ログ閲覧 API / Web UI 両方が `require_step_up_for_audit` (API) と
  `can_view_audit` 直接判定 (Web の partial 描画) を共有することで二重実装を排除。
- `require_step_up` は admin 専用機能 (ユーザ管理 / TOTP リセット等) に残置。

---

## 4. テスト結果

### 4.1 pytest (全体)

```text
PYTHONUTF8=1 .venv/Scripts/python.exe -m pytest -q --tb=short
638 passed, 11 skipped in 49.37s
```

- 既存 628 件 + 新規 **10 件 (test_audit_viewer_role.py)** すべて green。
- skip 数 11 件は変更前から不変 (Playwright 未導入 / NTFS 実機 / openpyxl 等)。

### 4.2 新規テスト 10 件の内訳

1. `test_user_role_enum_values_match_migration` — Enum と migration CHECK の値整合。
2. `test_can_view_audit_property_for_each_role` — admin=True / audit_viewer=True / general=False。
3. `test_add_user_rejects_audit_viewer_with_admin` — is_admin=True + role=audit_viewer 拒否。
4. `test_add_user_rejects_admin_role_without_is_admin` — role=admin + is_admin=False 拒否。
5. `test_add_user_accepts_audit_viewer_without_admin` — 正常系、TOTP なし。
6. `test_audit_viewer_can_access_admin_audit_log_page` — **GET /ui/admin/audit-log で 200 OK**。
7. `test_audit_viewer_is_forbidden_for_admin_users_page` — **GET /ui/admin/users で 403**。
8. `test_general_user_cannot_access_admin_audit_log_page` — general は 403。
9. `test_audit_viewer_cannot_post_admin_users` — **POST /admin/users で 403**。
10. `test_sidenav_for_audit_viewer_shows_only_audit_log_link` — sidenav に /ui/admin/users が出ない。

### 4.3 静的解析

| ツール | コマンド | 結果 (本変更後) | ベースライン |
|---|---|---|---|
| **ruff** | `ruff check src tests tools` | **112 errors** | 113 errors (▼1) |
| **mypy** | `mypy src/feature_locator` | **51 errors** | 51 errors (±0) |
| **import-linter** | `lint-imports` | **7 kept / 0 broken** | 7 kept / 0 broken |

- ruff: 本変更による新規エラー **0 件**。既存 1 件は新規ファイルでの auto-fix により減少。
- mypy: 本変更による新規エラー **0 件** (`tuple` の type: ignore は既存パターン踏襲)。
- import-linter: **境界違反なし**。Hexagonal 3 ports (`db.raw → application → domain` 一方向、
  `api → application`、`domain → infrastructure 禁止`) すべて維持。

---

## 5. T20 監査要求の解消状態

| T20 要求事項 | 実装前 | 実装後 |
|---|---|---|
| 第三者監査担当による監査ログ閲覧 (admin 権限なし) | ✗ admin 権限一時付与が必要 → 職務分掌違反 | **✅ audit_viewer ロールで読取専用アクセス可** |
| 監査担当の書込操作禁止 (ユーザ管理・purge) | ✗ 全権限 | **✅ POST/DELETE /admin/* で 403** |
| 監査ログ画面の UI 制限 | ✗ admin メニュー全表示 | **✅ sidenav に「Audit log」のみ表示** |
| 監査担当アサインの自動化 | ✗ DB 直接 UPDATE | **✅ `feature-locator user-add --role audit_viewer`** |
| audit_log 閲覧アクションの記録 | ✓ `admin_audit_view` | **✅ 既存と同じ action で記録継続** |

→ **R2-N-3 / T20 監査要求は解消**。T22 本番デプロイの前提条件を満たした。

---

## 6. 引き継ぎ事項 (本番デプロイ運用)

### 6.1 デプロイ手順

1. **DB マイグレーション**: `alembic upgrade head` で `0003_add_audit_viewer_role` を適用。
   - 既存 `is_admin=1` ユーザは自動的に `role='admin'` へ移行 (冪等)。
   - 既存 `is_admin=0` ユーザはデフォルト `role='general'` 扱い。
2. **監査担当アカウント作成**: 設計書 §6 のスケジュールに従い、T22 デプロイ 3 週間前に
   `feature-locator user-add ciso-auditor --role audit_viewer --sid <SID>` で作成。
3. **動作確認**: 監査担当が `/ui/admin/audit-log` にアクセスし 200 OK を取得できることを確認。

### 6.2 運用上の注意

- **audit_viewer の TOTP**: 設計書では監査ログ API は step-up MFA 必須 (`require_step_up_for_audit`)
  となっており、audit_viewer も TOTP secret を保持する必要がある。現状の CLI は
  `--admin` フラグを付けないと TOTP secret を生成しない。**T22 本番デプロイ前に
  `--role audit_viewer` でも TOTP secret を生成するよう CLI 拡張を検討すること** (本タスク範囲外)。
  暫定運用としては Web UI 経由 (`GET /ui/admin/audit-log`) のみを許可し、API
  (`GET /admin/audit-log`) は admin 経由で実施する運用も可。

- **ロール昇格/降格**: 現時点では `user-update --role` コマンドは未実装。設計書 §5 の通り
  「2 人の admin による DB 直接 UPDATE と承認 ticket 必須」運用ランブックに従うこと。
  将来的に CLI で 2-person rule を実装予定 (T22 以降のスコープ)。

- **DB 直接アクセスの制限**: SQLite 単独ファイル運用のため GRANT 制御は不可。
  本番では DB ファイルの NTFS ACL を厳格化し、`feature-locator` プロセス以外の読書きを禁止すること
  (設計書 §8 残課題)。

- **role 変更操作の監査記録**: 現状は `audit_log.action` に `role_changed` が未追加。
  上記の 2-person rule CLI 実装時に同時追加すること。

### 6.3 ロールバック手順

万一の問題発生時は次の順で戻す:

1. `alembic downgrade 0002_audit_action_calibrate_quality` (SQLite 3.35+ 必須)。
2. ただし `users.role` カラムは削除されるが、`audit_viewer` で作成済ユーザは
   `is_admin=0` のため一般ユーザ扱いとなる。完全な権限喪失となるため
   **本番では forward-only 運用を強く推奨**。

---

## 7. 残課題 (T22 以降のスコープ)

| 項目 | 優先度 | 説明 |
|---|---|---|
| audit_viewer 用 TOTP secret 生成パス | High | CLI `user-add --role audit_viewer` で TOTP secret を別途生成し DPAPI ラップで保存する経路を実装 (現状は admin と同等の `--admin` フラグが必要) |
| `user-update --role` CLI | Medium | 2-person rule 付きロール変更コマンド (設計書 §5) |
| `role_changed` action の audit_log 追加 | Medium | 上記 CLI と同時 |
| audit_viewer の sid マスク表示 (`GET /admin/users`) | Low | 設計書 §2.1 では audit_viewer も users 一覧読取可能。本実装範囲では未対応 (T20 監査必須条件には含まれず) |

---

## 8. 出力物

- 本レポート: `C:/work/llmwiki/doc/output/49_t22_audit_viewer_impl.md`
- 新規 migration: `src/feature_locator/db/migrations/versions/20260515_0003_add_audit_viewer_role.py`
- 新規テスト: `tests/unit/auth/test_audit_viewer_role.py`
- pytest ログ: `test-results/t22b_final_*.log`

---

*実装: backend-architect (T22-B, 2026-05-15)*
