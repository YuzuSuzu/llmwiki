# Runbook: Incident Logging (log/alert/) (T24-BC)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-INCIDENT-LOG-001 |
| 対象 | Feature Locator 全環境 |
| 初版発行日 | 2026-05-24 (T24-BC) |
| 目的 | 異常検知 (DB 破損 / ACL drift / audit chain 切断 / scan エラー等) を `log/alert/incidents.jsonl` に Upsert 方式で集約し、別アプリ (メール通知) がファイル差分から管理者通知を生成できるようにする |
| 関連 | `src/feature_locator/observability/incident_logger.py` / `src/feature_locator/logging_setup.py` / `doc/runbooks/db_operations.md` / `doc/runbooks/acl_sync.md` |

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
│   └─ incidents.jsonl.tmp        ← atomic write 中の一時ファイル (通常存在しない)
└─ alert/archive/                 ← 翌日 00:00 ロール後の長期保管 (将来実装)
    └─ 2026-05/
        └─ incidents-2026-05-23.jsonl
```

> **環境変数 `INCIDENT_LOG_PATH`** で配置先を上書き可 (テスト / staging 用)。

### 2.2 incident レコード (JSON Lines、1 行 1 オブジェクト)

```json
{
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

### 2.4 機密マスキング

`detail` 内の以下キーは自動的に `<hash:xxxxxxxx>` 形式に置換される (`incident_logger._SENSITIVE_KEYS`):

`path / src / dst / root / source_path / folder_path / filename / file_name / feature_name / canonical_name / query / session_id / sid / user_sid / username / user_id / email / csrf_token / bearer_token / token / password / totp_code / totp_secret / db_path`

加えて、string 値中に **絶対パス** (Windows ドライブ / UNC) が埋め込まれていた場合も `_ABS_PATH_PATTERN` で置換される。`logs/feature_locator.log` のマスキング規約と整合 (`logging_setup._SENSITIVE_KEYS`)。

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

| Category | 説明 | 組み込み箇所 |
|----------|------|--------------|
| `acl_sync_error` | acl-sync 実行時にエラー発生 | `cli.py:acl_sync` |
| `acl_drift` | NTFS との ACL drift 検知 | `cli.py:acl_drift` |
| `audit_chain_broken` | audit_log の hash chain 整合性違反 | `cli.py:audit_verify` |
| `scan_error` | scan 中のエラー多発 (≥10 件) | `cli.py:scan` |
| `db_integrity` | (将来) `PRAGMA quick_check` 失敗 | `daily_post_hook` (TR-INC-1) |
| `auth_failure` | (将来) ログイン失敗連続 / brute force | `api/middleware/auth` |
| `disk_low` | (将来) `state/` のディスク空き枯渇 | `daily_post_hook` |
| `llm_error` | (将来) codex CLI 連続失敗 | `infrastructure/llm/codex_cli_adapter` |
| `external_access_blocked` | (将来) codex の外部アクセス試行検知 | 同上 |
| `config_invalid` | (将来) config 読み込み失敗 | `config.loader` |

新規 category 追加時は本表 + `incident_logger.py` のテストを更新する。

---

## 5. 使い方 (組み込み開発者向け)

### 5.1 基本 API

```python
from feature_locator.observability import emit_incident, Severity

emit_incident(
    severity=Severity.HIGH,
    category="db_integrity",
    title="PRAGMA quick_check returned non-ok",
    detail={
        "pragma_result": result,
        "db_path": str(db_path),     # 自動マスキングされる
        "host_disk_free_gb": 12.3,
    },
    source="daily_post_hook",
    runbook="doc/runbooks/db_operations.md#36-t3-リストア-db-上書き",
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

### 6.2 別アプリが守るべき制約

1. **`log/alert/incidents.jsonl` を上書きしない** (本書 sink が atomic write で書く前提)
2. **`log/alert/incidents.jsonl.tmp` を触らない** (atomic write の中間ファイル)
3. **読み取りはストリーミング前提** (将来サイズが MB 級になる)
4. **改行コードは LF 固定** (本書 sink が `newline="\n"` で書く)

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

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| TR-INC-1 | `daily_post_hook` 経路がまだ未実装 (`db_operations.md` TR-DB-5 と同根) | `feature-locator daily` の末尾に `PRAGMA quick_check` 実行と `emit_incident` を追加 | High |
| TR-INC-2 | 翌日 00:00 ロール (archive 移動) が未実装 | `scripts/incident_rotate.py` を実装、タスクスケジューラで daily 実行 | Medium |
| TR-INC-3 | プロセス間ロックなし (複数プロセスから同時 emit で race) | `filelock` ライブラリで cross-process ロック追加、または書込を 1 プロセスに集約 | Medium |
| TR-INC-4 | category の enum 化 | 現状文字列。`Category` enum 化して typo 防止 | Low |
| TR-INC-5 | アプリケーション層 (Application Service) からの emit が CLI 直叩きになっている | Hexagonal Architecture に従い、application service 層に移動 (例: `AclSyncService` 内で emit) | Medium |
| TR-INC-6 | api ハンドラ層 (login 失敗連続等) への組み込み未実装 | `auth_middleware` で連続失敗を検知して emit | Medium |
| TR-INC-7 | codex CLI 外部アクセス試行検知の emit 未実装 | `codex_cli_adapter` の `_post_check_response` で URL/img 検出時に emit | Medium |
| TR-INC-8 | severity の SLO ベース自動判定が無い | `metrics` 層と連携し、SLO 閾値ベースで severity を動的決定 | Low (将来) |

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
