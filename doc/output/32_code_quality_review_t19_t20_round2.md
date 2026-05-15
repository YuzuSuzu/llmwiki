# T19 + T20 DR Round 2

- レビュー日: 2026-05-15
- レビュー担当: Security Reviewer (Round 2 DR)
- 対象: Round 1 修正完了後の全コードベース (573 passed, 6 skipped 基準点)
- 関連: `doc/output/31_t19_t20_improvements_round1.md`

---

## サマリ

- Round 1 残課題のうち未解決: 5 件 (R-1〜R-5 全て継続中)
- Round 1 修正で新規発生した問題: 3 件 (Critical 1 / Major 1 / Minor 1)
- 新規セキュリティ指摘: **Critical 2 / Major 3 / Minor 4**
- 総合: **Pass with concern (条件付き承認)**
- 各タスク最終評価点: T19 = **84 / 100** / T20 = **87 / 100**
- 本番昇格判定: **条件付き承認** (Critical 2 件修正後に承認)

---

## Critical 指摘

### C-1: `migrate-totp` CLI が `--dry-run` デフォルト OFF — 誤実行リスク (CRITICAL)

**ファイル:** `src/feature_locator/cli.py` 行 692-694

```python
dry_run: bool = typer.Option(
    False, "--dry-run", help="DB 更新せず対象件数のみ表示"
)
```

**問題:** `audit-purge` は `--dry-run` がデフォルト ON (`True`) であるのに対し、`migrate-totp` は `False`。コマンドを間違えてオプション未指定で実行した場合、即座に全 `totp_secret` を DPAPI ラップ済形式で上書きする。DPAPI master key が不正な状態（FL_DPAPI_ENTROPY 未設定など）で実行すると、全 admin の TOTP が復号不能になる。`user_admin_service._default_totp_secret_storage()` が FakeCredentialProvider にフォールバックした状態で誤実行した場合、静的 XOR キーでラップされた値が本番 DB に書き込まれ、後から DPAPI 環境に切り替えると全 TOTP が読めなくなる。

**修正:** `--dry-run` デフォルトを `True` に変更、`--apply` フラグで実行確認プロンプトを追加。

```python
dry_run: bool = typer.Option(
    True, "--dry-run/--apply", help="--apply で実 DB 更新"
)
if not dry_run:
    typer.confirm("migrate-totp: 全 totp_secret を上書きします。続行しますか?", abort=True)
```

---

### C-2: `AuditRetentionService` でアーカイブ commit → 本 DB 削除の間に障害が発生するとデータ二重保持 / 削除漏れ (CRITICAL)

**ファイル:** `src/feature_locator/application/admin/audit_retention_service.py` 行 203-257

**問題:** 実行フローが次の 3 段階に分かれており、各段階が独立したトランザクション境界で動作する。

1. アーカイブ DB への `sqlite3` INSERT + `arc_conn.commit()` (行 230)
2. anchor JSON ファイル書き込み (行 236-250)
3. 本 DB からの `DELETE` (行 255-257)

段階 1 のコミット後、段階 3 の DELETE 前にプロセスが落ちると:
- アーカイブ DB には行が存在するが、本 DB にも同じ行が残る
- 次回 `--apply` 実行時に `INSERT OR REPLACE` で重複書き込みされ、archive 側の `audit_id` が重複しても気づけない
- hash chain の split anchor も不整合になる (anchor は書かれているが本 DB は未削除)

また、アーカイブ DB と本 DB は別プロセス (`sqlite3` と SQLAlchemy) でそれぞれ独立して open されており、原子的な 2-phase commit はない。

**影響:** NFR-S-13 (監査ログ改ざん検知) の基盤となる archive が信頼できないデータを持つ可能性。

**修正候補:**
- `--apply` 実行前に `dry_run=True` で同一レポートと比較する冪等チェックを強制化
- `_ensure_archive_schema` + INSERT を行う前に `DELETE` 対象の `audit_id` 範囲を anchor JSON に先書き (sentinel file)
- 再実行時に sentinel が存在すれば INSERT をスキップして DELETE のみ実行する再開ロジック

---

## Major 指摘

### M-1: `import sqlite3` が `application` 層に存在し import-linter 設定が機能しない (MAJOR)

**ファイル:** `src/feature_locator/application/admin/audit_retention_service.py` 行 35

