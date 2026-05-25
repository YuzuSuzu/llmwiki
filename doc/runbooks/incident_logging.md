# Runbook: Incident Logging (log/alert/) (T24-BC)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-INCIDENT-LOG-001 |
| 対象 | Feature Locator 全環境 |
| 初版発行日 | 2026-05-24 (T24-BC) |
| 目的 | 異常検知 (DB 破損 / ACL drift / audit chain 切断 / scan エラー等) を `log/alert/incidents.jsonl` に Upsert 方式で集約し、別アプリ (メール通知) がファイル差分から管理者通知を生成できるようにする |
| 関連 | `src/feature_locator/observability/incident_logger.py` / `src/feature_locator/logging_setup.py` / `doc/runbooks/db_operations.md` / `doc/runbooks/acl_sync.md` |
| ⭐ 本番投入判定 | **GO with conditions** (T24-BN-b、`doc/runbooks/go_decision_2026_05.md` 参照) |

---

## 0. クイックリファレンス: 複合障害時の参照順 ⚡

> ⚠️ **alert が複数同時発火した時に、どの Runbook を どの順 で読むか** を 4 シナリオで明示。
> 単一 alert なら本書 §6 / 観測 Runbook §6 のトラブルシュート表で完結する。

### 0.1 シナリオ A: DB 破損 + 機密漏洩疑い 同時発火

```
1st  incident_logging.md §3 (Severity) — critical 判定確認、メール通知の本文確認
2nd  db_operations.md §3.6 (リストア) — incident の runbook リンク経由、quick_check / VACUUM INTO 復元
3rd  incident_logging.md §2.5 (verify_chain) — incident JSONL 自身が改竄されていないか確認
4th  observability_dashboard.md §4 (アラート yml) — 同時刻に他 alert が発火していないか
                                                     Grafana の時系列で照合
```

**狙い**: 「壊れた DB を急いで直す」だけでなく **「改竄されたログを信じて誤判断」しないように、verify_chain で incident JSONL 自体の信頼性確認**を 3rd に挟む。

### 0.2 シナリオ B: 認証失敗 burst (brute force 疑い)

```
1st  incident_logging.md §3 + §5.6 (auth_lockout / auth_failure_burst category)
2nd  docs/admin/02_user_management.md — 該当 user の状態確認、必要なら手動 lockout 延長
3rd  observability_dashboard.md §2.1 (fl_incidents_open{severity="high"}) — burst 件数推移
4th  log/alert/incidents.jsonl で dedupe_key="auth_lockout|user_id_hash=..."
     を確認、同一 hash で count が急増していないか
```

**狙い**: `auth_lockout` の dedupe_key は **user_id_hash** (sha256[:8]、TR-INC-17) なので、incident 1 件あたりの count 数で「攻撃が特定ユーザに集中か / 分散か」を即判定。

### 0.3 シナリオ C: ディスク枯渇 (disk_low CRITICAL)

```
1st  incident_logging.md §3 + Category.DISK_LOW
2nd  db_operations.md §3.8 (dbstat) — 何が容量を食っているか (body_fts / audit_log 等)
3rd  必要なら db_operations.md §3.5 (VACUUM INTO + 圧縮) または
     incident_logging.md §9.2 TR-INC-2 (rotation 早期化) で空き確保
```

**狙い**: `disk_low` は **3 段階閾値** (CRITICAL <1GB / HIGH <5GB / MEDIUM <10GB) なので、まずどの段階かを §3 Severity ガイドで確認 → 緊急度に応じた対応。

### 0.4 シナリオ D: codex CLI 外部アクセス検知 + プロセスクラッシュ

```
1st  incident_logging.md §3 + Category.EXTERNAL_ACCESS_DETECTED / PROCESS_CRASH
2nd  doc/architecture/external_access_policy.md — 4 段防御のどこで漏れたかを検証
3rd  log/alert/incidents.jsonl で incident_id を取得 → 該当 codex 応答原文を
     logs/feature_locator.log で grep (post-check で warning ログ保全済)
4th  必要なら user に通知 (応答は遮断済なので機密は外部に出ていない)
```

**狙い**: codex 検知時は **応答が遮断されている** (TR-INC-16) ため、ユーザに見えた内容は固定文字列のみ。**真に流出したかではなく、流出未遂を検証** するのが目的。

### 0.5 その他

シナリオに該当しない alert は以下の単純経路で十分:

```
incident の runbook フィールド → 該当 Runbook 該当節
↓
解決後に audit_log + signoff/<ts>/ にサインオフ記録
```

---

## 1. 設計の要点

### 1.1 なぜ別フォルダ (`log/alert/`) なのか

既存の `logs/feature_locator.log` には INFO 含む全構造化ログが流れる。別アプリ (メール通知) が「ファイル更新 → 前回差分 → 通知」方式で動くため、INFO まで全部見ると ノイズだらけになる。**「異常イベントだけを別 sink に集約」**することで:

- 別アプリは `log/alert/` 配下のみ監視すれば良い
- 他ログ (`logs/feature_locator.log` / `logs/audit.log`) は通知対象外と保証される
- 既存 logging を一切壊さず追加できる

### 1.2 なぜ Upsert (fingerprint 集約) なのか

5 分ごとに発火する場合、同じ事象が何度も append されると別アプリの差分計算が複雑化する。**同根の incident は 1 行に集約** (count++ と last_seen 更新のみ) することで:

