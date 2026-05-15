# API 設計書: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント ID | API-001 |
| バージョン | **0.3 (Draft)** |
| 作成日 | 2026-05-14 |
| 出典 | `01_requirements.md` v0.9 / `02_functional_design.md` v0.3 / `04_architecture.md` v0.3 |
| ステータス | DR Iter2 反映済（Critical 2 + Major 7 + Minor 5） |
| 次フェーズ | OpenAPI YAML 実装 / フロント連携 |

## 改訂履歴

| Ver | 日付 | 主な変更 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版。共通仕様 / 21 エンドポイント / OpenAPI schema 抜粋 / 認証フロー / エラーレスポンス / cursor ページング / 監査ログ統合 / テスト戦略を網羅。 |
| **0.2** | 2026-05-14 | **DR Iter1 反映**（system-architect レンズ、Critical 2 + Major 7 + Minor 5）。**Critical**: ①§2.1 / §3.3 に `totp_pending=1` セッションの他 API 拒否仕様を明記（`/auth/totp` `/auth/logout` `/health` 以外は `401 mfa_required`）、②§3.18 自己 TOTP リセット禁止の `access_denied` 統一根拠を明示（NFR-S-07 単一コード方針との整合）。**Major**: ①§2.2 / §5.3 OBO + Cookie 併用エラーを `400 invalid_request` → `403 access_denied` に統一（§6.3 整合）、②§2.3 / §3.6 `meta.total` の定義を「ACL フィルタ後 / `min_score` 通過後 / `limit` 適用前のマッチ件数」と明示、③§2.1 CSRF double-submit の理由（SameSite=Strict 互換性 + Defense in Depth）を明記、④§3.1 `/health` 未認証経路の応答を `{"status":"ok"}` のみに縮退、詳細は認証必須の `?detail=full` クエリで取得する形に変更（UNC 構成数の漏洩防止）、⑤§3 に `GET /openapi.json` を追加（エンドポイント 22 個に）、認証必須・401 応答を明記、⑥§3.18 TOTP プロビジョニング URI の露出を排除し、別エンドポイント `GET /admin/users/{user_id}/totp-provisioning?token=<one-time>` に分離 + one-time token 仕様を §3.18.1 に新設、⑦§3.5 / §5.2 に「step-up TTL は user 単位（session 非依存）、複数タブで共有」を明記。**Minor**: Mi1 `/feature-projects` に cursor 仕様追加、Mi2 §6.1 エラーコード一覧に `cursor 期限切れ → 422 invalid_query` を明記、Mi3 §3.13 `/copy-event` payload の責務分担明文化（サーバが整形）、Mi4 §2.6 in-memory レート制限の再起動時挙動（カウンタリセット容認、PoC 範囲外で Redis 化）、Mi5 §4 OpenAPI `ErrorResponse` を `oneOf` ベースに刷新して `additionalProperties: false` との整合を確保。 |
| **0.3** | 2026-05-14 | **DR Iter2 反映**（security-engineer レンズ、Critical 2 + Major 7 + Minor 5）。**Critical**: ①§3.18.1 `/totp-provisioning` の token + user_id 検証を **constant-time + 単一例外**に統一（タイミング攻撃防御）、②§2.1 / §3.4 CSRF token ローテーション戦略を新設（state-changing 操作後ローテ + logout で明示破棄）。**Major**: ①§7.1 cursor token payload を **AES-GCM 暗号化**に変更（base64 デコードで内部値露出防止、user_id を hash 化）、②§2.6 レート制限の **3 軸 AND**（user_id + IP + session_id）方針を明記、③§3.12 `/ask` embedded mode の **pre-condition 違反時のレスポンス**を明示（`500 internal_error` + audit `pre_condition_failed`）、④§3.5 / §5.2 step-up MFA の **並行リクエスト race condition** 対策（`now` をリクエスト到着時刻で固定、スナップショット評価）を明記、⑤§3.1 `/health` `?detail=full` から `audit_chain_verified` を削除、`/admin/audit-log` 内に移動（改ざん成功確認サイドチャネル排除）、⑥§3.13 `/copy-event` を **format 変換専用** にリファクタ（source_path をリクエストに含め、サーバが file_id 可視性を再検証する原則明示）、⑦§5.2 `record_totp_verification` の **audit enqueue → session 更新の順序**を明示（fail-closed、NFR-S-13 整合）。**Minor**: SEC-Mi1 §3.2 `username` の NFKC 正規化必須、SEC-Mi2 §2.1 `X-Request-Id` のサーバ側バリデーション、SEC-Mi3 §4 OpenAPI `servers[]` を相対 URL `/` に変更（内部 FQDN 漏洩防止）、SEC-Mi4 §3.11 `snippet` の `maxLength: 300` 明記、SEC-Mi5 §2.3 `Cache-Control: no-store` 一律ルールの `/openapi.json` 例外を明記。 |

---

## 0. 目次