`.importlinter` 契約 `no_raw_db_from_handlers` で `sqlite3` を `forbidden_modules` に列挙しているが、対象は `feature_locator.api.handlers` のみ。`feature_locator.application` はこの契約の対象外であるため `audit_retention_service.py` の `import sqlite3` は実行時エラーにならない。

さらに `.importlinter` 全体で `include_external_packages = True` が未設定のため、import-linter の lint 実行自体が失敗する (Round 1 時点で確認済み、R-3 該当)。

**修正:** `audit_retention_service.py` の sqlite3 直接使用を `db.connection.create_archive_engine()` に委譲し、アーカイブ DB への書き込みを SQLAlchemy 経由に統一する。

---

### M-2: `FakeCredentialProvider` が本番 (FL_ENV=production) でも使われる可能性 (MAJOR)

**ファイル:** `src/feature_locator/application/admin/user_admin_service.py` 行 61-68

`_default_totp_secret_storage()` は pywin32 が利用できない場合に `FakeCredentialProvider` (静的 XOR キー) へ静かにフォールバックする。`_PRODUCTION_REQUIRED_ENVS` に `FL_DPAPI_ENTROPY` は含まれているが、pywin32 の存在チェックは含まれていない。

理論的シナリオ: Windows Server 上で pywin32 インストールを忘れた状態で `FL_ENV=production` を設定して起動した場合、`FL_DPAPI_ENTROPY` だけチェックされて起動許可される一方、TOTP secret が静的 XOR キー (公開済み定数 `b"feature_locator_test_dpapi_key__"`) で「暗号化」される。

**修正:**

```python
# _default_totp_secret_storage() 内
if not _PYWIN32_CRYPT_AVAILABLE:
    import os
    env = os.environ.get("FL_ENV", "").strip().lower()
    if env in {"prod", "production"}:
        raise RuntimeError(
            "pywin32 is required in production; install pywin32 and retry"
        )
    logger.warning("FakeCredentialProvider active — NOT for production use")
    provider = FakeCredentialProvider()
```

---

### M-3: `anchor.json` 自身の改ざん検知機構がない (MAJOR)

**ファイル:** `src/feature_locator/application/admin/audit_retention_service.py` 行 234-250

split anchor JSON (`audit_YYYYMM.anchor.json`) は plain JSON で書かれており、ファイルシステム上で自由に改ざんできる。`verify_chain` が `allow_anchor_accept=True` で呼ばれる場合、この anchor の `last_row_hash` を起点として chain を検証するため、anchor を改ざんすることで検証をパスさせることができる。

アーカイブ DB 自体も同様に read-only 設定がなく、後から編集が可能。

**修正候補:**
- anchor JSON に HMAC (FL_AUDIT_ANCHOR_KEY 環境変数キーを使用) を付与
- アーカイブ DB を SQLite の `PRAGMA journal_mode=WAL; PRAGMA query_only=1;` で open
- 運用手順書に「archive ディレクトリを OS レベルで read-only (icacls) にする」を追記

---

## Minor 指摘

### Mi-1: `test_tampered_signature_rejected` の Flaky — HMAC 末尾パディングビット衝突 (6.25%) (MINOR)

**ファイル:** `tests/unit/api/test_cursor.py` 行 37-42

HMAC-SHA256 は 32 バイト → 43 文字 base64url (パディング除去済み)。最後の文字は 4 ビットが有効データ、下 4 ビットがパディングビット。`A`, `B`, `C`, `D` はこの下 4 ビットが異なるが、`base64.urlsafe_b64decode` が実装上パディングビットを無視するため decode 後のバイト列が同一になる (実証済み)。

`sig[-1] in {'A','B','C','D'}` の確率: 4/64 = **6.25%** で `decode_cursor` が `InvalidCursor` を発生させず、テストが失敗する。

**修正:**

```python
def test_tampered_signature_rejected() -> None:
    cursor = encode_cursor(CursorState(offset=1))
    payload, sig = cursor.split(".")
    # sig[-1] だけ変えるのではなく sig の途中バイトを変更する
    mid = len(sig) // 2
    tampered_sig = sig[:mid] + ("A" if sig[mid] != "A" else "B") + sig[mid + 1:]
    with pytest.raises(InvalidCursor):
        decode_cursor(f"{payload}.{tampered_sig}")
```

---

### Mi-2: `check_wiki_visibility.py` の ACL snapshot 改竄検知なし (MINOR)