- ファイル全体を読んで fingerprint 別に状態を見るだけで「今何が起きているか」が把握できる
- 別アプリは「前回 snapshot との差分 = 新規 fingerprint or count 増加 or status='resolved'」を計算するだけで良い
- ログサイズが線形には膨らまない

### 1.3 既存 logging との関係

| sink | 目的 | フォーマット | 場所 |
|------|------|--------------|------|
| `logs/feature_locator.log` (既存) | 全構造化ログ | JSON Lines (1 行 1 log record) | TimedRotatingFileHandler |
| `logs/audit.log` (既存) | 監査 (hash chain) | JSON Lines | 同上 |
| **`log/alert/incidents.jsonl`** (本書) | **異常検知の集約** | JSON Lines (1 行 1 incident、**Upsert**) | atomic write |

3 つは独立並存。本書 sink は INFO / DEBUG を **絶対に書かない**。

---

## 2. ファイルフォーマット

### 2.1 配置

```
log/                              ← 本書専用。logs/ (既存) と独立、gitignore 入り
├─ alert/
│   ├─ incidents.jsonl            ← 当日分。Upsert で書き換え (atomic write)
│   ├─ incidents.jsonl.tmp        ← atomic write 中の一時ファイル (通常存在しない)
│   ├─ incidents.jsonl.lock       ← filelock のロックファイル (M1 対応)
│   └─ archive/                   ← rotation 後の月別アーカイブ
│       └─ 2026-05/
│           └─ incidents-2026-05-23.jsonl
```

> **環境変数 `INCIDENT_LOG_PATH`** で配置先を上書き可 (テスト / staging 用)。

### 2.1.1 NTFS ACL ガイダンス (M-Sec-2)

⚠️ **incident JSONL は recon 価値の高い情報を含む** (DB 破損詳細、外部アクセス試行先、認証 lockout 状況)。一般ユーザが読めると attacker 偵察の材料になるため、本番では `log/alert/` 自身を ACL で保護する:

```powershell
# operations グループ + SYSTEM のみ R/W、Authenticated Users は Deny
icacls log\alert /grant:r "DOMAIN\OperationsGroup:(OI)(CI)M" /T
icacls log\alert /grant:r "SYSTEM:(OI)(CI)F" /T
icacls log\alert /deny "Authenticated Users:(OI)(CI)R" /T

# 確認
icacls log\alert
```

`acl-sync` の `target_roots` に `log/alert/` を含めて NTFS ACL の drift も検知する運用にすると Defense in Depth が完成する。

### 2.2 incident レコード (JSON Lines、1 行 1 オブジェクト)

```json
{
  "schema_version": "1.0",
  "incident_id": "0190EE52A1F8AB23CD45",
  "ts": "2026-05-24T08:42:17+09:00",
  "first_seen": "2026-05-24T08:42:17+09:00",
  "last_seen": "2026-05-24T08:47:03+09:00",
  "severity": "high",
  "category": "db_integrity",
  "source": "cli.audit_verify",
  "host": "fl-prod-01",
  "title": "audit_log hash chain 整合性違反",
  "detail": {
    "checked_rows": 12450,
    "first_broken_audit_id": 9821,
    "error_message": "row 9821: prev_hash mismatch"
  },
  "fingerprint": "sha256:7f3c4a92b1e8c2d5",
  "dedupe_key": "audit_chain_broken|cli.audit_verify|fl-prod-01",
  "count": 3,
  "status": "open",
  "resolved_at": null,
  "runbook": "doc/runbooks/db_operations.md#uc6-t1-audit_log-の-hash-chain-検証"
}
```

### 2.3 各フィールドの意味

| フィールド | 型 | 必須 | 説明 |
|-----------|----|------|------|
| `schema_version` | string | ✓ | スキーマバージョン (`"<major>.<minor>"`)。M2: 別アプリは未知 major を skip + 警告ログを残すこと |
| `incident_id` | string | ✓ | 時系列ソート可能 ID (`hex(time_ms) + uuid4 fragment`) |
| `ts` | ISO8601 | ✓ | 最初の発生時刻 (ローカル TZ + UTC offset) |
| `first_seen` | ISO8601 | ✓ | 同上 (count > 1 でも変わらない) |
| `last_seen` | ISO8601 | ✓ | 直近の発生時刻 (再発のたびに更新) |
| `severity` | enum | ✓ | `critical / high / medium / low / info` (§3) |
| `category` | string | ✓ | 分類 (§4) |
| `source` | string | ✓ | 発生源 (`cli.audit_verify` / `daily_post_hook` / `api_handler` 等) |
| `host` | string | ✓ | ホスト名 (`socket.gethostname()`) |
| `title` | string | ✓ | 短い人間可読の見出し |
| `detail` | object | — | 構造化詳細。sensitive キーは自動マスキング |
| `fingerprint` | string | ✓ | 同根判定キー (`sha256:<16 hex>`) |
| `dedupe_key` | string | ✓ | fingerprint 入力 (人間可読) |
| `count` | int | ✓ | 発生回数 (Upsert で増加) |
| `status` | enum | ✓ | `open / acknowledged / resolved` |
| `resolved_at` | ISO8601 \| null | — | 解消時刻 |
| `runbook` | string \| null | — | 対処手順への docs リンク |

### 2.4 機密マスキング (M-Sec-1 / S-Sec-1 強化)

#### キー名ベースマスキング

`detail` 内の以下キーは自動的に `<hash:xxxxxxxx>` 形式に置換される (`incident_logger._SENSITIVE_KEYS`):