1. [概要と設計原則](#1-概要と設計原則)
2. [共通仕様](#2-共通仕様)
   - 2.1 [認証ヘッダ](#21-認証ヘッダsession-cookie--csrf-token)
   - 2.2 [OBO トークン](#22-obo-トークンauthorization-header)
   - 2.3 [共通レスポンスフォーマット](#23-共通レスポンスフォーマット)
   - 2.4 [エラー応答統一](#24-エラー応答統一)
   - 2.5 [cursor pagination](#25-cursor-pagination)
   - 2.6 [レート制限](#26-レート制限)
   - 2.7 [サイドチャネル対策](#27-サイドチャネル対策)
   - 2.8 [監査ログ統合](#28-監査ログ統合)
3. [エンドポイント詳細](#3-エンドポイント詳細)
4. [OpenAPI 3.x スキーマ抜粋](#4-openapi-3x-スキーマ抜粋)
5. [認証フロー詳細](#5-認証フロー詳細)
6. [エラーレスポンス標準](#6-エラーレスポンス標準)
7. [cursor ページング仕様](#7-cursor-ページング仕様)
8. [監査ログ統合](#8-監査ログ統合)
9. [テスト戦略](#9-テスト戦略)
10. [次フェーズ引き継ぎ](#10-次フェーズ引き継ぎ)

---

## 1. 概要と設計原則

### 1.1 本書の位置づけ

- **入力**: 要件 v0.9（FR-01〜34、step-up MFA = FR-34/NFR-S-26/AC-45/AC-46 含む）+ 機能設計 v0.3 + アーキ v0.3
- **出力**: 21 エンドポイントの OpenAPI 3.x 準拠仕様。サーバ実装と OpenAPI YAML 生成の元情報
- **読み手**: API 実装者、フロント実装者、Codex CLI tools/*.py 実装者、QA / セキュリティレビュー担当
- **非スコープ**: 個別画面 UX（Stitch 委譲）、SDK 言語別ラッパ、運用監視 API（運用設計書）

### 1.2 設計原則

| # | 原則 | 反映ポイント |
|---|---|---|
| 1 | **RESTful 設計** | リソース指向 URL、HTTP メソッドのセマンティクス遵守、stateless (Cookie / OBO トークンに限る) |
| 2 | **OpenAPI 3.x 準拠** | `openapi: 3.1.0`、components / schemas で再利用、`/openapi.json` で配信（認証必須） |
| 3 | **版管理戦略** | URL に版番号を含めない（`/api/v1/...` 不採用）。**内容変更のみ Server header と changelog で告知**、破壊的変更時のみ `/api/v2/...` を新設し旧版を 12 ヶ月並走 |
| 4 | **認証フロー** | セッション Cookie（HttpOnly+Secure+SameSite=Strict）+ X-CSRF-Token（double-submit）+ TOTP MFA（管理者）+ step-up MFA（管理者の機微操作） |
| 5 | **HTTPS 8443 固定** | LAN 内のみ、自己署名 or 内部 CA。HTTP リダイレクトは存在しない（fail-closed） |
| 6 | **Defense in Depth** | API ミドルウェア（AuthN/AuthZ/Audit/EgressGuard）→ Application 層 → AccessControlledRepository → DB の 4 層で認可検証 |
| 7 | **Fail Closed** | 認可情報取得不能時は **常に拒否**（503）。ACL ストア障害は全エンドポイント 503 |
| 8 | **サイドチャネル抑制** | 応答時間 p95 ≤ 50ms 差、ボディサイズ固定（dummy delay / pad）、ファセット件数も可視集合限定 |

### 1.3 用語

| 用語 | API レイヤでの定義 |
|---|---|
| **要求ユーザ** | 認証済セッションの所有者、または OBO トークンで委譲された元ユーザ |
| **可視範囲** | `AccessControlledRepository.get_visible_file_ids(sid)` が返す Bitmap |
| **OBO トークン** | `Authorization: OBO <session_token>` で渡される委譲セッショントークン |
| **step-up MFA** | 機微操作（管理者の権限変更系 + 監査ログ閲覧）の直前に TOTP を再入力させ、過去 5 分以内に入力済の場合は省略する Re-Authentication 機構 |

---

## 2. 共通仕様

### 2.1 認証ヘッダ（Session Cookie + CSRF Token）

#### Cookie

| 名前 | 属性 | 内容 |
|---|---|---|
| `session_id` | HttpOnly, Secure, SameSite=Strict, Path=/ | 32B random hex。`sessions.session_id` に対応 |
| `csrf_token` | Secure, SameSite=Strict, Path=/ | 32B random hex。double-submit 用（HttpOnly 不要） |

- セッション TTL は既定 8 時間（要件 NFR-S-05 範囲、設定値 `auth.session_ttl_seconds=28800`）
- TTL 切れは `401 unauthenticated`、自動延長なし（明示的な再ログイン）
- Cookie 改ざんは `token_hash`（HMAC over session_id）の検証で検知（NFR-S-05）

#### CSRF Token

- **double-submit cookie 方式**: Cookie の `csrf_token` と、`X-CSRF-Token` ヘッダの値が一致する場合のみ通過
- 適用対象: 全 POST / PATCH / DELETE エンドポイント
- GET / HEAD は不要（副作用なしの原則）
- 不一致 / 欠如時は `403 access_denied`（**ACL 拒否と同一コードで返す**ことで存在/不在の差分露出を防ぐ。詳細は §6）

**CSRF Token のローテーション戦略（DR2-C2）**:

| トリガ | 動作 |
|---|---|
| ログイン成功 | 新規 `csrf_token` を発行 + Set-Cookie |
| **state-changing 操作後**（POST/PATCH/DELETE 成功時） | `csrf_token` をローテーション、レスポンス Set-Cookie で更新 |
| ログアウト | `session_id` + `csrf_token` の **両方を明示的に invalidate**（Set-Cookie で expires=過去日時） |
| step-up MFA 通過 | `csrf_token` をローテーション（権限昇格時の盗難リスク低減） |
| 8 時間定期 | `csrf_token` ローテーション（XSS で盗まれた token の生存時間制限） |

**理由**: XSS で `csrf_token` を一度盗まれても、state-changing 操作後にローテーションされるため、攻撃者は token を更新し続けない限り CSRF 攻撃を継続できない。HttpOnly でない cookie の弱点を補う。

**なぜ SameSite=Strict と併用するか（DR1-M3）**:

| 防御層 | 防御範囲 | 限界 |
|---|---|---|
| `SameSite=Strict` cookie | クロスサイト POST から cookie を送らせない | ① レガシーブラウザ未対応、② 同一サイト内サブドメインからの XHR は送信される、③ TLS termination proxy が `SameSite` 属性を剥がす設定不具合の可能性 |
| `X-CSRF-Token` double-submit | クロスサイト JS が Cookie 値を読めない（HttpOnly 不要）+ ヘッダを偽装できない（CORS preflight） | 単独だと subdomain takeover で破られる |

両方併用することで **片方が破られても他方で防げる Defense in Depth**。実装者は片方の省略を許容してはならない（NFR-S 単一防御線禁止）。

#### totp_pending セッションの制御（DR1-C1）

**ログイン直後 / TOTP 未入力の管理者セッション**（`sessions.totp_pending=1`）は、**以下のエンドポイント以外を呼ぶと `401 mfa_required` を返す**:

| 許可 | 拒否 |
|---|---|
| `POST /auth/totp` | `/admin/*` 全て |
| `POST /auth/logout` | `/search-feature` 等の検索系 |
| `GET /health` | `/ask` |
|  | `/wiki/*` |

- AuthN ミドルウェアが `session.totp_pending == 1` を検出した時点で、許可リスト外なら早期 401 を返却
- このチェックは AC-06.1 ネガティブパス（「ログイン時 TOTP 未入力で `POST /admin/users` を叩くと 401」）の物理的保証
- TOTP 入力成功で `totp_pending=0` 遷移、以後は通常のセッションとして全 API へアクセス可能

#### ヘッダ命名規約

| ヘッダ | 用途 | 必須性 |
|---|---|---|
| `X-CSRF-Token` | CSRF トークン | POST/PATCH/DELETE で必須 |
| `Authorization: OBO <token>` | OBO トークン（Codex CLI / tools/*.py） | OBO 利用時のみ |
| `X-Client-Type` | クライアント識別（`browser` / `cli` / `tools_py`） | 任意（監査ログに記録）。**`^[a-z_]{1,32}$`** バリデーション必須 |
| `X-Request-Id` | クライアント発行のリクエスト ID（トレース用） | 任意。**`^[a-zA-Z0-9-]{1,64}$`** バリデーション必須（DR2-Mi2、log injection 防止）。サーバ側で受信値が空・無効ならば UUID4 を生成して上書き |

### 2.2 OBO トークン（Authorization header）

```
Authorization: OBO <session_token>
```

- `tools/search_feature.py` などの CLI スクリプトが、ユーザのセッション Cookie の代わりに送る Bearer 風トークン
- サーバ側で `OboTokenResolver` が `session_token` → `user_sid` に解決（§5.3 シーケンス）
- **サービストークン単独でのアクセスは禁止**（AC-05a.1）。OBO ヘッダが付与されていない CLI からのアクセスは `401 unauthenticated`
- OBO トークンは Cookie と **排他**: 両方付いていた場合は **`403 access_denied`**（DR1-M1、§6 単一コード方針整合。攻撃者が Cookie を捏造して OBO の権限昇格を狙う経路を fail-closed で遮断）。AuthZ ミドルウェアが冒頭で検出
- OBO トークンの TTL はセッションの TTL に従う（独自 TTL を持たない、改ざん防止は token_hash で担保）

### 2.3 共通レスポンスフォーマット

#### 成功レスポンス（2xx）

```json
{
  "data": { ... },
  "meta": {
    "total": 200,
    "has_more": true,
    "next_cursor": "opaque-token-xxxx",
    "elapsed_ms": 312
  }
}
```

- `data`: エンドポイント個別のペイロード
- `meta.total`: 結果総数。**正確な定義（DR1-M2）**: 「ACL フィルタ後 / `min_score` 通過後 / `limit` 適用 **前** のマッチ件数」。可視外リソースは一切カウントしない（AC-07.1 整合）。`limit` で切り取られたページの件数ではなく、全マッチ集合のサイズ
- `meta.has_more`: cursor で次ページ取得可能か
- `meta.next_cursor`: 次ページ用の opaque token、最終ページは `null`
- `meta.elapsed_ms`: サーバ側計測の処理時間（サイドチャネル抑制のため pad 後の値）

#### エラーレスポンス（4xx / 5xx）

```json
{
  "error": "access_denied"
}
```

- フィールド数固定: 通常は `error` のみ（§6 で例外）
- `error` は §6.1 の固定コード集合の値のみ
- 内部情報（パス、ファイル名、user_id）は **絶対に含めない**（NFR-S-07）

#### Content-Type

- リクエスト: `application/json` 必須（GET の query string は除く）
- レスポンス: `application/json; charset=utf-8` 固定
- バイナリ配信（evidence の thumbnail 等）は将来拡張、PoC ではテキストのみ

#### HTTP ヘッダ

| ヘッダ | 値 / 方針 |
|---|---|
| `Content-Type` | `application/json; charset=utf-8` |
| `Cache-Control` | `no-store` 固定（個人情報を含む可能性）。**例外**: `/openapi.json` のみ `max-age=300, private` + ETag を併用（DR2-Mi5、頻繁な fetch を抑止） |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` |
| `X-Total-Count` | **付与しない**（cursor pagination で代替、サイドチャネル抑制） |
| `Server` | **付与しない**（サーバソフトウェア露出回避） |

### 2.4 エラー応答統一

§6 に詳述。サマリ:

| HTTP | エラーコード | 発生条件 |
|---|---|---|
| 400 | `invalid_request` | バリデーション失敗、リクエスト形式不正 |
| 401 | `unauthenticated` | セッション無し / 期限切れ / OBO 不正 |
| 401 | `mfa_required` | ログイン時 TOTP 未入力 |
| 401 | `step_up_mfa_required` | 管理者操作時の step-up TTL 超過（FR-34） |
| 403 | `access_denied` | ACL 拒否 / SID 未マップ / OBO 不正経路 / CSRF 失敗（**単一コードに統一**） |
| 404 | `not_found` | 可視ユーザに対するリソース不在のみ（不可視ファイル指定は 403） |
| 422 | `invalid_query` | クエリパラメータの型・範囲違反（バリデーション詳細別） |
| 429 | `rate_limited` | レート超過。`Retry-After` ヘッダのみ追加 |
| 500 | `internal_error` | 不明なサーバエラー（汎用） |
| 500 | `answer_validation_failed` | LLM post-condition 違反（AC-05b.3） |
| 503 | `service_unavailable` | ACL ストア障害 / audit queue full |

### 2.5 cursor pagination

#### リクエストパラメータ

| パラメータ | 型 | 既定値 | 範囲 | 説明 |
|---|---|---|---|---|
| `limit` | int | 20 | 1〜100 | 1 ページあたり最大件数 |
| `cursor` | string | null | opaque | 前ページレスポンスの `next_cursor` をそのまま渡す |

#### レスポンス（meta 内）

```json
{
  "meta": {
    "total": 200,
    "has_more": true,
    "next_cursor": "eyJ2IjoxLCJrIjoiMTcxNTY3MDAwMC0xMjMifQ.HMAC256",
    "limit": 20
  }
}
```

- `next_cursor`: HMAC 署名付き opaque token（§7 詳細）
- 有効期限: 発行時刻から 5 分（`cursor.ttl_seconds=300`）
- 期限切れ cursor は `422 invalid_query`（**404 ではなく**、cursor の存在/不在を露出しない）
- ACL 変動下でも次ページの整合性を保つため、cursor は `(last_seen_score, last_seen_id)` を内包（行 base ではなく値 base）

### 2.6 レート制限

| カテゴリ | 制限 | 適用先 | 超過時 |
|---|---|---|---|
| 一般ユーザ（read） | **60 req/min/user** | `/search-feature` `/similar-features` `/impact-analysis` `/feature-projects` `/folder-profile` `/evidence` `/wiki/*` | 429 + `Retry-After: 60` |
| 一般ユーザ（write 系） | **30 req/min/user** | `/copy-event` `/auth/logout` | 同上 |
| `/api/v1/ask`（LLM 経由、Web UI 互換 `/ask` も同枠） | **10 req/min/user** | embedded モード時の Azure 呼出を制限 | 同上 |
| 管理者 | **120 req/min/user** | `/admin/*` 全体 | 同上 |
| 未認証 | **20 req/min/ip** | `/auth/login` `/auth/totp` `/health` | 同上 |
| `/auth/login` 失敗 | **5 連続失敗で 15 分ロック** | username 単位（`users.failed_login_count`） | 401 `locked_out` |

- カウンタは asyncio in-memory（プロセス内）、PoC では Redis 等を使わない（NFR-O 単一プロセス前提）
- レート制限ヘッダ: `X-RateLimit-Limit` / `X-RateLimit-Remaining` / `Retry-After` を付与
- ただし `X-RateLimit-*` は **認証済リクエストのみ**（未認証時は付与しないことで列挙攻撃を防ぐ）

**3 軸 AND カウント（DR2-M2）**:

| 軸 | 制限 | 適用 |
|---|---|---|
| `user_id` 単位 | §2.6 の表（60 / 30 / 10 / 120 req/min） | 認証済リクエスト全般 |
| `ip_address` 単位 | 200 req/min/ip | 全リクエスト（未認証含む、IP rotation 攻撃の上限） |
| `session_id` 単位 | user_id 制限と同値 | 認証済リクエスト |

- 評価ロジック: `min(remaining_user, remaining_ip, remaining_session)` を `X-RateLimit-Remaining` で返す。**いずれか 0 で 429**
- 攻撃シナリオ防御: 攻撃者が連続ログインで複数 session を取得しても、`user_id` 軸でブロック。IP rotation でも `user_id` 軸が同値ならブロック
- session 分離: ログアウト → 新ログインの正規利用は session_id が変わるが user_id は同じなので user_id 軸のカウンタが継続適用される

**in-memory レート制限の弊害（DR1-Mi4）**:
- **プロセス再起動でカウンタリセット**: 攻撃者が再起動を誘発できれば制限突破可能。ただし PoC では Windows Service として `feature-locator-svc` 単一プロセスで稼働、再起動は管理者操作に限定されるため許容
- **本番昇格時の方針**: Redis または SQLite テーブル `rate_limit_state` への外出しを ADR で別途検討（運用設計書に引き継ぎ）
- **失敗ログイン 5 回ロック**は `users.failed_login_count` を DB 永続化しているため再起動でリセットされない（NFR-S-05 物理担保）

### 2.7 サイドチャネル対策

| 観点 | 実装 |
|---|---|
| **応答時間正規化** | dummy delay middleware（§FD §10.3.1）で `target_ms = p50 + 50ms` に padding |
| **応答時間 p95 差** | ≤ 50ms（NFR-S-17、AC-02.3） |
| **ボディサイズ正規化** | エラーレスポンスは全て 1 KB 以内、フィールド数固定 |
| **ヘッダ正規化** | `Server` / `X-Powered-By` / `X-Total-Count` を **常に付与しない** |
| **件数情報** | `total` / `facets[*]` は要求ユーザの可視集合限定（不可視リソースをカウントしない、AC-07.1） |
| **cursor 値** | HMAC 署名により改ざん検知、ペイロード内容は内部値のみ（user_id を漏洩しない、§7） |
| **403/404 統一** | 不可視リソースアクセスは **必ず 403**。404 は「可視ユーザに対するリソース不在」のみ |
| **エラーコード重複** | `SidUnmapped` / `AccessDenied` / `InvalidObo` / `CsrfFailed` を全て `access_denied` に集約（§6.1 ERROR_MAP） |

### 2.8 監査ログ統合

- **全リクエスト** が `audit_log` に enqueue される（AuditMiddleware、§FD §7）
- enqueue は API レスポンス前に同期で行い、永続化は非同期 writer タスクが 100ms 間隔で drain
- enqueue 失敗（キュー満杯）時は **`503 service_unavailable`** を返す（fail-closed、AC-42b）
- 記録項目（成功・失敗問わず）:

| フィールド | 例 |
|---|---|
| `user_id` | 42（未認証は NULL） |
| `sid` | `S-1-5-21-...` |
| `action` | `search` / `ask` / `admin_user_add` / `step_up_mfa_required` 等 |
| `resource_type` | `file` / `feature` / `folder` / `user` |
| `resource_id` | 数値 ID |
| `allowed` | 0/1 |
| `via_obo` | 0/1 |
| `query_hash` | SHA-256(query)、平文クエリは保存しない |
| `ip_address` | クライアント IP |
| `prev_hash` / `row_hash` | hash chain（NFR-S-13） |
| `ts` | UTC ms |
| `error_code` | エラー時のみ |

- **hash chain**: `row_hash = SHA-256(prev_hash || canonical_fields)`、改ざんで連鎖が破綻
- **外部 anchor sync**: 60 秒ごとに内部 LAN 内の anchor 先へ `last_row_hash` を同期（NFR-S-13）
- **マスキング**: `query_hash` で平文を保存しない、ファイルパスは `resource_id` で代替（NFR-S-14）

---

## 3. エンドポイント詳細

エンドポイント一覧（**23 個**、v0.2 で `/openapi.json` と `/admin/users/{user_id}/totp-provisioning` を追加）:

| # | メソッド | パス | 用途 | 認証 | step-up |
|---|---|---|---|---|---|
| 1 | GET | `/health` | ヘルスチェック（最小情報） | 不要 | 不要 |
| 2 | POST | `/auth/login` | ログイン | 不要 | 不要 |
| 3 | POST | `/auth/totp` | TOTP 入力（管理者） | session（totp_pending） | 不要 |
| 4 | POST | `/auth/logout` | ログアウト | session | 不要 |
| 5 | POST | `/auth/step-up` | step-up MFA TOTP 入力 | session（管理者） | n/a |
| 6 | GET | `/search-feature` | 機能名検索 | session / OBO | 不要 |
| 7 | GET | `/similar-features` | 類似機能 | session / OBO | 不要 |
| 8 | GET | `/impact-analysis` | 影響範囲調査 | session / OBO | 不要 |
| 9 | GET | `/feature-projects` | プロジェクト横断 | session / OBO | 不要 |
| 10 | GET | `/folder-profile` | フォルダ説明 | session / OBO | 不要 |
| 11 | GET | `/evidence` | 根拠スニペット | session / OBO | 不要 |
| 12 | POST | `/api/v1/ask` | 自然文質問（v1 名前空間） | session / OBO | 不要 |
| 12b | POST | `/ask` | 自然文質問（Web UI / HTMX 互換、HTML partial 返却） | session（Cookie 必須） | 不要 |
| 13 | POST | `/copy-event` | パスコピー監査 | session | 不要 |
| 14 | GET | `/admin/users` | ユーザ一覧 | session（管理者） | 不要 |
| 15 | POST | `/admin/users` | ユーザ登録 | session（管理者） | **必要** |
| 16 | PATCH | `/admin/users/{user_id}` | ユーザ更新 | session（管理者） | **必要** |
| 17 | POST | `/admin/users/{user_id}/disable` | ユーザ無効化 | session（管理者） | **必要** |
| 18 | POST | `/admin/users/{user_id}/totp-reset` | TOTP リセット要求（one-time token 発行） | session（管理者） | **必要** |
| 18b | GET | `/admin/users/{user_id}/totp-provisioning` | TOTP Provisioning QR の HTML 配信（**DR1-M6 新規**） | session（管理者）+ one-time token | **必要** |
| 19 | GET | `/admin/audit-log` | 監査ログ閲覧 | session（管理者） | **必要** |
| 20 | GET | `/wiki/features/{feature_id}` | 機能 Wiki 配信 | session / OBO | 不要 |
| 21 | GET | `/wiki/folders/{folder_id}` | フォルダ Wiki 配信 | session / OBO | 不要 |
| 22 | GET | `/openapi.json` | OpenAPI 仕様配信（**DR1-M5 新規**） | session 必須（is_admin 不問） | 不要 |

### 3.1 GET /health

- **目的**: 監視ツール向け、サービス到達確認（NFR-M-02）
- **認証**: 不要（最小情報モード） / `?detail=full` 指定時は **session 必須**（DR1-M4）
- **レート制限**: 20 req/min/ip（未認証扱い）
- **リクエスト（Query）**: `detail` (enum: `min` (default) / `full`)

#### 最小情報モード（未認証可）

未認証経路で叩かれる可能性があるため、構成情報を一切漏らさない:

- **レスポンス 200**:

```json
{"data": {"status": "ok"}, "meta": {}}
```

- **レスポンス 503**: `{"error": "service_unavailable"}`（DB / ACL ストア障害時）

#### 詳細モード（`?detail=full`、認証必須）

監視ダッシュボード / 管理者向け。`session` 必須で `is_admin` 不問:

- **レスポンス 200**:

```json
{
  "data": {
    "status": "ok",
    "version": "0.3.0",
    "checks": {
      "db": "ok",
      "acl_store": "ok",
      "scanner_last_run": 1715670000000,
      "target_roots": [
        {"label": "team-A", "path_hash": "abcd1234", "status": "ok"},
        {"label": "team-B", "path_hash": "efgh5678", "status": "unreachable"}
      ],
      "audit_queue_depth": 12
    }
  },
  "meta": {}
}
```

- **レスポンス 401**: `{"error": "unauthenticated"}`（`?detail=full` を未認証で叩いた場合）
- **DR2-M5 補足**: 以前の v0.2 では `audit_chain_verified` を含めていたが、攻撃者が監査ログ改ざんの成否を確認するサイドチャネルになるため **削除**。chain verification は `GET /admin/audit-log` のレスポンス内（管理者かつ step-up 通過済のみアクセス可能）に移動
- **サイドチャネル**: `path_hash` は SHA-256(target_root.path) で UNC パスを秘匿（NFR-S-25）。`target_roots[]` の **配列長そのもの**も UNC 構成数を示すサイドチャネルだが、認証済セッション内であれば情報露出許容

### 3.2 POST /auth/login

- **目的**: 自前認証によるログイン（NFR-S-05）
- **認証**: 不要
- **レート制限**: 20 req/min/ip + 5 失敗で 15 分ロック（username 単位）
- **リクエスト**:

```json
{
  "username": "alice",
  "password": "<plaintext>",
  "csrf_token": "<32B hex from cookie>"
}
```

| フィールド | 制約 |
|---|---|
| `username` | 1〜64 文字、ASCII printable のみ。**サーバ側で NFKC 正規化を適用**してから DB クエリ（DR2-Mi1、Unicode 正規化攻撃防御） |
| `password` | 1〜256 文字、UTF-8。Argon2id 検証前に NFKC 正規化（パスワード比較の一貫性） |
| `csrf_token` | 32B hex |

- **レスポンス 200（一般ユーザ）**:

```json
{
  "data": {
    "user_id": 42,
    "display_name": "Alice",
    "is_admin": false,
    "next": null
  },
  "meta": {}
}
```

Set-Cookie: `session_id=<hex>; HttpOnly; Secure; SameSite=Strict`

- **レスポンス 200（管理者、TOTP 必須）**:

```json
{
  "data": {
    "user_id": 7,
    "display_name": "Eve",
    "is_admin": true,
    "next": "totp_required"
  },
  "meta": {}
}
```

session_id は **未確定状態**（`totp_pending=1`）でセットされ、`POST /auth/totp` 完了まで他 API は 401 `mfa_required`

- **レスポンス 401**: `{"error": "unauthenticated"}`（credential 不正）
- **レスポンス 401**: `{"error": "locked_out", "locked_until": 1715670900000}`（NFR-S-05 5 連続失敗）
- **レスポンス 403**: `{"error": "access_denied"}`（CSRF 失敗、`users.status='disabled'`）
- **レスポンス 422**: `{"error": "invalid_request"}`（フィールド型不正）

### 3.3 POST /auth/totp

- **目的**: 管理者ログイン時の TOTP 入力（FR-14、AC-06.1）
- **認証**: `totp_pending=1` の session 必須（通常の session_id Cookie + CSRF）
- **DR1-C1 補足**: `totp_pending=1` セッションは `/auth/totp` / `/auth/logout` / `/health` 以外を呼ぶと `401 mfa_required`。これは AC-06.1 ネガティブパスの物理的保証（§2.1 「totp_pending セッションの制御」を参照）
- **リクエスト**:

```json
{"code": "123456"}
```

- **レスポンス 200**: `{"data": {"granted": true}, "meta": {}}`、session の `totp_pending=0` に遷移、`last_totp_at`/`step_up_verified_at` を更新
- **レスポンス 401**: `{"error": "invalid_totp", "remaining_attempts": 2}`（FD §6.5 形状踏襲）
- **レスポンス 403**: `{"error": "locked_out", "locked_until": ...}`（3 連続失敗）

### 3.4 POST /auth/logout

- **目的**: セッション破棄
- **認証**: session 必須
- **リクエスト**: なし（CSRF Token は header / cookie）
- **レスポンス 204**: 空ボディ
- **Set-Cookie**（DR2-C2 明示的破棄）:
  - `session_id=; HttpOnly; Secure; SameSite=Strict; Path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT`
  - `csrf_token=; Secure; SameSite=Strict; Path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT`（**csrf_token も明示的に破棄**、未破棄だと次セッションへ漏洩）
- **DB 副作用**: `sessions` テーブルから対象行を **DELETE**（論理削除ではなく物理削除、メモリ削減）
- 監査ログ: `action='logout'`

### 3.5 POST /auth/step-up

- **目的**: 管理者の機微操作前 TOTP 再入力（FR-34、NFR-S-26、AC-45/AC-46）
- **認証**: session 必須（is_admin=1）
- **レート制限**: 管理者枠 120 req/min、3 連続失敗でロック（lockout_threshold）
- **TTL のスコープ（DR1-M7）**: `last_totp_at` は **user 単位** で管理（`sessions.last_totp_at`、機能設計 §4.10 整合）。同一ユーザの **複数タブ / 複数 session_id で TTL を共有**。タブ A で step-up 通過 → 4 分以内ならタブ B でも再入力不要
- **rolling 非採用**: 操作実行時に `last_totp_at` を更新しない（NFR-S-26 固定 TTL 維持）
- **並行リクエスト race condition 対策（DR2-M4）**:
  - `verify_grace(user_id, now)` で使う `now` は **リクエスト到着時刻** で固定（`now = request.received_at = clock.now()` を AuthN ミドルウェアで一度だけ取得）
  - 複数並行リクエストが 4:59 秒 + ε に到達した場合、各リクエストは自分の固定 `now` で判定、結果が分裂しない
  - 機能設計 §4.10 / AC-46 境界仕様（300.000 秒 ≤ TTL は grace 内）と整合
  - 実装ガイド: `StepUpService.verify_grace(user_id, now)` のシグネチャに `now: float` を必ず渡す（`clock.now()` の内部呼出を禁止）
- **リクエスト**:

```json
{"code": "123456"}
```

- **レスポンス 200**:

```json
{
  "data": {
    "granted": true,
    "remaining_seconds": 300,
    "last_totp_at": 1715670000000
  },
  "meta": {}
}
```

- **レスポンス 401**: `{"error": "invalid_totp", "remaining_attempts": 2}`
- **レスポンス 403**: `{"error": "locked_out", "locked_until": 1715670900000}`
- **レスポンス 403**: `{"error": "access_denied"}`（is_admin=0 が誤って叩いた場合）

### 3.6 GET /search-feature

- **目的**: 機能名検索（FR-08、US-01、AC-01）
- **認証要件**: session 必須、OBO 可
- **レート制限**: 60 req/min/user
- **リクエスト（Query）**:

| パラメータ | 型 | 必須 | 既定 | 範囲 |
|---|---|---|---|---|
| `query` | string | ◎ | - | 1〜200 文字、UTF-8 NFC 正規化必須 |
| `limit` | int | - | 20 | 1〜100 |
| `cursor` | string | - | null | opaque |
| `facet` | string (array) | - | [] | `project_label` / `period` / `file_type` / `feature_category` の組合せ |
| `facet_value` | string (array) | - | [] | ファセット絞り込み値、`facet` と同じ index で対応 |
| `sort` | enum | - | `relevance` | `relevance` / `updated_desc` / `updated_asc` |
| `min_score` | float | - | 0.3 | 0〜1.0 |

- **レスポンス 200**: `data.files[]` と `data.facets`、`meta.total`/`has_more`/`next_cursor`

```json
{
  "data": {
    "files": [
      {
        "file_id": 123,
        "source_path": "\\\\10.100.100.100\\work\\design\\A機能_設計_v3.xlsx",
        "target_root_label": "team-A",
        "project_label": "team-A",
        "representative_file": true,
        "variants": [{"file_id": 122, "source_path": "..._v2.xlsx"}],
        "variants_total": 2,
        "score": 0.82,
        "score_components": {"tfidf": 0.7, "recency": 0.9, "folder_kind": 1.0, "project_relevance": 0.5},
        "snippet": "...A機能の処理は...",
        "matched_via": "canonical",
        "modified_at": 1700000000000,
        "classifier_category": "design",
        "warnings": []
      }
    ],
    "facets": {
      "project_label": {"team-A": 80, "team-B": 50, "archive-2025": 70},
      "period":        {"2024": 30, "2025": 170},
      "file_type":     {".xlsx": 100, ".md": 100},
      "feature_category": {"requirements": 40, "design": 80, "implementation": 50, "test": 30, "other": 0}
    }
  },
  "meta": {
    "total": 200,
    "has_more": true,
    "next_cursor": "eyJ2IjoxLCJrIjp7InMiOjAuODIsImlkIjoxMjN9fQ.<hmac>",
    "limit": 20,
    "elapsed_ms": 312
  }
}
```

- **レスポンス 401**: `{"error": "unauthenticated"}`（AC-01.1）
- **レスポンス 403**: `{"error": "access_denied"}`（SID 未マップ、AC-06.3）
- **レスポンス 422**: `{"error": "invalid_query"}`（query 長違反、不正な facet 値）
- **レスポンス 429**: `{"error": "rate_limited"}` + `Retry-After: 60`
- **レスポンス 503**: `{"error": "service_unavailable"}`（ACL ストア障害、Fail Closed）
- **サイドチャネル**: facet 件数は要求ユーザ可視範囲のみ。AC-02.3 互換の応答時間正規化（p95 ≤ 50ms 差）。`total` は可視集合限定（不可視ファイルの存在を漏らさない）

### 3.7 GET /similar-features

- **目的**: 類似機能（両方可視のみ、AC-02、FR-09）
- **認証**: session 必須、OBO 可
- **レート制限**: 60 req/min/user
- **リクエスト（Query）**:

| パラメータ | 型 | 必須 | 既定 | 範囲 |
|---|---|---|---|---|
| `feature` | int (feature_id) | ◎ | - | 1〜2^31 |
| `limit` | int | - | 20 | 1〜50 |
| `cursor` | string | - | null | opaque |

- **レスポンス 200**:

```json
{
  "data": {
    "feature_id": 42,
    "canonical_name": "A機能",
    "similar": [
      {"feature_id": 47, "canonical_name": "B機能", "score": 0.81, "via": "cooccurrence"}
    ]
  },
  "meta": {"total": 1, "has_more": false, "next_cursor": null}
}
```

- **レスポンス 403**: `{"error": "access_denied"}`（要求機能が不可視、AC-02.3 サイドチャネル抑制のため `404` ではなく `403`）
- **レスポンス 422**: `feature` 型不正
- **サイドチャネル**: 不可視機能は `similar[]` に含まれず、件数・スコアも漏らさない（AC-02.1/2.3）

### 3.8 GET /impact-analysis

- **目的**: 影響範囲調査（FR-29、US-07、AC-07）
- **認証**: session 必須、OBO 可
- **レート制限**: 60 req/min/user
- **リクエスト（Query）**:

| パラメータ | 型 | 必須 | 既定 | 範囲 |
|---|---|---|---|---|
| `feature` | int | ◎ | - | 1〜2^31 |
| `limit_per_category` | int | - | 20 | 1〜100 |
| `cursor` | string | - | null | opaque |
| `include_archived` | bool | - | false | - |

- **レスポンス 200**:

```json
{
  "data": {
    "feature_id": 42,
    "canonical_name": "A機能",
    "co_occurring_features": [
      {"feature_id": 47, "canonical_name": "B機能", "score": 0.81, "reason": "same_file:5, same_folder:3"}
    ],
    "categorized": {
      "requirements":   [{"file_id": 201, "source_path": "...", "score": 0.9}],
      "design":         [],
      "implementation": [],
      "test":           [],
      "other":          []
    },
    "archived": []
  },
  "meta": {"has_more": false, "next_cursor": null, "elapsed_ms": 540}
}
```

- **レスポンス 403**: `{"error": "access_denied"}`（要求機能が不可視）
- **レスポンス 422**: `feature` 型不正、`limit_per_category` 範囲外
- **性能**: 1 万ファイル温時 p95 ≤ 600ms（AC-07.6）
- **サイドチャネル**: `same_file:N` / `same_folder:M` は要求ユーザの可視集合に限定したカウント（AC-07.1）

### 3.9 GET /feature-projects

- **目的**: プロジェクト横断（FR-30、US-08、AC-08.4）
- **認証**: session 必須、OBO 可
- **リクエスト（Query、DR1-Mi1 で cursor 追加）**:

| パラメータ | 型 | 必須 | 既定 | 範囲 |
|---|---|---|---|---|
| `feature` | int | ◎ | - | - |
| `sort` | enum | - | `last_modified_desc` | `last_modified_desc` / `first_seen_asc` |
| `limit` | int | - | 20 | 1〜100 |
| `cursor` | string | - | null | opaque（§7） |

- **レスポンス 200**:

```json
{
  "data": {
    "feature_id": 42,
    "projects": [
      {"project_label": "team-A", "first_seen": 1700000000000, "last_modified": 1715000000000, "file_count": 12}
    ]
  },
  "meta": {"total": 1, "has_more": false, "next_cursor": null}
}
```

- **レスポンス 403**: 要求機能不可視時
- **サイドチャネル**: `file_count` は要求ユーザ可視範囲のみ（AC-08.1 整合）

### 3.10 GET /folder-profile

- **目的**: フォルダ説明（FR-10、US-03）
- **認証**: session 必須、OBO 可
- **リクエスト（Query）**: `folder_id` (int, required) または `path` (string, UNC/local, required) のいずれか
- **レスポンス 200**:

```json
{
  "data": {
    "folder_id": 9,
    "folder_path": "\\\\10.100.100.100\\work\\design",
    "folder_type": "design",
    "is_old_archive": false,
    "representative_file": {"file_id": 123, "source_path": "..."},
    "feature_summary": [{"feature_id": 42, "mention_count": 12}],
    "warnings": []
  },
  "meta": {}
}
```

- **レスポンス 403**: フォルダ不可視（US-03 AC）
- **レスポンス 422**: パス形式不正

### 3.11 GET /evidence

- **目的**: 根拠スニペット（FR-11）
- **認証**: session 必須、OBO 可
- **リクエスト（Query）**: `file_id` (int, required), `feature_id` (int, optional, スニペット位置のヒント)
- **レスポンス 200**:

```json
{
  "data": {
    "file_id": 123,
    "snippets": [
      {"text": "...A機能...", "position": 1024, "matched_terms": ["A機能"]}
    ],
    "source_path": "\\\\10.100.100.100\\work\\design\\A機能_設計_v3.xlsx",
    "warnings": []
  },
  "meta": {}
}
```

- **`snippets[].text` の制約（DR2-Mi4）**: **UTF-8 で 300 文字以下**（AC-01.4）、超過時は末尾 `…` で切詰。OpenAPI スキーマで `maxLength: 300` 強制
- **レスポンス 403**: `{"error": "access_denied"}`（AC-01.3、ファイル不可視）
- **レスポンス 422**: `file_id` 不正

### 3.12 POST /api/v1/ask

- **目的**: 自然文質問（FR-22、US-04、US-05）。v1 API 名前空間（DR Round 1 C-2 / R2-M-3）。
- **認証**: session 必須、OBO 可
- **CSRF**: `X-CSRF-Token` ヘッダ必須（Cookie session 経由時）。Web UI は `fl_csrf` Cookie の平文 token を HTMX 経由でヘッダに付与する（R2-C-3）。
- **互換エンドポイント**: `POST /ask` は Web UI / HTMX 連携用に残置し、HTML partial（`partials/llm_response.html.j2`）を返す。JSON API クライアントは `/api/v1/ask` を利用すること。
- **レート制限**: **10 req/min/user**（LLM コスト保護）
- **リクエスト**:

```json
{
  "question": "A 機能の所在を教えて",
  "mode": "embedded"
}
```

| フィールド | 制約 |
|---|---|
| `question` | 1〜2000 文字、UTF-8 NFC |
| `mode` | `external` / `embedded`（既定は config の `llm.default_mode`） |

- **レスポンス 200（external）**:

```json
{
  "data": {
    "mode": "external",
    "answer_template": "関連ファイル:\n- ...\n類似機能:\n- ...",
    "sources": [{"file_id": 123, "source_path": "...", "snippet": "..."}]
  },
  "meta": {}
}
```

- **レスポンス 200（embedded）**:

```json
{
  "data": {
    "mode": "embedded",
    "answer": "<LLM 生成文>",
    "sources": [{"file_id": 123, "source_path": "...", "snippet": "..."}],
    "validated": true
  },
  "meta": {}
}
```

- **レスポンス 500（pre-condition 違反、DR2-M3）**: `{"error": "internal_error"}`
  - **発生条件**: embedded mode で内部検索結果の `file_ids` / `feature_ids` の中に **要求ユーザの可視範囲外が混入** している場合（AC-05b.2 pre-condition 検証）
  - Azure OpenAI への送信を **行わず** に 500 を返す
  - audit_log に `action='ask'` `allowed=false` `error_code='pre_condition_failed'` を記録
  - **回答破棄**: 内部検索結果も含めて全て破棄、リトライしない
  - **クライアント露出**: `pre_condition_failed` と `answer_validation_failed` は別エラーコードを使わず、**両方とも `internal_error`**（攻撃者にどの段階で失敗したか漏らさない）
- **レスポンス 500（post-condition 違反）**: `{"error": "answer_validation_failed"}`（AC-05b.3、Azure 呼出後の回答検証失敗、回答全体破棄、リトライ禁止）
- **レスポンス 503**: `{"error": "service_unavailable"}`（Azure OpenAI 到達不能）
- **サイドチャネル**: embedded mode で pre/post 違反時、応答時間 pad で正規化、audit_log 記録

### 3.13 POST /copy-event

- **目的**: パスコピー監査記録 + format 変換（FR-28、US-09、AC-32）
- **認証**: session 必須（OBO 不可、CLI からはコピー UI を持たないため）
- **責務分担（DR2-M6 改訂）**: 「クライアントが既に検索結果で受け取った情報」のみ扱う。新規情報源にしない:
  - クライアントは `file_id` + クライアントが既に保持する `source_path_hash`（SHA-256(source_path)）を送信
  - サーバは `file_id` の可視性を **再検証** し、DB から source_path を取り出し、`SHA-256(source_path) == source_path_hash` を constant-time 比較で確認
  - 一致しなければ `403 access_denied`（攻撃者が任意 `file_id` を試行する経路を遮断）
  - 形式変換のみ実施し、payload を返す
- **リクエスト**:

```json
{
  "file_id": 123,
  "source_path_hash": "abcd1234...",
  "format": "unc"
}
```

| フィールド | 制約 |
|---|---|
| `file_id` | int, required |
| `source_path_hash` | string, 64 hex chars (SHA-256 hex), required（DR2-M6） |
| `format` | enum: `unc` / `mapped_drive` / `hyperlink_md` |

- **レスポンス 200**:

```json
{
  "data": {
    "payload": "\\\\10.100.100.100\\work\\design\\A機能_v3.xlsx",
    "format": "unc",
    "warnings": []
  },
  "meta": {}
}
```

- **レスポンス 403**: ファイル不可視 / `source_path_hash` 不一致時（XSS 経由の探索を遮断）
- **副作用**: `audit_log.action='copy'` を記録
- **XSS リスク緩和**: 検索結果に既に source_path を含む以上、`/copy-event` は新たな情報源にならない。クライアントが既に知る情報のみを扱うことで攻撃面を縮小（CSP `connect-src 'self'` と組合せ）

### 3.14 GET /admin/users

- **目的**: ユーザ一覧（管理者）
- **認証**: session 必須（is_admin=1）
- **step-up**: **不要**（参照のみ）
- **リクエスト（Query）**: `limit` (default 20), `cursor`, `status` (active/disabled/locked)
- **レスポンス 200**:

```json
{
  "data": {
    "users": [
      {"user_id": 42, "username": "alice", "display_name": "Alice", "is_admin": false, "status": "active", "sid": "S-1-5-21-...", "created_at": 1700000000000}
    ]
  },
  "meta": {"total": 50, "has_more": true, "next_cursor": "..."}
}
```

- **レスポンス 403**: 一般ユーザがアクセス時

### 3.15 POST /admin/users

- **目的**: ユーザ登録（FR-13、US-06、AC-06）
- **認証**: session 必須（is_admin=1）
- **step-up**: **必要**（FR-34、`auth.step_up_required_actions` に `admin_user_add` 含む）
- **リクエスト**:

```json
{
  "username": "bob",
  "display_name": "Bob",
  "sid": "S-1-5-21-...",
  "password": "<initial>",
  "is_admin": false
}
```

- **レスポンス 201**:

```json
{
  "data": {
    "user_id": 99,
    "status": "active",
    "acl_warmup_eta_ms": 30000
  },
  "meta": {}
}
```

- **レスポンス 401**: `{"error": "step_up_mfa_required", "action": "admin_user_add", "retry_after": 0}`（AC-45）
- **レスポンス 409**: `{"error": "invalid_request"}`（username/sid 重複、`409` を `400` 系で統一する流儀。明示的に `invalid_request` を返す）
- **レスポンス 422**: SID 形式不正

### 3.16 PATCH /admin/users/{user_id}

- **目的**: ユーザ属性更新（display_name / is_admin の昇降格 / password reset）
- **認証**: session 必須（is_admin=1）
- **step-up**: **必要**
- **リクエスト**: 部分更新（指定フィールドのみ）

```json
{
  "display_name": "Bob T.",
  "is_admin": true
}
```

- **レスポンス 200**: 更新後のユーザ情報
- **レスポンス 401**: `step_up_mfa_required`
- **レスポンス 404**: `{"error": "not_found"}`（管理者には user 存在確認許可、可視性は管理者ロール）

### 3.17 POST /admin/users/{user_id}/disable

- **目的**: ユーザ無効化（status='disabled'）
- **認証**: session 必須（is_admin=1）
- **step-up**: **必要**
- **リクエスト**: なし
- **レスポンス 200**: `{"data": {"user_id": 99, "status": "disabled"}, "meta": {}}`
- **副作用**: 該当 user の全 session を即時破棄

### 3.18 POST /admin/users/{user_id}/totp-reset

- **目的**: TOTP シークレット再発行の **トリガ**（FR-13、紛失時）
- **DR1-M6 変更**: 旧 v0.1 で `totp_uri` をレスポンス JSON に返していたが、ブラウザ履歴 / プロキシログ / DevTools / 監査ログ等への露出リスクが高い。v0.2 で **2 段階に分離**:
  1. `POST /admin/users/{user_id}/totp-reset` → サーバが新 TOTP secret を DB 更新（DPAPI 暗号化済）、**one-time provisioning token** を発行（TTL 5 分、用途固定）
  2. `GET /admin/users/{user_id}/totp-provisioning?token=<one-time>` → HTML 配信（`Cache-Control: no-store, no-cache`、`Referrer-Policy: no-referrer`）で Provisioning QR を表示。**JSON で TOTP secret を露出しない**
- **認証**: session 必須（is_admin=1）
- **step-up**: **必要**
- **リクエスト**: なし
- **レスポンス 200**:

```json
{
  "data": {
    "user_id": 99,
    "provisioning_token": "<32B hex one-time token>",
    "provisioning_url": "/admin/users/99/totp-provisioning?token=<one-time>",
    "expires_at": 1715670300000
  },
  "meta": {}
}
```

- **副作用**:
  - 管理者自身に対しては実行禁止（`403 access_denied`、自己ロックアウト防止）
  - `audit_log.action='admin_totp_reset'` 記録（resource_type='user'、resource_id=user_id）
  - 旧 TOTP secret は **即座に無効化**（次のログイン試行は失敗）

#### 3.18.1 GET /admin/users/{user_id}/totp-provisioning（DR1-M6 新規）

- **目的**: TOTP Provisioning QR の HTML 配信（JSON 経由の露出回避）
- **認証**: session 必須（is_admin=1）+ クエリ `token` が `/totp-reset` で発行された one-time token と一致
- **step-up**: **必要**
- **リクエスト（Query）**: `token` (string, required, 32B hex one-time token)
- **レスポンス 200 (Content-Type: text/html)**:

```html
<!DOCTYPE html>
<html><head>
  <meta http-equiv="Cache-Control" content="no-store, no-cache, must-revalidate">
  <meta name="referrer" content="no-referrer">
</head><body>
  <h1>TOTP Provisioning for user_id=99</h1>
  <img src="data:image/png;base64,..." alt="TOTP QR">
  <p>Secret (manual entry): JBSWY3DPEHPK3PXP</p>
  <p>このページは表示後に再アクセス不可。スクリーンショット禁止。</p>
</body></html>
```

- **レスポンス ヘッダ**: `Cache-Control: no-store`、`Referrer-Policy: no-referrer`、`X-Frame-Options: DENY`
- **レスポンス 403**: token 不一致 / token 失効 / 別 user_id への悪用 / step-up 未通過
- **token 検証の constant-time + 単一例外（DR2-C1）**:
  - 検証は **1 つの combined check** で実施: `hmac.compare_digest(token, stored_token) AND token_user_id == url_user_id AND now < expires_at`
  - **タイミング攻撃防御**: いずれの失敗ケースも同一の `AccessDenied` 例外 + 同一の応答時間 pad（§2.7）
  - エラー差分（token 不一致 vs user_id 不一致）を応答時間 / レスポンスサイズで区別可能にしない
  - 内部ログには詳細な失敗理由を記録（運用時のデバッグ用）、API レスポンスは統一 `403 access_denied`
- **副作用**:
  - 表示直後に **token を消費**（DB から削除、ワンタイム性確保）
  - `audit_log.action='admin_totp_reset'` `error_code='provisioning_viewed'` 記録
- **セキュリティ**: HTML 経由配信により、ブラウザ DevTools での履歴記録が JSON より制限される。Service Worker での盗聴も CSP `default-src 'self'` でブロック

### 3.19 GET /admin/audit-log

- **目的**: 監査ログ閲覧（FR-19、US-06）
- **認証**: session 必須（is_admin=1）
- **step-up**: **必要**（FR-34 v0.9 拡張、`admin_audit_view`）
- **リクエスト（Query）**: `cursor`, `limit` (default 50, max 200), `action` (filter), `user_id` (filter), `from_ts`, `to_ts`
- **レスポンス 200**:

```json
{
  "data": {
    "entries": [
      {
        "audit_id": 1024,
        "user_id": 42,
        "sid": "S-1-5-21-...",
        "action": "search",
        "resource_type": "file",
        "resource_id": 123,
        "allowed": true,
        "via_obo": false,
        "query_hash": "abcd...",
        "ip_address": "10.0.0.1",
        "ts": 1715670000000,
        "error_code": null,
        "row_hash": "..."
      }
    ],
    "chain_verified": true
  },
  "meta": {"has_more": true, "next_cursor": "..."}
}
```

- **レスポンス 401**: `step_up_mfa_required`
- **副作用**: 監査ログ閲覧自体も `action='admin_audit_view'` で記録（自己参照）

### 3.20 GET /wiki/features/{feature_id}

- **目的**: 機能 Wiki の Markdown 配信（FR-12）
- **認証**: session 必須、OBO 可
- **リクエスト**: パスパラメータのみ
- **レスポンス 200**:

```json
{
  "data": {
    "feature_id": 42,
    "rendered_html": "<h1>A機能</h1>...",
    "raw_markdown": "# A機能\n...",
    "updated_at": 1715670000000
  },
  "meta": {}
}
```

- **レスポンス 403**: 機能不可視
- **レスポンス 404**: Wiki ファイル未生成（管理者向け、可視機能限定）

### 3.21 GET /wiki/folders/{folder_id}

- 同様に folder の Wiki。形状は §3.20 と同じ。

### 3.22 GET /openapi.json（DR1-M5 新規）

- **目的**: OpenAPI 3.1 仕様の配信（API 探索 / SDK 自動生成用）
- **認証**: **session 必須**（`is_admin` 不問、公開しない方針 = 攻撃面縮小）
- **レート制限**: 一般枠 60 req/min/user
- **リクエスト**: なし
- **レスポンス 200 (Content-Type: application/json)**:

```json
{
  "openapi": "3.1.0",
  "info": {"title": "Feature Locator API", "version": "0.2.0"},
  "servers": [...],
  "components": {...},
  "paths": {...}
}
```

- **レスポンス 401**: `{"error": "unauthenticated"}`（未認証アクセス）
- **キャッシュ**: クライアント側 5 分、サーバ側 ETag 付与（仕様変更時は ETag が変わる）
- **副作用**: `audit_log.action='search'` `resource_type='openapi'`（軽量、特別 action を新設しない）
- **理由**: 公開すると `/admin/*` の存在 / `step_up_mfa_required` の存在 / cursor schema / OBO 仕様などの内部構造が露出。LAN 内であっても認証必須化することで偵察コストを上げる

---

## 4. OpenAPI 3.x スキーマ抜粋

`/openapi.json` で配信。認証必須（公開しない、攻撃面縮小）。

```yaml
openapi: 3.1.0
info:
  title: Feature Locator API
  version: 0.3.0
  description: |
    Feature Locator backend API. 認証必須、HTTPS 8443 固定。
    詳細仕様は 03_api_design.md v0.3 を参照。
# DR2-Mi3: 内部 FQDN を漏らさないため相対 URL に変更
servers:
  - url: /
    description: 同一オリジン（LAN 内 HTTPS:8443）
components:
  securitySchemes:
    sessionCookie:
      type: apiKey
      in: cookie
      name: session_id
    csrfHeader:
      type: apiKey
      in: header
      name: X-CSRF-Token
    oboToken:
      type: http
      scheme: OBO
      bearerFormat: opaque
  schemas:
    # DR1-Mi5: 条件付き properties と additionalProperties:false の矛盾を解消するため
    # oneOf ベースの discriminator スキーマに変更
    ErrorResponse:
      oneOf:
        - $ref: '#/components/schemas/ErrorBase'
        - $ref: '#/components/schemas/ErrorStepUp'
        - $ref: '#/components/schemas/ErrorInvalidTotp'
        - $ref: '#/components/schemas/ErrorLockedOut'
      discriminator:
        propertyName: error
        mapping:
          invalid_request:          '#/components/schemas/ErrorBase'
          unauthenticated:          '#/components/schemas/ErrorBase'
          mfa_required:             '#/components/schemas/ErrorBase'
          access_denied:            '#/components/schemas/ErrorBase'
          not_found:                '#/components/schemas/ErrorBase'
          invalid_query:            '#/components/schemas/ErrorBase'
          rate_limited:             '#/components/schemas/ErrorBase'
          internal_error:           '#/components/schemas/ErrorBase'
          answer_validation_failed: '#/components/schemas/ErrorBase'
          service_unavailable:      '#/components/schemas/ErrorBase'
          step_up_mfa_required:     '#/components/schemas/ErrorStepUp'
          invalid_totp:             '#/components/schemas/ErrorInvalidTotp'
          locked_out:               '#/components/schemas/ErrorLockedOut'
    ErrorBase:
      type: object
      required: [error]
      additionalProperties: false
      properties:
        error:
          type: string
          enum:
            - invalid_request
            - unauthenticated
            - mfa_required
            - access_denied
            - not_found
            - invalid_query
            - rate_limited
            - internal_error
            - answer_validation_failed
            - service_unavailable
    ErrorStepUp:
      type: object
      required: [error, action, retry_after]
      additionalProperties: false
      properties:
        error: { type: string, const: step_up_mfa_required }
        action: { type: string }
        retry_after: { type: integer, minimum: 0 }
    ErrorInvalidTotp:
      type: object
      required: [error, remaining_attempts]
      additionalProperties: false
      properties:
        error: { type: string, const: invalid_totp }
        remaining_attempts: { type: integer, minimum: 0 }
    ErrorLockedOut:
      type: object
      required: [error, locked_until]
      additionalProperties: false
      properties:
        error: { type: string, const: locked_out }
        locked_until: { type: integer, format: int64 }
    Meta:
      type: object
      properties:
        total: { type: integer, minimum: 0 }
        has_more: { type: boolean }
        next_cursor: { type: [string, "null"] }
        limit: { type: integer }
        elapsed_ms: { type: number }
    SearchResultFile:
      type: object
      required: [file_id, source_path, score, representative_file]
      properties:
        file_id: { type: integer, format: int64 }
        source_path: { type: string }
        target_root_label: { type: string }
        project_label: { type: string }
        representative_file: { type: boolean }
        variants:
          type: array
          items:
            type: object
            properties:
              file_id: { type: integer }
              source_path: { type: string }
        variants_total: { type: integer }
        score: { type: number, minimum: 0, maximum: 1 }
        score_components:
          type: object
          properties:
            tfidf: { type: number }
            recency: { type: number }
            folder_kind: { type: number }
            project_relevance: { type: number }
        snippet: { type: string, maxLength: 300 }
        matched_via: { type: string, enum: [canonical, alias, body] }
        modified_at: { type: integer, format: int64 }
        classifier_category:
          type: string
          enum: [requirements, design, implementation, test, other]
        warnings:
          type: array
          items: { type: string, enum: [archived] }
    SearchResponse:
      type: object
      required: [data, meta]
      properties:
        data:
          type: object
          properties:
            files:
              type: array
              items: { $ref: '#/components/schemas/SearchResultFile' }
            facets:
              type: object
              properties:
                project_label: { type: object, additionalProperties: { type: integer } }
                period:        { type: object, additionalProperties: { type: integer } }
                file_type:     { type: object, additionalProperties: { type: integer } }
                feature_category: { type: object, additionalProperties: { type: integer } }
        meta: { $ref: '#/components/schemas/Meta' }
    SimilarFeature:
      type: object
      properties:
        feature_id: { type: integer }
        canonical_name: { type: string }
        score: { type: number }
        via: { type: string, enum: [cooccurrence, alias, embedding] }
    ImpactResponse:
      type: object
      properties:
        data:
          type: object
          properties:
            feature_id: { type: integer }
            canonical_name: { type: string }
            co_occurring_features:
              type: array
              items:
                type: object
                properties:
                  feature_id: { type: integer }
                  canonical_name: { type: string }
                  score: { type: number }
                  reason: { type: string }
            categorized:
              type: object
              properties:
                requirements:   { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
                design:         { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
                implementation: { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
                test:           { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
                other:          { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
            archived: { type: array, items: { $ref: '#/components/schemas/SearchResultFile' } }
        meta: { $ref: '#/components/schemas/Meta' }
    AskRequest:
      type: object
      required: [question]
      properties:
        question: { type: string, minLength: 1, maxLength: 2000 }
        mode: { type: string, enum: [external, embedded] }
    AskResponse:
      type: object
      properties:
        data:
          type: object
          properties:
            mode: { type: string, enum: [external, embedded] }
            answer: { type: string }
            answer_template: { type: string }
            sources: { type: array, items: { type: object } }
            validated: { type: boolean }
        meta: { $ref: '#/components/schemas/Meta' }
security:
  - sessionCookie: []
    csrfHeader: []
  - oboToken: []
paths:
  /search-feature:
    get:
      summary: 機能名検索
      parameters:
        - in: query
          name: query
          required: true
          schema: { type: string, minLength: 1, maxLength: 200 }
        - in: query
          name: limit
          schema: { type: integer, minimum: 1, maximum: 100, default: 20 }
        - in: query
          name: cursor
          schema: { type: string }
        - in: query
          name: facet
          schema:
            type: array
            items: { type: string, enum: [project_label, period, file_type, feature_category] }
          style: form
          explode: true
        - in: query
          name: sort
          schema: { type: string, enum: [relevance, updated_desc, updated_asc], default: relevance }
      responses:
        '200':
          description: 検索結果
          content:
            application/json:
              schema: { $ref: '#/components/schemas/SearchResponse' }
        '401':
          description: 未認証
          content:
            application/json:
              schema: { $ref: '#/components/schemas/ErrorResponse' }
        '403':
          description: ACL 拒否 / SID 未マップ / CSRF 失敗（統一コード）
        '422':
          description: クエリ不正
        '429':
          description: レート超過
        '503':
          description: ACL ストア障害
  /api/v1/ask:
    post:
      summary: 自然文質問 (JSON API, v1)
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/AskRequest' }
      responses:
        '200':
          description: 回答
          content:
            application/json:
              schema: { $ref: '#/components/schemas/AskResponse' }
        '500':
          description: answer_validation_failed
  # 他エンドポイントは §3 同形
```

完全 YAML は別ファイル `openapi/feature_locator.yaml` で管理し、CI で `redocly lint` を必須化する。本書はその抜粋を保持する。

---

## 5. 認証フロー詳細

### 5.1 ログインシーケンス（TOTP 含む）

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as API Server
  participant DB as SQLite
  participant AUD as AuditQueue

  B->>API: GET / (未認証)
  API-->>B: 302 → /login
  B->>API: GET /login
  API-->>B: 200 (login page) + Set-Cookie csrf_token
  B->>API: POST /auth/login {username, password, csrf_token}<br/>X-CSRF-Token: <値>
  API->>DB: SELECT users WHERE username=? AND status='active'
  API->>API: Argon2id.verify(password, hash)
  alt 一般ユーザ
    API->>DB: INSERT sessions (totp_pending=0)
    API->>AUD: enqueue(action='login', allowed=true)
    API-->>B: 200 {next:null} + Set-Cookie session_id
  else 管理者
    API->>DB: INSERT sessions (totp_pending=1)
    API-->>B: 200 {next:'totp_required'} + Set-Cookie session_id
    B->>API: POST /auth/totp {code}<br/>Cookie: session_id<br/>X-CSRF-Token
    API->>API: pyotp.verify(code, totp_secret)
    API->>DB: UPDATE sessions SET totp_pending=0,<br/>last_totp_at=now, step_up_verified_at=now
    API->>AUD: enqueue(action='totp_verified')
    API-->>B: 200 {granted:true}
  end
```

**Cookie 属性**:
- `HttpOnly`: JS からの読取禁止
- `Secure`: HTTPS のみ送信
- `SameSite=Strict`: CSRF 対策の第一層
- `Path=/`: 全エンドポイント共通

### 5.2 step-up MFA シーケンス（管理者の機微操作、DR2-M4/M7 反映）

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as API
  participant SU as StepUpService
  participant DB as SQLite
  participant AUD as AuditQueue

  Note over B,DB: 管理者は既にログイン済（last_totp_at=T0）
  B->>API: POST /admin/users (T0+6 min)
  API->>API: now = clock.now() で **固定**（並行 race 対策、DR2-M4）
  API->>SU: verify_grace(user_id, now=T0+6min)
  SU->>DB: SELECT last_totp_at FROM sessions
  SU-->>API: False (300 秒超過)
  API->>AUD: enqueue(action='step_up_mfa_required', allowed=false)
  API-->>B: 401 {"error":"step_up_mfa_required","action":"admin_user_add","retry_after":0}
  B->>B: step-up モーダル表示
  B->>API: POST /auth/step-up {code}
  API->>API: pyotp.verify(code, totp_secret)
  Note over API,AUD: DR2-M7: audit enqueue 失敗時は session 更新もロールバック<br/>fail-closed 原則（NFR-S-13）
  API->>AUD: enqueue(action='totp_verified', allowed=true)
  alt audit enqueue 成功
    API->>SU: record_totp_verification(user_id, now)
    SU->>DB: UPDATE sessions SET last_totp_at=now, step_up_verified_at=now
    API-->>B: 200 {granted:true, remaining_seconds:300}
  else AuditQueueFull
    API-->>B: 503 {"error":"service_unavailable"}
    Note over API: session 更新を行わない<br/>ユーザは grace 外のまま、再試行で復帰
  end
  B->>API: POST /admin/users (再試行)
  API->>API: now = clock.now() で **固定**
  API->>SU: verify_grace(user_id, now)
  SU-->>API: True (4 sec 経過のみ)
  API->>DB: INSERT users
  API->>AUD: enqueue(action='admin_user_add', allowed=true)
  API-->>B: 201 UserResponse
```

**race 対策の実装ガイド**:
- AuthN ミドルウェアが `request.state.now = clock.now()` を一度だけ計算
- 全ハンドラ・全サービスはこの `request.state.now` を引数で受け取る
- `clock.now()` の重複呼出禁止（ハンドラ内で再取得しない）
- `StepUpService.verify_grace(user_id, now: float)` のシグネチャは `now` を必須引数化

**audit-first 原則（DR2-M7）**:
- `record_totp_verification` 内では `audit enqueue` を先に行い、成功してから session 更新
- audit enqueue 失敗時は session 更新を中止し、503 を返す
- これにより「session 更新成功 + audit 欠落」の不整合を排除（hash chain 完全性維持）

**境界条件（AC-46）**:

| 経過 | grace 判定 | 動作 |
|---|---|---|
| 0:00:00 | 通過 | 操作実行 |
| 4:59:59 | 通過 | 操作実行 |
| 5:00:00 ちょうど | 通過（`<=` 比較） | 操作実行 |
| 5:00:01 | 拒否 | `401 step_up_mfa_required` |

### 5.3 OBO トークン伝播（Codex CLI 経由）

```mermaid
sequenceDiagram
  participant User as ユーザ Alice
  participant CLI as tools/search_feature.py
  participant Codex as Codex CLI
  participant API as API
  participant AUTHZ as AuthZ Middleware
  participant DB as SQLite

  User->>CLI: python tools/search_feature.py "A機能"
  CLI->>CLI: 環境変数 / keyring から session_token 取得<br/>(事前に Alice がブラウザログイン済)
  CLI->>API: GET /search-feature?query=A機能<br/>Authorization: OBO <session_token>
  API->>AUTHZ: __call__(req)
  AUTHZ->>DB: SELECT user_id, sid FROM sessions WHERE token_hash=HMAC(token)
  AUTHZ->>AUTHZ: UserContext(user_id=Alice, sid=...,<br/>via_obo=true)
  AUTHZ-->>API: ctx
  API->>API: search_app.search(query, ctx)
  API->>DB: SELECT ... WHERE file_id IN<br/>(Alice の可視 Bitmap)
  API-->>CLI: 200 SearchResponse (Alice 可視のみ)
  CLI-->>User: stdout (UTF-8 JSON)
```

**注意**:
- OBO トークンと Cookie が **両方** 付いていた場合は **`403 access_denied`**（DR1-M1、§6 単一コード方針、攻撃者の権限昇格経路を fail-closed で遮断）
- OBO トークンの `via_obo=true` フラグは `audit_log` の `via_obo` 列に必ず記録
- サービストークン単独でのアクセスは存在しない（サーバ自身は元ユーザの委譲なしに DB を読まない、AC-05a.1）
- OBO は **session_token と同じライフサイクル**（独立 TTL を持たない）

---

## 6. エラーレスポンス標準

### 6.1 エラーコード一覧（固定セット）

| code | HTTP | 発生条件 | 由来要件 |
|---|---|---|---|
| `invalid_request` | 400 | リクエスト形式不正、フィールド型違反、Cookie + OBO 併用 | - |
| `unauthenticated` | 401 | セッション無し / 期限切れ / OBO 不正 / `users.status='disabled'` | NFR-S-05 |
| `mfa_required` | 401 | 管理者ログイン時に TOTP 未入力 | FR-14 |
| `step_up_mfa_required` | 401 | 管理者操作時の step-up TTL 超過 | FR-34、NFR-S-26 |
| `invalid_totp` | 401 | TOTP コード不一致 | FR-14 |
| `locked_out` | 401 / 403 | ログイン失敗 5 回 / step-up 失敗 3 回 | NFR-S-05 |
| `access_denied` | 403 | ACL 拒否 / SID 未マップ / OBO 不正経路 / CSRF 失敗 / 自己 TOTP リセット | NFR-S-07 |
| `not_found` | 404 | 可視ユーザに対するリソース不在のみ | - |
| `invalid_query` | 422 | クエリパラメータの型・範囲違反 / cursor 期限切れ / cursor 改ざん / cursor 流用（DR1-Mi2 明記） | NFR-S-07 / §7 |
| `rate_limited` | 429 | レート超過 | - |
| `internal_error` | 500 | 不明なサーバエラー（汎用） | - |
| `answer_validation_failed` | 500 | LLM post-condition 違反 | AC-05b.3 |
| `service_unavailable` | 503 | ACL ストア障害 / audit queue full | NFR-S-12 |

### 6.2 統一フォーマット

```json
{ "error": "<code>" }
```

**例外形（フィールド追加が許される場合）**:

| code | 追加フィールド | 理由 |
|---|---|---|
| `step_up_mfa_required` | `action` (string), `retry_after` (int=0) | UI が再試行する操作種別を判定するため |
| `invalid_totp` | `remaining_attempts` (int) | ユーザに残試行回数を提示（FD §6.5） |
| `locked_out` | `locked_until` (int, UTC ms) | UI に解除予定時刻を表示 |
| `rate_limited` | `Retry-After` ヘッダ | RFC 7231 準拠 |

**情報露出禁止項目**（NFR-S-07）:
- ファイルパス、ファイル名、ユーザ名、user_id、SID
- スタックトレース、内部例外メッセージ
- ファセット件数（不可視リソース由来のもの）

### 6.3 403 と 404 の統一（最重要）

**原則**: 不可視リソースに対するアクセスは **必ず 403 `access_denied`**。404 を返してよいのは「**可視ユーザに対するリソース不在**」のみ。

| シナリオ | 期待レスポンス |
|---|---|
| 不可視 file_id を指定 | **403 access_denied** |
| 不可視 feature_id を指定 | **403 access_denied** |
| 不可視フォルダを指定 | **403 access_denied** |
| 存在しない file_id を指定（管理者以外） | **403 access_denied**（存在/不在を区別しない） |
| 存在しない user_id を管理者が指定 | **404 not_found**（管理者にとっては可視範囲） |
| 存在しない feature Wiki を管理者が指定 | **404 not_found** |
| 期限切れ cursor を指定 | **422 invalid_query**（404 にしない、cursor 存在を漏らさない） |

**実装上の保証**:
- `AccessControlledRepository.has_*_access(...)` が `false` を返した瞬間に例外 `AccessDenied` 送出
- `ERROR_MAP` で `SidUnmapped` / `AccessDenied` / `InvalidObo` / `CsrfFailed` を **全て `(403, 'access_denied')`** に集約
- 応答時間も pad（§7）で正規化、ボディサイズも統一

---

## 7. cursor ページング仕様

### 7.1 cursor token 形式（DR2-M1 改訂、AES-GCM 暗号化）

```
<base64url(nonce || ciphertext || gcm_tag)>
```

v0.2 までは `payload.HMAC` の HMAC 改ざん防止のみだったが、base64 デコードで payload 内の `user_id` / `exp` / `endpoint` が誰でも読めるため、**v0.3 で AES-GCM 認証付き暗号化に変更**。改ざん防止と機密性を両立。

**平文 payload (JSON、暗号化前)**:

```json
{
  "v": 1,
  "k": {"s": 0.82, "id": 123, "ts": 1715670000000},
  "exp": 1715670300000,
  "user_hash": "<SHA-256(user_id || hmac_key) hex 16 chars>",
  "endpoint": "search-feature"
}
```

| フィールド | 説明 |
|---|---|
| `v` | スキーマバージョン |
| `k` | ソートキー（score + id、または ts + id） |
| `exp` | 失効 UTC ms（発行時刻 + 300_000） |
| `user_hash` | `SHA-256(user_id || hmac_key)` の先頭 16 文字（DR2-M1、user_id 直接保管を避ける）。攻撃者が暗号化を破っても user_id を直接取得不可 |
| `endpoint` | 発行元エンドポイント（他エンドポイントへの転用を防ぐ） |

**暗号化アルゴリズム**:
- **アルゴリズム**: AES-256-GCM
- **鍵長**: 32B、DPAPI 暗号化、`state/dict/cursor_aes.dpapi`
- **nonce**: 12B random（リクエストごとに新規生成）
- **AAD**: なし（payload 全体を暗号化）
- **tag 長**: 16B
- **エンコード**: `base64url(nonce || ciphertext || tag)`

**ローテーション**: 90 日ごと、grace 1 時間で新旧 2 鍵検証（HMAC 鍵と同周期）

### 7.2 鍵管理（DR2-M1 改訂）

- AES-256-GCM 鍵長: 32B
- 保管: DPAPI 暗号化、`state/dict/cursor_aes.dpapi`
- ローテーション: 90 日ごと（`cursor_aes_key_rotated` audit event）
- ローテーション中は新旧 2 鍵で検証（grace 1 時間）

### 7.3 検証アルゴリズム（DR2-M1 改訂）

```python
def verify_cursor(token: str, user_id: int, endpoint: str, now: int) -> CursorPayload:
    try:
        raw = base64url_decode(token)
        nonce, ciphertext, tag = raw[:12], raw[12:-16], raw[-16:]
        # AES-GCM 復号 + 認証タグ検証（改ざんがあればここで例外）
        payload_bytes = aes_gcm_decrypt(key, nonce, ciphertext, tag)
        payload = json.loads(payload_bytes)
        expected_user_hash = sha256(str(user_id).encode() + hmac_key).hexdigest()[:16]
        # constant-time compare
        if not hmac.compare_digest(payload['user_hash'], expected_user_hash):
            raise InvalidQuery()  # 他ユーザの cursor
        if payload['exp'] < now:
            raise InvalidQuery()  # 期限切れ
        if payload['endpoint'] != endpoint:
            raise InvalidQuery()  # 別エンドポイント
        return payload
    except (ValueError, json.JSONDecodeError, KeyError, CryptoError):
        raise InvalidQuery()
```

- 全失敗ケースで **同一の `InvalidQuery` 例外** → `422 invalid_query`（具体的な失敗理由を漏らさない）
- AES-GCM 認証タグ検証で改ざんを物理的に検出（HMAC 別途検証不要）

### 7.4 ACL 変動下での安定性

- cursor は `(last_seen_score, last_seen_id)` を持つ（行 base の `OFFSET` ではなく値 base のキーセット pagination）
- 次ページクエリは `WHERE (score, id) < (last_seen_score, last_seen_id)`
- ACL 変動でユーザの可視集合が変わっても、フィルタは新しい Bitmap で再評価され、cursor は単に「再開点」として機能する
- 結果として「前ページで見えていた行が次ページで消える」は起こり得るが、これは **正しい振る舞い**（ACL 変動の即時反映、NFR-R-04）

### 7.5 cursor サイドチャネル対策（DR2-M1 改訂）

- payload 全体を AES-GCM で暗号化することで、base64 デコードしても内部値が見えない
- `user_id` は直接保管せず `SHA-256(user_id || hmac_key)` の先頭 16 文字を `user_hash` として保管。暗号鍵が漏洩しても user_id が復元できない（hmac_key は別管理）
- 鍵漏洩耐性: AES 鍵と hmac_key の **両方** が漏洩しないと user_id 復元不可

---

## 8. 監査ログ統合

### 8.1 全リクエスト記録方針

- `AuditMiddleware` が全リクエストを処理（GET も含む、`/health` のみ除外）
- enqueue タイミング: ハンドラ実行 **直後**（レスポンス送信前）
- enqueue 失敗時は `AuditQueueFull` → `503 service_unavailable`（fail-closed）

### 8.2 hash chain 統合

```
row_hash = SHA-256(prev_hash ||
    str(audit_id) || str(user_id) || sid || action ||
    resource_type || str(resource_id) || str(allowed) ||
    str(via_obo) || query_hash || ip_address || str(ts))
```

- writer は単一タスク（`state/audit/writer.lock` で OS レベル排他、FD2-M5）
- `last_row_hash` は in-memory キャッシュ、毎バッチで DB 取得しない
- anchor sync は 60 秒間隔で内部 LAN 内 anchor 先へ `last_row_hash` 送信（egress を拡大しない、NFR-S-13）

### 8.3 機密マスキング

| 元データ | 監査ログ保存形式 |
|---|---|
| 検索クエリ平文 | `query_hash = SHA-256(query)` |
| ファイルパス | `resource_id` (file_id) のみ。逆引きは管理者の `/admin/audit-log` + ファイル参照権限が必要 |
| password 平文 | **保存しない**（`action='login'` のみ記録、credential 自体は監査ログに乗らない） |
| TOTP コード | **保存しない**（`action='totp_verified'` / `invalid_totp` のみ） |
| LLM 回答全文 | `action='ask'` + `query_hash`、回答本文は監査対象外（NFR-S-14） |

### 8.4 監査ログ閲覧 API（§3.19）の特性

- 監査ログ閲覧自体も監査対象（`action='admin_audit_view'`）
- step-up MFA 必須（FR-34 v0.9 拡張、Insider Threat 対策）
- `chain_verified: true` が false の場合は監査ログ改ざんの可能性、即座にアラート

---

## 9. テスト戦略

### 9.1 OpenAPI 仕様の CI 検証

| 項目 | ツール | 検証内容 |
|---|---|---|
| OpenAPI lint | `redocly lint openapi/feature_locator.yaml` | 構文 / セキュリティ定義 / 命名規約 |
| schema 整合 | `openapi-pydantic` で TypeScript / Python 型生成、サーバ実装と diff | 型ズレ検出 |
| 契約テスト | `schemathesis run` （property-based fuzzing） | 200 / 4xx 経路の網羅、エラー応答形状 |
| breaking change | `openapi-diff` を CI で前バージョンと比較 | 後方互換性検証 |

### 9.2 認可マトリクステスト

- §FD §11.4 の 58 ケース（50 + step-up 8）を API レイヤで実施
- 各エンドポイント × 各認証状態（未認証 / 一般 / 管理者 / OBO） × 各可視性（可視 / 不可視 / 未マップ）の組合せ
- 期待: 全 401 / 403 が **エラーコード `access_denied` / `unauthenticated` の単一値**（差分が漏れない）

### 9.3 サイドチャネルテスト

- §FD §11.5.1 の手順を API レイヤで再実行
- 応答時間 p95 差 ≤ 50ms（AC-02.3）
- ボディサイズ差 ≤ 100 byte（エラーレスポンス）
- `total` / `facets` が機密追加で変動しない
- **DR2 追加観点**:
  - `/totp-provisioning` の `token` 検証で「token 不一致 vs user_id 不一致」の応答時間差 ≤ 50ms
  - cursor 改ざん / 期限切れ / 他ユーザ流用の応答時間差 ≤ 50ms（全て `422 invalid_query` 単一）
  - `/copy-event` の `source_path_hash` 不一致と「file_id 不可視」の応答時間差 ≤ 50ms（両方 `403 access_denied`）
  - `/ask` pre-condition 違反と post-condition 違反の応答時間差を **意図的に大きくしない**（`pre_condition_failed` と `answer_validation_failed` のサイドチャネル抑制）

### 9.4 cursor pagination テスト

- HMAC 改ざん（payload を変更して MAC をそのまま）→ 422
- 期限切れ cursor → 422
- 他ユーザの cursor を流用 → 422
- 別エンドポイントの cursor を流用 → 422
- ACL 変動下での連続ページング → 全件取得が完了する（重複も欠落も許容）

### 9.5 レート制限テスト

- 60 req/min を 61 回叩いて 1 回目の 429 を観察
- `/ask` のみ 10 req/min の独立カウンタ
- `Retry-After` ヘッダの正しさ

### 9.6 step-up MFA E2E

- §FD §11.5.2 の 8 ケースを API レイヤで実施
- `FakeClock` 駆動で TTL 境界（299.999 / 300.000 / 300.001 秒）

---

## 10. 次フェーズ引き継ぎ

### 10.1 OpenAPI YAML 実装フェーズへ

| 項目 | 引き継ぎ内容 |
|---|---|
| 完全 YAML | 本書 §4 を起点に `openapi/feature_locator.yaml` を生成、CI で lint |
| TypeScript 型生成 | `openapi-typescript` でフロント用型を自動生成 |
| Python 型生成 | `datamodel-code-generator` で pydantic モデルを生成、サーバ実装で再利用 |
| エラーコード定数 | `src/feature_locator/api/errors.py` に列挙、ERROR_MAP と同期 |

### 10.2 フロント連携

| 項目 | 引き継ぎ内容 |
|---|---|
| CSRF token | ログイン時 `Set-Cookie csrf_token` を取得し、全 POST/PATCH/DELETE で `X-CSRF-Token` ヘッダに同値を載せる |
| step-up モーダル | `401 step_up_mfa_required` を受けたら `action` 値で再試行用の操作を保持、TOTP 入力後 `POST /auth/step-up` → 元操作再試行 |
| cursor pagination | `meta.next_cursor` を保持し、無限スクロール / 「次へ」ボタンで再送 |
| Wiki Markdown | `data.rendered_html` を `dangerouslySetInnerHTML` で表示（XSS 注意、CSP 必須） |

### 10.3 残オープン論点

| ID | 論点 | 暫定 |
|---|---|---|
| API-Q-01 | `/openapi.json` を認証必須にすべきか公開すべきか | **認証必須**（攻撃面縮小、本書 §3.22 / §4） |
| API-Q-02 | OBO トークンの独立 TTL を持つべきか | **持たない**（セッション TTL に従う、シンプルさ優先） |
| API-Q-03 | cursor に user_id 情報を含めるかどうか | **含める**（cursor 流用攻撃を防ぐ）、v0.3 で `user_hash` 化 + AES-GCM 暗号化に変更（DR2-M1） |
| API-Q-04 | `/admin/users` の参照に step-up を要求するか | **要求しない**（参照のみ、Insider Threat は閲覧時点ではなく操作時点で防ぐ） |
| API-Q-05 | embedded mode `/ask` で `validated: false` を返すケースは存在するか | **存在しない**（false の場合は 500、pre/post で別エラーコード露出させない、DR2-M3） |
| API-Q-06 | レート制限を Redis 等に外出しすべきか | **PoC では in-memory**、本番昇格時に検討。3 軸 AND（user/IP/session）方針は §2.6（DR2-M2） |
| API-Q-07 | CSRF token ローテーション頻度（state-changing 操作毎 vs 定期） | v0.3 で「state-changing 後 + 8h 定期 + logout 破棄」併用に確定（DR2-C2） |
| API-Q-08 | `/copy-event` の source_path_hash 検証で複数 file_id が同じ source_path を持つ場合 | 各 file_id は単一 source_path に対応するため起こらない（FD §3.1 files テーブル制約）。万一発生時は `403 access_denied`（DR2-M6） |

### 10.4 セキュリティレビュー観点（DR2 想定）

- セッション乗っ取り / CSRF / OBO 改ざん耐性
- サイドチャネル（応答時間、cursor、facet 件数）
- レート制限の効果と回避経路（IP rotation、user enumeration）
- /ask embedded mode post-condition の網羅
- 403 vs 404 の物理的保証
- step-up MFA バイパス可能性（並行リクエスト、TTL 境界）
- cursor HMAC 強度（鍵管理、constant-time compare）

---
