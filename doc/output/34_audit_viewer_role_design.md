# audit_viewer ロール設計書 (R2-N-3 / T22 前必須)

- 作成日: 2026-05-15
- 対象実装: T22 (本番デプロイ前)
- 関連: `doc/output/32_code_quality_review_t19_t20_round2.md` R-5
- 既存実装の関連: `src/feature_locator/api/deps.py` `require_step_up`、`require_admin`

---

## 1. 背景

Round 1/2 DR で「監査ログ閲覧 API が admin + step-up 必須」のままになっており、
**非 admin で監査担当 (audit officer / 情報セキュリティ室メンバ)** が監査ログを
閲覧する正規経路が存在しない。第三者独立監査 (R2-N-2) を実施する際、監査担当に
admin 権限を一時付与する運用は職務分掌違反となるため、**読み取り専用の
`audit_viewer` ロールを実装する** ことが T22 前の必須条件となる。

---

## 2. ロール定義

### 2.1 権限スコープ

| 操作 | admin | audit_viewer | viewer (一般) |
|---|---|---|---|
| GET /api/v1/audit/* | ✅ (step-up 必須) | ✅ (step-up 必須) | ❌ |
| GET /api/v1/audit/verify | ✅ | ✅ | ❌ |
| POST /api/v1/audit/purge | ✅ | ❌ | ❌ |
| POST /api/v1/users | ✅ | ❌ | ❌ |
| PATCH /api/v1/users/{id} | ✅ | ❌ | ❌ |
| GET /api/v1/users | ✅ | ✅ (sid のみマスク表示) | ❌ |
| POST /api/v1/admin/* | ✅ | ❌ | ❌ |
| GET /api/v1/search | ✅ | ✅ | ✅ (ACL 適用) |
| GET /api/v1/ask | ✅ | ❌ | ✅ |

要点:
- **書込操作は完全禁止** (audit-purge / user-add / dict-edit など)。
- **監査ログ閲覧は step-up 必須** (TOTP 再認証)。admin と同等のセッション格上げ要件。
- **一般機能** (search) は許容、`ask` は LLM 利用ポリシーから除外 (社内ガイドライン)。

### 2.2 DB スキーマ拡張

`users.is_admin INTEGER NOT NULL DEFAULT 0` を `users.role TEXT NOT NULL DEFAULT 'viewer'`
に置換するのではなく、**`users.role` カラムを追加して併存** させる移行が推奨される
(後方互換)。

```sql
-- alembic migration (T22 直前)
ALTER TABLE users
  ADD COLUMN role TEXT NOT NULL DEFAULT 'viewer'
  CHECK (role IN ('admin', 'audit_viewer', 'viewer'));

-- 既存 is_admin=1 を role='admin' に移行 (一回限り)
UPDATE users SET role = 'admin' WHERE is_admin = 1;
```

`is_admin` は当面残し、新規コードは `role` を優先する。

---

## 3. API ガード実装

### 3.1 新規依存関数

`src/feature_locator/api/deps.py` に以下を追加:

```python
async def require_audit_role(
    session: Annotated[SessionDTO, Depends(get_current_session)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> SessionDTO:
    """admin または audit_viewer のいずれかであることを要求する (R2-N-3)。"""
    role = await container.user_admin_service.get_role(session.user_id)
    if role not in ("admin", "audit_viewer"):
        raise ForbiddenError(detail="audit role required")
    return session


async def require_step_up_for_audit(
    session: Annotated[SessionDTO, Depends(require_audit_role)],
) -> SessionDTO:
    """audit role + step-up を組み合わせた合成依存。"""
    if not session.stepped_up:
        raise StepUpRequired()
    return session
```

### 3.2 ハンドラ書き換え

`src/feature_locator/api/handlers/audit.py` の依存を
`require_step_up` (admin 限定) → `require_step_up_for_audit` (admin OR audit_viewer)
に置き換える。

---

## 4. UI 制限

- 管理画面のサイドメニューで `audit_viewer` には「監査」「ユーザ一覧 (read-only)」のみ表示。
- 「ユーザ追加」「ロール変更」「audit-purge 実行」は **HTML レベルで非表示** + バックエンドで二重チェック。
- 監査ログ画面の **CSV エクスポート** は audit_viewer に許可するが、エクスポート操作自体を `audit_meta_log` に記録する (二重監査)。

---

## 5. 昇格手順

### admin → audit_viewer (ロール降格)

```powershell
feature-locator user-update --username alice --role audit_viewer
```

### audit_viewer → admin (ロール昇格、要既存 admin 2 名承認)

T22 段階では運用ランブックに「**2 人の admin による DB 直接 UPDATE と承認 ticket 必須**」を記載。
将来は 2-person rule を CLI で実装する。

---

## 6. 監査担当アサインフロー

R2-N-2 で選定された監査担当 (社内 CISO 室メンバ案) に対し:

1. T22 デプロイ 3 週間前: 監査担当アカウント作成 (`feature-locator user-add --username ciso-auditor --role audit_viewer`)
2. T22 デプロイ 2 週間前: 監査担当による監査ログ閲覧テスト (50 件サンプル抜き打ち)
3. T22 デプロイ 1 週間前: 監査担当サインオフ (`doc/output/35_third_party_audit_signoff.md` 起票)

---

## 7. テスト計画

`tests/integration/test_audit_viewer_role.py` (T22 で新規) に下記を含める:

| ケース | 期待 |
|---|---|
| audit_viewer で GET /audit (step-up あり) | 200 |
| audit_viewer で GET /audit (step-up なし) | 403 / step_up_required |
| audit_viewer で POST /audit/purge | 403 |
| audit_viewer で POST /users | 403 |
| viewer で GET /audit | 403 |
| admin で GET /audit (step-up あり) | 200 (既存と同じ) |

---

## 8. 残課題 (T22 以降)

- `audit_viewer` 自身が DB 直接アクセスして user テーブルを編集できないよう、DB レベルでの
  GRANT 制御 (SQLite なら別ユーザ運用は不可なので、アプリ層で完全制御)。
- ロール変更操作自体の監査記録 (`role_changed` action を `audit_log.action` CHECK に追加)。
- audit_viewer の TOTP secret も DPAPI ラップ済形式 (R2-C-1 と同条件)。

---

*設計: backend-architect (Round 2 改善対応、実装は T22)*