`path / src / dst / root / source_path / folder_path / filename / file_name / feature_name / canonical_name / query / session_id / sid / user_sid / username / user_id / email / csrf_token / bearer_token / token / password / totp_code / totp_secret / db_path`

#### 値ベース検出 (M-Sec-1)

⚠️ **`detail={"raw_password": "..."}` のように sensitive キー名外で機密を渡しても、値中の以下パターンは自動検出されハッシュ化される**:

| パターン | 例 |
|---------|-----|
| 絶対パス (Windows ドライブ / UNC) | `C:\sensitive\file.docx`, `\\server\share` |
| Windows SID | `S-1-5-21-1234-5678-9012-1001` |
| email | `alice@example.com` |
| API key 接頭辞付きトークン | `sk-...` (OpenAI) / `ghp_...` (GitHub) / `pat_...` 等 |
| JWT / Bearer 長トークン (40 文字以上の base64url) | `eyJhbGciOiJIUzI1NiIs...` |

これは `logs/feature_locator.log` のマスキング規約と整合し、追加で本 sink 用に拡張した値検出を含む。

#### 制御文字 / ANSI escape サニタイズ (S-Sec-1)

- ANSI escape sequence (`\x1b[...]`) は **除去** される
- 制御文字 (`\x00-\x08\x0b-\x1f\x7f`) は **`�` (`�`)** に置換される

これにより `detail={"stderr_tail": "\x1b[31merror\x1b[0m"}` のような出力が別アプリの terminal / HTML メールで injection を引き起こすことを防ぐ。

### 2.5 改竄検知 hash chain (M-Sec-4)

⚠️ **incident JSONL は改竄検知 hash chain で保護される** (audit_log の hash chain と同方式)。

各レコードに以下 2 フィールドが付与される:

| フィールド | 説明 |
|-----------|------|
| `prev_hash` | 1 つ前のレコードの `record_hash` (先頭は `"GENESIS"`) |
| `record_hash` | 当該レコードの canonical JSON + prev_hash の SHA-256 (先頭 16hex) |

**検証 API**: `feature_locator.observability.verify_chain(log_path)`

```python
from feature_locator.observability import verify_chain
result = verify_chain(Path("log/alert/incidents.jsonl"))
# {"ok": True, "checked": 42, "first_broken_index": None, "reason": None}
```

**別アプリ (メール通知) の検証義務**:
- 読取前に `verify_chain` 相当のロジックで chain を検証
- 失敗時は `logs/feature_locator.log` に `incident_chain_violation` イベントを書き、当該 incident を **skip + 第三者通知**
- 全件 skip して通知ゼロにすると無音化攻撃が成功するため、chain 違反 1 件で必ず別経路 (SOC 連絡) を発火させる

**実装注意**: Upsert で last_seen / count が変わるたびに全レコードを re-chain (O(N) per write)。N=数千なら問題ないが N=100,000 を超えると性能影響が出るため、`incident_rotate.py` で resolved を定期 purge する運用と組み合わせる。

---

## 3. Severity ガイドライン

| Severity | 業務影響 | 例 | メール通知優先度 (別アプリ側参考) |
|----------|----------|-----|----------------------------------|
| `critical` | サービス停止 / データ損失 / セキュリティ侵害確証 | audit chain 切断、DB 破損 (`integrity_check`), DPAPI 復号不能 | 即時通知 (5 分以内) |
| `high` | SLO 違反相当、人手介入が即時必要 | acl-sync errors ≥ 5、scan errors ≥ 100、ACL drift ≥ 10 件、外部アクセス試行検知 | 即時通知 |
| `medium` | 業務影響あり、当日中に対応 | acl-sync errors 1〜4、scan errors 10〜99、ACL drift 1〜9 件 | 1 時間集約 |
| `low` | 業務影響軽微、週次レビュー | LLM 呼出失敗単発、低頻度の markitdown 変換失敗 | 週次サマリ |
| `info` | 異常ではない通知 (deploy 完了等) | (現状未使用、将来用) | 任意 |

severity の昇格 (low → high) は同 fingerprint の incident に対しても反映される。降格は無視される (safer-default)。

---

## 4. Category 一覧 (現状)

**`Category` enum** (T24-BD で enum 化、TR-INC-4 解消)。文字列リテラルではなく ``from feature_locator.observability import Category`` を使うこと。