**ファイル:** `scripts/check_wiki_visibility.py` 行 109-123

ACL snapshot JSON は `json.load()` で読み込み、バリデーションは型チェックのみ。スナップショット自体に署名/ハッシュがないため、ファイルシステム上で改ざんされた snapshot を使ってもそのまま受け入れる。CI では `ci-fixture/snapshot/acl.json` をワークフロー内で生成しているため外部注入はないが、本番環境で `--acl-snapshot` に任意のパスを渡せる場合は攻撃経路となりうる。

---

### Mi-3: `feature_acls` に削除済み feature の ACL row が残留する (MINOR)

**ファイル:** `src/feature_locator/db/raw/acl_repo.py` 行 282-331

`populate_feature_acls_from_intersection()` は `INSERT OR IGNORE` のみで DELETE を行わない。feature が削除 (`features` テーブルから消える) された後も `feature_acls` に旧 ACL row が残り、`get_feature_acls_for_sid()` が削除済み feature_id を返し続ける。ACL 誤判定につながる (NFR-S-10 visibility filter の偽陽性)。

**修正:** populate 完了後に `feature_acls.feature_id NOT IN (SELECT feature_id FROM features)` の orphan を削除するステップを追加。

---

### Mi-4: `audit-purge` CLI の `--days` 最小値バリデーション不足 (MINOR)

**ファイル:** `src/feature_locator/cli.py` 行 926-928

```python
days: int = typer.Option(90, "--days", help="保持日数 (AC-30 既定 90)")
```

typer の `min` 制約がなく、`--days 0` や `--days -1` を渡した場合は `AuditRetentionService.purge_older_than()` が `ValueError` を投げるが、CLI 側でキャッチされずスタックトレースが表示される。`typer.Option(90, "--days", min=1)` を追加し、UI レベルでガードする。

---

## Round 1 残課題状態

| # | 内容 | Round 2 状態 |
|---|---|---|
| R-1 | Flaky テスト 2 件 (`test_tampered_signature_rejected` / `test_ask_pads_min_latency`) | **未解決** — HMAC 衝突確率 6.25% (本質的バグ確認済み。Mi-1 で修正方法提示) |
| R-2 | mypy 既存 51 errors の本番影響 | **未解決** — `templating.py:116` の Any return / similarity overload は実行時リスク継続 |
| R-3 | import-linter `sqlite3` external forbidden 機能せず | **悪化** — Round 1 で `audit_retention_service.py` に `import sqlite3` が追加。`include_external_packages` 未設定で lint 全体が機能停止。M-1 で修正方法提示 |
| R-4 | 第三者独立監査担当未定義 | **未解決** — `29_audit_review_t20.md` に「第三者独立監査が必要」と明記されたが担当未選任 |
| R-5 | `audit_viewer` role 未実装 | **未解決** — `deps.py` の `require_step_up` は admin + step-up 必須のまま。非 admin 監査担当が監査ログを閲覧できない |

---

## Pass with concern (許容)

### P-1: `SqlAlchemyUsersGateway` に `totp_storage=None` でも動作する互換パス (許容)

`totp_storage is None` の場合は DB 生値を返すコードが残っている。コメント「本番禁止」が付いており、`build_auth_services` での DI 経路は正しく `_default_totp_secret_storage()` を通過する。ただし `totp_storage` を明示 `None` で DI するテストコードが誤認で本番コードに混入するリスクが残る。テストで明示的に `totp_storage=FakeCredentialProvider()` を渡す規約を CONTRIBUTING.md に記載することを推奨。

### P-2: `migrate-totp` の Base32 判定が heuristic (許容)

`base32_re = re.compile(r"^[A-Z2-7]{16,64}={0,6}$")` での判定は TOTP secret の典型的な形式を網羅しているが、偶然同一パターンの非 TOTP 文字列を wrap する可能性がある。unwrap 試行による二重チェック (`storage.retrieve(value)`) が先行するため実害は低い。C-1 修正 (dry-run デフォルト化) で誤実行リスクが軽減される。

### P-3: PowerShell スクリプトの Event Log 書き込みが `Source` 未登録でエラーになる可能性 (許容)

`Write-EventLog -Source "FeatureLocator"` は Source の事前登録 (`New-EventLog -Source "FeatureLocator"`) がないと失敗する。`-ErrorAction SilentlyContinue` で握りつぶしているため、Task Scheduler のログ (LASTEXITCODE) で障害を検知する仕組みは残っている。運用ランブックに Source 登録手順の追記を推奨。