| Category enum | 値 | 説明 | 組み込み箇所 |
|---------------|----|------|--------------|
| `DB_INTEGRITY` | `db_integrity` | `PRAGMA quick_check` 失敗 (CRITICAL) | `cli.daily` 末尾 post-hook |
| `DB_LOCKED` | `db_locked` | (将来) `OperationalError: database is locked` 多発 | — |
| `MIGRATION_FAILED` | `migration_failed` | (将来) `alembic upgrade head` 失敗 | — |
| `ACL_SYNC_ERROR` | `acl_sync_error` | acl-sync 実行時にエラー発生 | `cli.acl_sync` |
| `ACL_DRIFT` | `acl_drift` | NTFS との ACL drift 検知 | `cli.acl_drift` |
| `AUDIT_CHAIN_BROKEN` | `audit_chain_broken` | audit_log の hash chain 整合性違反 (CRITICAL) | `cli.audit_verify` |
| `SCAN_ERROR` | `scan_error` | scan 中のエラー多発 (≥10 件) | `cli.scan` |
| `CONVERT_ERROR` | `convert_error` | (将来) markitdown 変換連続失敗 | — |
| `INDEX_ERROR` | `index_error` | (将来) FTS5 rebuild 失敗 | — |
| `AUTH_LOCKOUT` | `auth_lockout` | 認証失敗閾値超でユーザロックアウト発火 | `auth_service._handle_failed_attempt` |
| `AUTH_FAILURE_BURST` | `auth_failure_burst` | (将来) 短時間に多数 SID から連続失敗 (brute force) | — |
| `LLM_ERROR` | `llm_error` | (将来) codex CLI 連続失敗 | — |
| `EXTERNAL_ACCESS_BLOCKED` | `external_access_blocked` | (将来) codex CLI フラグで遮断された外部アクセス試行 | — |
| `EXTERNAL_ACCESS_DETECTED` | `external_access_detected` | codex 応答に外部 URL / Markdown img 混入 (defense in depth) | `codex_cli_adapter._detect_external_access_in_response` |
| `DISK_LOW` | `disk_low` | (将来) `state/` のディスク空き枯渇 | — |
| `CONFIG_INVALID` | `config_invalid` | (将来) config 読み込み失敗 | — |
| `PROCESS_CRASH` | `process_crash` | (将来) サブプロセス crash 検知 | — |
| `TEST` | `test` | テスト用 (本番では使わない) | tests/ |

新規 category 追加時は **`incident_logger.Category` enum + 本表 + テスト** の 3 箇所を同期更新する。

---

## 5. 使い方 (組み込み開発者向け)

### 5.1 基本 API

```python
from feature_locator.observability import Category, Severity, emit_incident

emit_incident(
    severity=Severity.CRITICAL,
    category=Category.DB_INTEGRITY,          # enum 推奨 (TR-INC-4)。後方互換で str も可
    title="PRAGMA quick_check returned non-ok",
    detail={
        "pragma_result": result,
        "db_path": str(db_path),     # 自動マスキングされる
        "host_disk_free_gb": 12.3,
    },
    source="cli.daily.post_hook",
    runbook="doc/runbooks/db_operations.md#39-t2-整合性検査",
)
```

### 5.2 fingerprint をカスタマイズしたい場合

既定では `category|source|host` で fingerprint が決まる。同じ category でも別事象として扱いたい場合は `dedupe_key` を明示:

```python
emit_incident(
    severity=Severity.MEDIUM,
    category="scan_error",
    title="permission denied on E:\\share",
    detail={"path": r"E:\share\restricted"},
    source="cli.scan",
    dedupe_key="scan_error|permission_denied|E:\\share",  # path 別に集約
)
```

### 5.3 incident を解消状態にする (CLI / 手動操作)

```python
from feature_locator.observability import get_default_logger

logger = get_default_logger()
logger.resolve("sha256:7f3c4a92b1e8c2d5")
```

resolved 後に同 fingerprint が再発すると、自動的に `status='open'` に戻り `count` が増える。

### 5.4 emit すべき / すべきでないもの

| ✅ emit すべき | ❌ emit すべきでない |
|----------------|----------------------|
| `PRAGMA quick_check` 失敗 | INFO レベルの正常完了通知 |
| audit chain 切断 | リトライ成功した一時失敗 |
| acl-sync errors ≥ 5 | 単発の `FileNotFoundError` (scan が想定する変動) |
| 外部アクセス試行検知 | 既知の expected exception (e.g. 認証失敗 1 件) |
| ディスク空き < 1GB | 通常のリクエストログ |

迷ったら **severity 低めで emit する** (info / low)。Upsert で集約されるのでノイズになりにくい。

### 5.5 `logger.error()` と `emit_incident()` の使い分け (DR Round 1 S3)

両者は併用するのが原則。判断は以下のデシジョンツリー:

```
事象を検知
 │
 ├─ 詳細トレース (stack / 局所変数) が必要 → logger.error / logger.exception (logs/feature_locator.log)
 │
 ├─ 通知 (メール / Slack 等) が必要 → emit_incident (log/alert/incidents.jsonl)
 │
 └─ 通常は **両方** 呼ぶ (重複ではなく役割分離):
      - logger.error: 詳細・トレース・運用 grep 用
      - emit_incident: 通知・集約・SLA 判定用
```

例:

```python
try:
    do_work()
except CriticalError as exc:
    # (1) 詳細ログ — stack 含めて feature_locator.log へ
    logger.exception("critical work failed", extra={"event": "...", "context": ctx})
    # (2) 通知 — log/alert/incidents.jsonl へ
    try:
        emit_incident(
            severity=Severity.CRITICAL,
            category=Category.PROCESS_CRASH,
            title="critical work failed",
            detail={"context_id": ctx.id, "exc_type": type(exc).__name__},
            source="my_module.do_work",
        )
    except Exception:
        # (3) sink 自体の異常を可視化 (DR Round 1 M3)
        logger.exception("incident_emit_failed", extra={"event": "incident.emit_failed"})
    raise
```

組み込み箇所では (3) を **必ず付ける**。lint で `emit_incident(` 呼出箇所が try/except に囲まれていない場合は CI 警告とする (将来課題、TR-INC-13)。

### 5.6 fingerprint カスタマイズの判断基準 (DR Round 1 C2)

`dedupe_key` を明示すべきかの判断は **cardinality (取りうる値の数)** で行う:

| 軸 | cardinality | dedupe_key 推奨 |
|----|-------------|-----------------|
| `user_id` | < 1,000 (社内ユーザ規模) | ✓ user 別に追跡したい場合 (例: `auth_lockout`) |
| `source_path` | 数万〜数十万 | ✗ 個別追跡すると行数爆発、集約推奨 |
| `host` | < 10 (本番ノード規模) | ✓ 既定の host 込み fingerprint で OK |
| `feature_id` | 数千 | △ SLA に効くなら ✓、そうでなければ集約 |
| `external_host` | 数十〜数百 | ✓ 外部アクセス試行先の追跡 |

**指針**: cardinality < 1,000 かつ「個別追跡が SLA / 監査に効く」場合のみ `dedupe_key` で分離する。それ以外は category + source + host の既定集約で十分。

---

## 6. 別アプリ (メール通知側) との API 契約

### 6.1 別アプリが行うこと

- `log/alert/incidents.jsonl` を 5 分ごとに読む (mtime 監視 or polling)
- 前回 snapshot (`<別アプリ管轄>` のどこかに保存) と比較
- 差分を 3 種に分類して通知:
  - **NEW**: 前回 snapshot に無い fingerprint → 新規発生
  - **ESCALATED**: 同 fingerprint で severity が昇格、または count が +N 以上
  - **RESOLVED**: snapshot にあったが今回 `status='resolved'` になった
- 通知後、snapshot を更新

### 6.1.1 送信前マスキング責務分離 (M-Sec-3)

⚠️ **本書 sink が detail をマスキングしても、別アプリが SMTP で外部リレーに送信する場合、二重マスキングが必要**:

| レイヤ | マスキング責務 | 範囲 |
|--------|----------------|------|
| **本書 sink** (incident_logger) | ファイル安全レベル | sensitive キー / 値中 SID/email/トークン / 絶対パス / 制御文字 |
| **別アプリ** (メール通知) | **通信路 / 受信者の信頼境界** | (a) detail を本文に含める前に再マスキング、(b) 通知本文の既定スコープは `title`, `severity`, `category`, `count`, `fingerprint`, `runbook` のみに限定 |

**推奨メール本文 (既定スコープ)**:

```
[CRITICAL] audit_log hash chain 整合性違反
発生時刻: 2026-05-24T08:42:17+09:00
発生回数: 3 回 (first_seen: 08:42:17, last_seen: 08:47:03)
カテゴリ: audit_chain_broken
fingerprint: sha256:7f3c4a92b1e8c2d5
対処手順: doc/runbooks/db_operations.md#uc6-...
詳細は log/alert/incidents.jsonl の incident_id=... を参照 (社内アクセス限定)
```

`detail` は本文に含めず、incident_id を案内するだけにする。詳細は SOC が社内ファイルアクセス権で見る前提。`detail` を含めたい場合は **opt-in** 設定にし、社内 SMTP リレー限定で運用すること。

### 6.2 別アプリが守るべき制約

1. **`log/alert/incidents.jsonl` を上書きしない** (本書 sink が atomic write で書く前提)
2. **`log/alert/incidents.jsonl.tmp` を触らない** (atomic write の中間ファイル)
3. **`log/alert/incidents.jsonl.lock` を触らない** (filelock の lock ファイル、M1 対応)
4. **読み取りはストリーミング前提** (将来サイズが MB 級になる)
5. **改行コードは LF 固定** (本書 sink が `newline="\n"` で書く)
6. **`schema_version` 検査義務** (M2 対応):
   - メジャー (major) が別アプリの想定範囲外 (例: 2.x) なら **当該レコードを skip + 警告ログ**
   - マイナー (minor) は後方互換変更のみなので、未知フィールドは無視して読める前提
   - 別アプリ側に Schema validator を 1 つ持たせること
7. **ヘルスチェック義務** (M3 対応):
   - `log/alert/incidents.jsonl` の mtime が **24 時間以上更新されない** 場合は「sink 自体が停止」を疑い、別経路 (例: `logs/feature_locator.log` から `incident_emit_failed` イベントを grep) で確認すること
   - 24 時間という閾値は社内環境の運用 SLO (1 件/日 以上の何らかの incident が発生する想定) に合わせる。SLO が異なる場合は調整可

### 6.3 ファイル更新検知のヒント

- Windows: `ReadDirectoryChangesW` / `pywin32` の `FindFirstChangeNotification`
- クロスプラットフォーム: `watchdog` ライブラリ
- 簡易: 5 分 cron で `Get-Item log\alert\incidents.jsonl | Select LastWriteTime` を前回値と比較

---

## 7. テスト / 動作確認

### 7.1 単体テスト

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/observability/ -v
```

期待: 15 件全 pass (`test_incident_logger.py`)。

### 7.2 手動動作確認

```powershell
# Python REPL で 1 件 emit
.\.venv\Scripts\python.exe -c @"
from feature_locator.observability import emit_incident, Severity
emit_incident(
    severity=Severity.MEDIUM,
    category='test',
    title='動作確認用 incident',
    detail={'foo': 'bar'},
    source='manual_test',
)
"@