---

## 本番昇格条件 (修正後)

| 優先度 | 条件 | 担当 |
|---|---|---|
| **必須 (ブロッカー)** | C-1: `migrate-totp` を `--dry-run` デフォルト ON + 実行確認プロンプト追加 | backend-dev |
| **必須 (ブロッカー)** | C-2: `AuditRetentionService` の archive-commit → delete 間の障害復旧ロジック (sentinel ファイル方式) 実装 | backend-dev |
| **必須** | M-1: `import sqlite3` を application 層から排除し import-linter を通す | backend-dev |
| **必須** | M-2: `_default_totp_secret_storage()` に FL_ENV=production + pywin32 不在の起動拒否ガード追加 | backend-dev |
| **推奨 (T22 前)** | M-3: anchor.json に HMAC 署名を付与 + archive DB を read-only 運用手順追加 | security-ops |
| **推奨 (T22 前)** | Mi-1: `test_tampered_signature_rejected` のフラグ中央ビット変更方式で修正 | backend-dev |
| **推奨 (T22 前)** | Mi-3: `populate_feature_acls_from_intersection` 後に orphan feature_acls を削除 | backend-dev |
| **T22 前必須** | R-4: 第三者独立監査担当の選任 (社内別部署または外部監査法人) とレビュー完了 | PM / 監査担当 |
| **T22 前必須** | R-5: `audit_viewer` role 実装 + 監査ログの非 admin 閲覧 API 整備 | backend-dev |
| **既存条件継続** | DPAPI 鍵失効机上演習 1 回 (BLK-2 runbook §5) | ops |
| **既存条件継続** | T22 デプロイ前に NFR-O-05 本番ロードテスト (T21) | qa |

---

## 第三者独立監査の手当て (具体的アサイン提案)

Round 1 で本番昇格条件 #7 として「第三者独立監査」が明記されたが、担当者が未選任のまま。以下の選択肢から T22 スプリント開始前 (2026-06-01 目標) に選任を確定すること。

| 選択肢 | 概要 | 工数目安 |
|---|---|---|
| **A. 社内別部署 (情報セキュリティ室)** | 利益相反が低い社内部署。AUD-C-1〜3 の是正確認 + 監査ログ閲覧テスト。費用は社内工数のみ | 2〜3 人日 |
| **B. 外部監査法人 (IT 監査専門)** | 独立性最高。ISACA CISA 資格保有者による公式証跡。費用は高め | 5〜10 人日 + 費用 |
| **C. バグバウンティ (限定スコープ)** | TOTP/DPAPI 実装・監査 chain の特定コンポーネントに絞ったスコープ。低コスト | 随時 |

**推奨:** 選択肢 A (社内別部署) を第一候補とし、T22 デプロイ 2 週間前までに監査完了・サインオフを取得する。サインオフ文書を `doc/output/33_third_party_audit_signoff.md` として記録する。

---

## 総合評価

### T19 評価 (84 / 100)

| 観点 | 評価 | 備考 |
|---|---|---|
| axe-core CI 設定 | 24/25 | C-3 (利益相反開示) 完了。本番 CI run id 未記録のみ残 |
| AxeReport 型整合 | 24/25 | passes/inapplicable 削除済み。resultTypes 整合確認済み |
| Flaky テスト | 16/25 | Mi-1 (6.25% 衝突) 未修正。`-p no:randomly` 回避中 |
| package-lock.json | 20/25 | axe-core 4.10.0 記録済み。npm ci strict 化未完 |

### T20 評価 (87 / 100)

| 観点 | 評価 | 備考 |
|---|---|---|
| AUD-C-1 TOTP DPAPI | 22/25 | 結線完了。C-1 (migrate-totp dry-run デフォルト) / M-2 (production guard) が残 |
| AUD-C-2 Wiki visibility | 23/25 | CI 実装完了。anchor snapshot 改竄検知 (Mi-2) が残 |
| AUD-C-3 audit retention | 21/25 | 基本実装完了。C-2 (原子性) / M-3 (anchor 署名) が残 |
| BLK-1〜2 / MA-1〜4 | 21/25 | feature_acls 完了。audit_viewer role (R-5) / orphan 削除 (Mi-3) 未実装 |

---

*レビュー完了: 2026-05-15*