# ファイル確認
Get-Content log\alert\incidents.jsonl
```

### 7.3 集約動作の確認

同 category / source で 3 回 emit すれば 1 行に集約され count=3 になる:

```powershell
1..3 | ForEach-Object {
    .\.venv\Scripts\python.exe -c "from feature_locator.observability import emit_incident, Severity; emit_incident(severity=Severity.LOW, category='test_dedup', title='dedup test', source='manual')"
}
Get-Content log\alert\incidents.jsonl | ConvertFrom-Json | Where-Object category -eq 'test_dedup' | Select-Object count, fingerprint
# 期待: count=3, fingerprint は 1 つだけ
```

---

## 8. 禁止操作

| 操作 | 理由 |
|------|------|
| `log/alert/incidents.jsonl` への手動 append | Upsert と競合し、別アプリの差分計算が壊れる |
| `Remove-Item log/alert/incidents.jsonl` (稼働中) | 別アプリが「全 resolved」と誤判定し、通知が止まる |
| `incidents.jsonl.tmp` の手動削除 | atomic write の中間ファイル。サービス停止時のみ削除可 |
| 改行コード CRLF への変換 | 別アプリの行単位パース実装に依存。LF 固定 |
| sensitive キーをマスキング無しで `detail` に渡す | NFR-S-14 違反。`masking_enabled=True` のまま使う |

---

## 9. 既知の課題 / 修正提案

### 9.1 解消済 (T24-BD で対応、2026-05-25)

| ID | 課題 | 状態 |
|----|------|------|
| TR-INC-1 | `daily_post_hook` での `PRAGMA quick_check` 連携 | ✅ `cli.daily` 末尾 `_run_quick_check_postcheck()` を追加。non-ok で CRITICAL emit + overall_ok を False に上書き |
| TR-INC-2 | 翌日 00:00 ロール (archive 移動) | ✅ `scripts/incident_rotate.py` 実装。resolved レコードを retention 経過後に purge、`--archive` で月別 archive へコピー |
| TR-INC-4 | `category` の enum 化 | ✅ `Category` enum を新設、19 種定義。後方互換で str も受け付ける |
| TR-INC-6 | 認証 lockout の incident 化 | ✅ `auth_service._handle_failed_attempt` で lockout 発火時に HIGH emit。dedupe_key は user_id 単位 |
| TR-INC-7 | codex 応答中の URL/img 検出 | ✅ `codex_cli_adapter._detect_external_access_in_response` で post-check。URL or Markdown img 発見時に HIGH emit (defense in depth、external_access_policy F2/F10 対応) |

### 9.1.5 解消済 (T24-BE / BF で対応、2026-05-25)

| ID | 課題 | 状態 |
|----|------|------|
| TR-INC-5 | application service 層への emit 移動 | ✅ T24-BE-b: ScannerService.run_once / scan_with_acl / AclSyncService.detect_drift / AuditService.verify_integrity に移動。CLI から検知ロジック削除 (Hexagonal Architecture / SRP) |
| TR-INC-9 | rotation の cron / タスクスケジューラ登録自動化 | ✅ T24-BF-c: `scripts/register_rotate_task.ps1` 実装。SYSTEM 権限 / daily 00:05 既定 / `-Unregister` 解除可 / 冪等 |
| TR-INC-15 | 大量レコード / 破損ファイル復旧 / 並列 emit の integration テスト | ✅ T24-BF-a: `tests/integration/observability/` 3 シナリオ追加 (subprocess × 4 並列 100 件 / 1,000 件 distinct + verify_chain / 不正行+truncate 復旧) |
| TR-INC-16 | codex 外部アクセス検知時の応答遮断 | ✅ T24-BE-a: `_detect_external_access_in_response` が遮断文字列 (incident_id 埋め込み) を返す。原文は `logger.warning` で機密マスキング後に保全 |
| TR-INC-20 | PROCESS_CRASH 検知 wrapper | ✅ T24-BF-b: `observability/process_runner.py` 新設。Windows クラッシュコード (0xC0000005 等)、POSIX signal、TimeoutExpired、OSError を分類し CRITICAL emit |

### 9.1.6 解消済 (T24-BG で対応、2026-05-25)

| ID | 課題 | 状態 |
|----|------|------|
| TR-INC-10 | `disk_low` (DISK_LOW) 検知 | ✅ T24-BG-a: `cli.daily` 末尾 `_run_disk_low_postcheck()` で `shutil.disk_usage` ベース判定。free < 1GB=CRITICAL / <5GB=HIGH / <10GB=MEDIUM、>= 10GB は emit せず。`dedupe_key` でドライブ別集約 |
| TR-INC-17 | `auth_lockout` の dedupe_key に平文 user_id | ✅ T24-BG-c: `auth_service` で `dedupe_key=auth_lockout|user_id_hash={sha256[:8]}` に変更、recon (どの user が lockout 中か) 緩和 |
| TR-INC-18 | 偽 incident 注入 (poisoning) 検知 | ✅ T24-BG-c: `_upsert` で severity 降格試行を `tampering_attempts` カウンタ加算、3 回以上で `INCIDENT_TAMPERING_SUSPECT` 別 incident emit。Category enum 追加 |
| TR-INC-24 | `codex_cli_adapter` への wrapper 組み込み | ✅ T24-BG-b: `subprocess.run` を `run_with_crash_detection` に置換。codex CLI クラッシュ (ACCESS_VIOLATION 等) / timeout を PROCESS_CRASH として自動 emit |

### 9.1.7 解消済 (T24-BH で対応、2026-05-25)

| ID | 課題 | 状態 |
|----|------|------|
| TR-INC-12 | `external_access_detected` の URL 検知 false positive (社内 URL allowlist) | ✅ T24-BH: `_load_url_allowlist()` + `_is_url_allowlisted()` で suffix マッチ判定。環境変数 `INCIDENT_URL_ALLOWLIST` または `state/config.yaml` の `llm.url_allowlist` から読込 |
| TR-INC-13 | `emit_incident` 呼出が `try/except` で囲まれていない箇所への CI 警告 | ✅ T24-BH: `scripts/check_emit_guards.py` 実装。AST で emit_incident 呼出を抽出 → 親 Try に居ない違反を列挙、exit 1。`# noqa: INC001` 抑制マーカ対応、現状は **全 emit 箇所が pass** |
| TR-INC-22 | filelock タイムアウト時のメモリ FIFO 退避 | ✅ T24-BH: `_PENDING_FIFO` (max 100) に退避、次回 emit 成功時に `_flush_pending_fifo()` で bulk merge。超過時は古い順に drop、`dropped_total` をフォールバック logger に残す |
| TR-INC-23 | rotation script の archive ACL 継承 | ✅ T24-BH: `_apply_strict_archive_acl()` で `icacls /inheritance:r` + `/grant:r SYSTEM:(F),Administrators:(F)`。環境変数 `INCIDENT_ARCHIVE_ACL_GRANT` で上書き可。Windows のみ動作 (テスト環境はスキップ) |

### 9.2 残存課題

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| TR-INC-8 | severity の SLO ベース自動判定が無い | `metrics` 層と連携し、SLO 閾値ベースで severity を動的決定。さらに count 急増による escalation (例: 1 時間で count=100 超なら severity 自動昇格) も TR-INC-8 で扱う | Low (将来) |
| TR-INC-14 | 性能: 全件 Read-Modify-Write は N=10,000 超で重い (DR Round 1 C1) | SQLite or in-memory state 層を導入し、JSONL は append-only + periodic flush に切替 | Low (将来) |
| TR-INC-19 | schema_version 改竄対策 (DR Round 2 S-Sec-5) | schema_version をファイルヘッダ (sentinel) に分離、Upsert で上書き不可。M-Sec-4 chain 検証で改竄検出 | Low |
| TR-INC-21 | Replay 攻撃対策 (DR Round 2 C-Sec-2) | 別アプリに「90 日以内の incident_id 重複検知」キャッシュ義務化 | Low |

### 9.3 DR Round 1 で解消済 (T24-BD v1.2、2026-05-25)

| ID | 課題 | 状態 |
|----|------|------|
| TR-INC-3 (旧 Medium → Must 昇格 → 解消) | プロセス間ロック未実装 | ✅ `filelock` 依存追加、`IncidentLogger.use_filelock` で制御。`.lock` ファイル管理を §6.2 に明示。20 件並列 emit テストで count=20 を確認 |
| M2 (schema_version 必須化) | 別アプリとの前方互換性ネゴシエーション欠落 | ✅ `INCIDENT_SCHEMA_VERSION = "1.0"` を全レコードに付与、§2.3 + §6.2 で別アプリの検査義務明文化 |
| M3 (emit 失敗のサイレント握り潰し) | sink 自体が壊れたとき気付けない | ✅ 全組み込み箇所で `except Exception: logger.exception("incident_emit_failed", ...)` フォールバック、§6.2-7 で 24h 沈黙のヘルスチェック義務 |
| S3 (両者使い分け曖昧) | `logger.error` と `emit_incident` の併用指針 | ✅ §5.5 デシジョンツリー追加、組み込み例も整理 |
| S4 (stale tmp 残骸) | `incidents.jsonl.tmp` の自動掃除 | ✅ `IncidentLogger.__post_init__` で age > 60s の `*.tmp` を起動時削除 |
| C2 (fingerprint ガイド薄い) | cardinality 別の dedupe_key 判断基準 | ✅ §5.6 判断基準表 |
| C4 (rotation 冪等性) | 5 分間隔運用と daily archive の使い分け | ✅ §9.2 TR-INC-9 に併記 |

---

## 10. 参照

- `src/feature_locator/observability/incident_logger.py` (実装)
- `src/feature_locator/observability/__init__.py` (公開 API)
- `src/feature_locator/logging_setup.py` (既存マスキング規約)
- `tests/unit/observability/test_incident_logger.py` (テスト)
- `doc/runbooks/db_operations.md` (`PRAGMA quick_check` 等の発火元)
- `doc/runbooks/acl_sync.md` (acl-sync / acl-drift エラー)
- `doc/architecture/folder_structure.md` (`log/` の位置づけ追加対象)

---

*Runbook 起票: T24-BC (2026-05-24) / Incident logging 基盤策定 + 既存 4 トリガ組み込み*

---

## 変更履歴

| 版 | 日付 | 変更内容 |
|----|------|----------|
| v1.0 | 2026-05-24 | 初版 (T24-BC)。incident_logger 基盤実装 + `cli.scan` / `cli.acl_sync` / `cli.acl_drift` / `cli.audit_verify` への組み込み |
| v1.1 | 2026-05-25 | T24-BD 追加組み込み: ▼TR-INC-1 `cli.daily` 末尾に `PRAGMA quick_check` post-hook + CRITICAL emit / ▼TR-INC-2 `scripts/incident_rotate.py` 実装 (resolved purge + 月別 archive) / ▼TR-INC-4 `Category` enum 化 (19 種定義、文字列も後方互換) / ▼TR-INC-6 `auth_service` で lockout 発火を HIGH emit / ▼TR-INC-7 `codex_cli_adapter` post-check で URL/img 検出時 HIGH emit。テスト 20 件全 pass (incident_logger 15 + incident_rotate 5)。残存: TR-INC-3 (filelock) / TR-INC-5 (app service 移動) / TR-INC-8〜12 |
| v1.2 | 2026-05-25 | DR Round 1 (backend-architect) 反映 — 公開可能水準: ▼Must▼ TR-INC-3 (filelock) を Must 昇格 → 解消、クロスプロセス排他で並列 emit 安全性確保 / M2 schema_version フィールド必須化、別アプリの検査義務明文化 / M3 emit 失敗時の logger.exception フォールバック (全 5 箇所) + 24h 沈黙ヘルスチェック規約 ▼Should▼ §5.5 logger.error と emit_incident のデシジョンツリー / §5.6 fingerprint cardinality 判断基準 / S4 stale tmp 自動掃除 (`__post_init__`) ▼テスト▼ 並列 emit (threading × 20) で count=20 検証、schema_version / Category enum / 後方互換 str / stale tmp cleanup 追加。計 22 件全 pass。残存: TR-INC-5 / 8 / 9-15 |
| v1.3 | 2026-05-25 | DR Round 2 (security-engineer) 反映 — 公開可能水準: ▼Must▼ M-Sec-1 値ベース機密検出 (SID/email/JWT/Bearer/API key prefix を全 string 値スキャン、`_sanitize_string_value` 統合関数) / M-Sec-2 §2.1.1 NTFS ACL ガイダンス (operations + SYSTEM 限定、icacls 設定例) / M-Sec-3 §6.1.1 送信前マスキング責務分離 (別アプリ側の通知本文既定スコープを title/severity/category/count/fingerprint/runbook に限定、detail は opt-in) / M-Sec-4 hash chain 改竄検知 (prev_hash + record_hash、verify_chain API) ▼Should▼ S-Sec-1 ANSI escape 除去 + 制御文字 `�` 置換 ▼テスト▼ 値ベース JWT/API key/email 検出、ANSI/制御文字、hash chain 改竄検知、verify_chain 5 件 emit 検証、複合脅威サニタイズ計 9 件追加。観測性合計 34 件全 pass。残存: S-Sec-2/3/4/5 / C-Sec-1〜4 (TR-INC-16〜20 として §9.2 に追加) |
| v1.4 | 2026-05-25 | T24-BE/BF で 5 件解消: ▼T24-BE-a (TR-INC-16): codex 応答遮断、`_detect_external_access_in_response` が遮断文字列を返す ▼T24-BE-b (TR-INC-5): emit を application service 層へ移動 (ScannerService/scan_with_acl/AclSyncService/AuditService)、CLI 薄化 ▼T24-BF-a (TR-INC-15): integration テスト 3 シナリオ (subprocess × 4 並列 100 件 / 1,000 件 distinct + verify_chain / 不正行+truncate 復旧) ▼T24-BF-b (TR-INC-20): `observability/process_runner.py` PROCESS_CRASH wrapper (Windows クラッシュコード / POSIX signal / TimeoutExpired / OSError 分類、CRITICAL emit)、12 件 unit テスト追加 ▼T24-BF-c (TR-INC-9): `scripts/register_rotate_task.ps1` (SYSTEM 権限 daily 00:05、-Unregister 解除、冪等)。観測性 unit 46 件 + integration 3 件全 pass |
| v1.5 | 2026-05-25 | T24-BG で 4 件解消: ▼T24-BG-a (TR-INC-10): `cli.daily` 末尾 `_run_disk_low_postcheck()` 追加。`shutil.disk_usage` で free GB 判定、<1GB=CRITICAL/<5GB=HIGH/<10GB=MEDIUM の disk_low emit。ドライブ別 dedupe_key。閾値超過時のみ phase_records 追加 (既存 daily 互換) ▼T24-BG-b (TR-INC-24): `codex_cli_adapter.generate()` の subprocess.run を `run_with_crash_detection` に置換。codex CLI クラッシュも PROCESS_CRASH として自動 emit ▼T24-BG-c (TR-INC-17): `auth_service` の dedupe_key を `user_id_hash={sha256[:8]}` に変更、recon 緩和 ▼T24-BG-c (TR-INC-18): `_upsert` で severity 降格試行を `tampering_attempts` でカウント、3 回以上で `INCIDENT_TAMPERING_SUSPECT` 別 incident emit。Category enum 拡張。観測性 unit 49 件 + integration 3 件全 pass (合計 239 件 pass、既存 cli/auth/llm 影響なし) |
| v1.6 | 2026-05-25 | T24-BH で 4 件解消: ▼TR-INC-12: 社内 URL allowlist (`INCIDENT_URL_ALLOWLIST` env or `llm.url_allowlist` config)、suffix マッチ判定 ▼TR-INC-13: `scripts/check_emit_guards.py` 実装、AST 解析で `emit_incident` の try/except 抜けを検出 + 抑制マーカ `# noqa: INC001` 対応 ▼TR-INC-22: filelock timeout 時 `_PENDING_FIFO` (max 100) に退避、次回 emit 成功時 `_flush_pending_fifo()` で bulk merge、超過は dropped_total カウント ▼TR-INC-23: rotation `_apply_strict_archive_acl()` で `icacls /inheritance:r /grant SYSTEM:(F)`、env で grant 上書き可、Windows 限定。テスト: 観測性 unit 55 件 (FIFO + URL allowlist 7 件追加) + integration 3 件全 pass (合計 247 件)。残存 4 件 = TR-INC-8/14/19/21 (全 Low / 将来) |
