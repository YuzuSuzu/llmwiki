# Runbook: 観測ダッシュボード (Prometheus + Grafana) (T24-BJ)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-OBS-DASHBOARD-001 |
| 対象 | Feature Locator 全環境 |
| 初版発行日 | 2026-05-25 (T24-BJ / TR-DB-8) |
| 読者 | **管理者 (運用担当 / SRE)** — 開発者・上司は副次的 |
| 目的 | `/metrics` エンドポイント → Prometheus → Grafana で「異常を早く察知 + 容量計画 + DB 健全性監視」を実現 |
| 関連 | `doc/runbooks/incident_logging.md` (incident sink) / `doc/runbooks/db_operations.md` / `doc/architecture/data_model.md` / `grafana/feature_locator_dashboard.json` |
| ⭐ 本番投入判定 | **GO with conditions** (T24-BN-b、`doc/runbooks/go_decision_2026_05.md` 参照) |

---

## 0. クイックリファレンス: 複合障害時の参照順 ⚡

複数 alert が同時発火した時の Runbook 参照順は **`incident_logging.md` §0** に集約しています。本書 (観測ダッシュボード) はそこから参照される 2nd/3rd ステップの位置付けです。

主要シナリオの本書での到達点:

| シナリオ | 本書での確認箇所 |
|---|---|
| DB 破損 + 機密漏洩疑い | §4 アラート yml (同時刻 alert の時系列照合) |
| 認証失敗 burst | §2.1 `fl_incidents_open{severity="high"}` 推移 |
| ディスク枯渇 | §2.1 `fl_disk_free_bytes` + §4 `FL_DiskLowCritical` rule |
| codex 外部アクセス | §2.1 `fl_incidents_open{severity="high"}` + L1↔L2 divergence panel |

詳細手順は `incident_logging.md` §0.1〜0.5 参照。

---

## 1. 本書の位置づけと「誰用か」

### 1.1 読者層と用途

| 読者層 | 主な使い方 | 想定使用頻度 |
|--------|-----------|-------------|
| **管理者 (運用担当)** ← 主対象 | 障害早期発見 / DB 健全性 / 容量計画 / SLO 監視 | 日次 |
| **開発者** (副次的) | 性能ボトルネック調査 / 新機能投入時の影響観察 | 開発時のみ |
| **上司 / 経営** (転用) | 月次報告書の素材 (incident 件数 / ユーザ数推移) | 月次 |
| **エンドユーザ** (対象外) | 別途 Web UI で完結 | — |

本ダッシュボードは **「incident logging が検知した異常を可視化して即対応に繋げる」** + **「定常的な健全性指標を時系列で追跡」** の 2 役を持つ。

### 1.2 incident logging との関係

```
[各 service 層 / cli]
  emit_incident() ─→ log/alert/incidents.jsonl
                         ↓ (file 監視)
                  [メール通知アプリ]  ← 別アプリ管轄、即時通知
                         │
                         │ Prometheus は別経路
                         ↓
              GET /metrics
                         ↓
                [Prometheus サーバ]
                         ↓
                 [Grafana ダッシュボード] ← 本 Runbook 対象
```

**役割分担**:
- メール通知: **個別 incident** の即時アラート
- Grafana: **時系列傾向 + 健全性** の俯瞰

---

## 2. メトリクス一覧

### 2.1 完全リスト (v1.4 時点で 16 メトリクス、L1↔L2 は削除済)

| メトリクス (Prometheus 内部名) | 型 | ラベル | 意味 | 監視意義 |
|-----------|----|--------|------|---------|
| `fl_file_acls_rows` | Gauge | — | file_acls テーブル行数 | 検索結果 0 件症状の早期検知 |
| `fl_feature_acls_rows` | Gauge | — | feature_acls 行数 (派生) | extract 失敗検知 |
| `fl_acl_cache_rows` | Gauge | — | L2 acl_cache 行数 | cache 異常拡大の検知 |
| ~~`fl_l1_l2_divergence`~~ | — | — | **削除済 (M1, TR-DB-9 で復活予定)** | — |
| `fl_db_file_bytes` | Gauge | — | index.db ファイルサイズ | DB 肥大化監視 |
| `fl_wal_file_bytes` | Gauge | — | index.db-wal サイズ | WAL checkpoint 健全性 |
| `fl_body_fts_bytes` | Gauge | — | body_fts インデックスサイズ | FTS5 容量予測 |
| `fl_files_active` | Gauge | — | files テーブル active 件数 | 検索対象数監視 |
| `fl_files_deleted` | Gauge | — | files 論理削除件数 | 削除イベント追跡 |
| `fl_audit_log_last_ts_seconds` | Gauge | — | 直近 audit エントリ unix epoch | 沈黙検知 (M3 ヘルスチェック) |
| `fl_audit_chain_verified_count_total` ※`_total` は prometheus_client 自動付与 | Counter | — | audit-verify 実行累積回数 | 検証実行頻度確認 |
| `fl_disk_free_bytes` | Gauge | `drive` | ドライブ別空き容量 | disk_low の事前判定 |
| `fl_disk_total_bytes` | Gauge | `drive` | ドライブ別総容量 | 使用率算出 |
| `fl_incidents_open` | Gauge | `severity` | 未解決 incident 件数 | 異常状況の俯瞰 |
| `fl_incidents_emit_failed_count_total` ※`_total` 自動付与 | Counter | — | sink 失敗累積 | M3 sink 健全性 |
| `fl_metrics_collect_errors_total` ※`_total` 自動付与 | Counter | `collector` | collector 失敗 (silent stale 防止) | M3 self-health |
| `fl_build_info` | Gauge | `version` | バージョン (常に 1) | デプロイ追跡 |
| `fl_http_request_duration_seconds` | Histogram | `route` / `method` / `status_class` | HTTP リクエスト所要時間 (TR-DB-10) | p50/p95/p99 SLO 監視 |
| `fl_http_requests_total` | Counter | `route` / `method` / `status_class` | HTTP リクエスト累積回数 | リクエストレート / エラー率 |

> **命名規約注記 (S-R2-5 対応)**: Prometheus は Counter に `_total` を自動付与する。Python コード上は `fl_xxx_count` だが、scrape 結果や PromQL では `fl_xxx_count_total` になる。

### 2.2 設計判断: なぜ Gauge と Counter

- **Gauge**: 現在値 (件数 / バイト数 / タイムスタンプ) — Prometheus 標準
- **Counter**: 累積 (失敗回数 / 検証実行回数) — 単調増加、reset 時にゼロ戻り
- **Histogram は採用せず**: 当面はレイテンシ計測ニーズが小さい、API ハンドラ単位で必要になったら追加 (将来課題 TR-DB-10)

---

## 3. セットアップ手順

### 3.1 アプリ側 (Feature Locator)

✅ 既に実装済 (T24-BJ)。`/metrics` エンドポイントが起動時から有効:

```powershell
# 起動 (M4 対応: --workers 1 を必須)
make serve
# 別端末で確認
curl http://localhost:8000/metrics
# Prometheus exposition 形式が返る
```

⚠️ **`uvicorn --workers > 1` で起動しない** (M4 制限事項):
`prometheus_client` の REGISTRY は **プロセス毎独立**。multi-worker で起動すると scrape のたびに別 worker に当たり、TTL キャッシュが効かず、メトリクス値が worker 間でばらつく。
- 単一 worker での運用が前提 (Feature Locator は単一サーバ前提なので問題なし)
- 将来 multi-worker 化する場合は `prometheus_client.multiprocess.MultiProcessCollector` 対応が必要 (TR-DB-14)

### 3.0 Probe matrix (S5 対応 — Kubernetes / サービスマネージャでの使い分け)

| 用途 | エンドポイント | 認証 | 期待される利用者 |
|------|---------------|------|----------------|
| **Liveness probe** | `/health` | なし | 監視システム (プロセス生存確認) |
| **Readiness probe** | `/health` | なし | 監視システム (起動完了確認) |
| **Metrics scrape** | `/metrics` | NW 層で IP allow-list | Prometheus サーバ |
| **業務エンドポイント** | `/search`, `/ask`, ... | 認証必須 | エンドユーザ / API クライアント |

⚠️ **`/metrics` を liveness probe にしない**:
60 秒 TTL キャッシュ越しに 200 を返すため、内部 collector が壊れていても liveness は「正常」と判定される。必ず `/health` を使う。

### 3.2 Prometheus サーバ側

設定例 (`prometheus.yml`):

```yaml
global:
  scrape_interval: 60s    # 1 分間隔 (アプリ内 cache TTL 60s と整合)
  evaluation_interval: 60s

scrape_configs:
  - job_name: 'feature-locator'
    metrics_path: '/metrics'
    static_configs:
      - targets: ['fl-prod-01:8000']    # サーバホスト名:ポート
        labels:
          env: 'production'
          service: 'feature-locator'
```

⚠️ **ネットワークアクセス制御**: `/metrics` は ACL 件数 / disk 容量等を返すため、**IP allow-list で Prometheus サーバからのみアクセス可能** にする。詳細は §5 セキュリティ参照。

### 3.3 Grafana ダッシュボードの取り込み

```
1. Grafana にログイン (管理者権限)
2. Dashboards → New → Import
3. "Upload JSON file" で grafana/feature_locator_dashboard.json を選択
4. データソース選択: Prometheus (上記 scrape_configs で設定したもの)
5. Import
```

取り込み後、4 行構成のダッシュボードが表示される:
- 行 1: **Overview** (severity 別 open incident の現状値)
- 行 2: **ACL Health** (file_acls / feature_acls 推移、L1↔L2 乖離)
- 行 3: **DB Health** (DB / WAL / body_fts サイズ、files 件数)
- 行 4: **Capacity** (disk 空き、使用率推移)
- 行 5: **Audit & Sink Health** (audit 沈黙時間、sink 失敗、検証 rate)

---

## 4. アラート設定例 (Prometheus Alertmanager 用)

`feature_locator_alerts.yml`:

```yaml
groups:
  - name: feature_locator
    interval: 60s
    rules:
      # CRITICAL: 即座に対応
      - alert: FL_CriticalIncidentOpen
        expr: fl_incidents_open{severity="critical"} > 0
        for: 1m
        labels: {severity: critical}
        annotations:
          summary: "Feature Locator CRITICAL incident open"
          runbook: "doc/runbooks/incident_logging.md"

      # HIGH: 5 分以上継続したら通知
      - alert: FL_HighIncidentOpenSustained
        expr: fl_incidents_open{severity="high"} > 0
        for: 5m
        labels: {severity: high}
        annotations:
          summary: "Feature Locator HIGH incident open >5m"

      # DB 破損 → quick_check 失敗の incident は CRITICAL 経由で通知済
      # 直接 disk 監視
      - alert: FL_DiskLowCritical
        expr: fl_disk_free_bytes / (1024*1024*1024) < 1
        for: 2m
        labels: {severity: critical}
        annotations:
          summary: "Feature Locator disk free < 1 GB on {{ $labels.drive }}"
          runbook: "doc/runbooks/db_operations.md#36-t3-リストア-db-上書き"

      - alert: FL_DiskLowWarning
        expr: fl_disk_free_bytes / (1024*1024*1024) < 5
        for: 10m
        labels: {severity: warning}
        annotations:
          summary: "Feature Locator disk free < 5 GB on {{ $labels.drive }}"

      # ACL 0 件症状 (Issue #3)
      - alert: FL_FileAclsEmpty
        expr: fl_file_acls_rows == 0 and fl_files_active > 0
        for: 5m
        labels: {severity: high}
        annotations:
          summary: "file_acls is empty while files exist → acl-sync 未実行"
          runbook: "doc/runbooks/acl_sync.md#3-標準運用フロー"

      # audit 沈黙 (M3 ヘルスチェック相当)
      - alert: FL_AuditSilent
        expr: (time() - fl_audit_log_last_ts_seconds) > 24 * 3600
        for: 10m
        labels: {severity: warning}
        annotations:
          summary: "audit_log silent > 24h, sink may be broken"

      # incident sink 自体の異常
      - alert: FL_IncidentSinkFailing
        expr: increase(fl_incidents_emit_failed_count_total[10m]) > 0
        labels: {severity: high}
        annotations:
          summary: "incident_logger emit failed in last 10m"

      # body_fts 想定超過 (容量計画)
      - alert: FL_BodyFtsLarge
        expr: fl_body_fts_bytes > 10 * 1024 * 1024 * 1024
        for: 1h
        labels: {severity: info}
        annotations:
          summary: "body_fts > 10 GB, consider archival"
```

---

## 5. セキュリティ ⚠️ 本番投入時の必須事項

### 5.1 ネットワーク層 (M2 対応 — Round 1 で「必須」格上げ)

`/metrics` は以下の情報を返すため、**本番では Prometheus サーバからのみアクセス可能** にすることが必須:

| 漏洩リスク | 内容 |
|----------|------|
| 中 | 全 file 件数、ACL ペア件数 (recon 価値) |
| 中 | ドライブ別空き容量 (容量攻撃の事前情報) |
| 低 | open incident の severity 別件数 (具体 incident は含まない) |
| 低 | バージョン情報 (既知脆弱性の特定に使われる可能性) |

**必須対策 (いずれか 1 つ以上)**:
- **オプション 1**: Windows Defender Firewall で 8000 番ポートを **Prometheus サーバ IP のみ** allow
- **オプション 2**: リバースプロキシ (nginx / IIS ARR) で `/metrics` のみ basic auth + IP allow-list
- **オプション 3**: 別ポート (例: 9100) で metrics 専用 listener を立て、本体は localhost bind (TR-DB-15)

設定例 (Windows Defender Firewall PowerShell):
```powershell
New-NetFirewallRule -DisplayName "Feature Locator Metrics" -Direction Inbound `
    -LocalPort 8000 -Protocol TCP -Action Allow `
    -RemoteAddress "192.168.1.50"  # ← Prometheus サーバ IP
```

### 5.2 認証層 (現状の制限事項)

現状は `/health` と同じく **認証なし** (PUBLIC_PATHS に含まれる)。Prometheus は token 認証を扱えるが、本実装は未対応のため **ネットワーク層での制御が必須前提**。

将来的に basic auth / bearer token を追加する場合は TR-DB-16 で扱う。

### 5.3 ラベルの cardinality

`drive` ラベルは最大 数個、`severity` は 5 種で固定 → cardinality 爆発の心配なし。**ユーザ ID やパスなど high-cardinality を絶対にラベルに含めない** こと (将来課題)。

---

## 6. トラブルシュート

| 症状 | 原因 | 対処 |
|------|------|------|
| `/metrics` が 404 | router 未組み込み or アプリ未再起動 | `make serve` 再起動 |
| `/metrics` が 502 | 認証 middleware で弾かれる | `PUBLIC_PATHS` に `/metrics` があるか確認 |
| メトリクスが全て 0 | DB ファイル不存在 / 権限なし | `state/index.db` の存在と read 権限確認 |
| `fl_body_fts_bytes` が 0 | `dbstat` 仮想テーブル無効 | `PRAGMA compile_options` で `ENABLE_DBSTAT_VTAB` 確認 |
| Prometheus scrape 失敗 | ネットワーク到達不可 | curl で直接確認、ファイアウォール確認 |
| Grafana で No Data | scrape 間隔と TTL の不整合 | scrape 60s + 内部 TTL 60s で整合済、Time range を 1h 以上に |
| `fl_l1_l2_divergence` が常に 0 | L1 取得 API 未実装 (TR-DB-9) | 既知の制限、L2 のみ参照 |

---

## 7. 既知の課題 / 修正提案

| ID | 課題 | 提案 | 優先度 |
|----|------|------|--------|
| ~~TR-DB-9~~ | ~~L1 BitMap 取得 API 未実装~~ | ✅ **T24-BM-b で解消**: `L1BitmapCache.total_file_ids()` + `AclCacheOrchestrator.get_l1_stats()` 追加、`collect_l1_stats(orchestrator)` で `fl_l1_sid_count` / `fl_l1_total_file_ids` / `fl_l1_l2_divergence` を実値計算。テスト 2 件追加 | 解消済 |
| ~~TR-DB-10~~ | ~~API ハンドラ別レイテンシ Histogram 未実装~~ | ✅ **T24-BL で解消**: `MetricsTimingMiddleware` 新設、`fl_http_request_duration_seconds{route, method, status_class}` で観測。Grafana panel id=51-53 (request rate / p95 / error rate) 追加 | 解消済 |
| TR-DB-11 | Counter の Push Gateway 連携未対応 | バッチ系 (cli.daily) からのメトリクス push 用に prometheus_client.push_to_gateway | Low |
| TR-DB-12 | Grafana ダッシュボードのテンプレート変数化 | `$env` / `$instance` でマルチ環境対応 | Low (マルチノード化時) |
| TR-DB-13 | アラート yml が CI で検証されていない | `promtool check rules` を CI に組込 | Low |
| TR-DB-14 | multi-worker (uvicorn --workers > 1) 対応 | `prometheus_client.multiprocess.MultiProcessCollector` 導入。現状は単一 worker 前提 (M4) | Low (将来) |
| ~~TR-DB-15~~ | ~~metrics 専用 listener (別ポート)~~ | ✅ **実質対応済 (T24-BK-b)**: `MetricsAclMiddleware` で IP allow-list 制御を実装。同一ポート上でアプリ層 IP 検査 + ネットワーク層制御の二段防御が成立しており、別ポート化は冗長。マルチノード化時に再評価 | 解消済 (二段防御で代替) |
| TR-DB-16 | basic auth / bearer token 認証 | `/metrics` だけに認証を付けるミドルウェア。Prometheus 設定で BasicAuth 渡せる | Low |
| ~~**TR-DB-17**~~ | ~~Hexagonal layer 違反~~ | ✅ **T24-BK-c で解消**: `domain/ports/metrics_source.py` + `infrastructure/observability/sqlite_metrics_source.py` 新設。observability 層は port 経由のみ。Fake source 注入でテスト分離可 | 解消済 |
| **TR-DB-18** | REGISTRY モジュール singleton がテスト分離を阻害 (DR Round 2 M-R2-2) | `MetricsRegistry` クラス化 + `build_registry()` factory + FastAPI `Depends(get_registry)` 注入。`pytest-xdist` 並列実行で偽陽性発生の可能性。**部分対応**: TR-DB-17 で port を Fake 化可能になり、テスト分離は port 経由で代替可能になった。完全解消は v2.0 | Low (代替策あり) |
| **TR-DB-19** | `/metrics` handler が application service を素通り (DR Round 2 M-R2-3) | `MetricsService.collect()` を application 層に新設、handler は service 経由のみ。`config.yaml` から db_path 解決。**現状**: collect_all() で metrics_source 注入可能になったため、handler を application service 化する余地は残るが、port 抽象で必要十分 | Low (代替策あり) |
| TR-DB-20 | collector の単一ファイル分割 (DR Round 2 S-R2-1) | `observability/collectors/{db,disk,incident,build}_collector.py` に分離、`Collector` Protocol 統一 | Low |
| TR-DB-21 | エラーハンドリングの共通デコレータ化 (DR Round 2 S-R2-2) | `@with_collector_error("db")` デコレータ、各 collector で重複コード排除 | Low |
| TR-DB-22 | 設定 external 化 (DR Round 2 S-R2-3) | `config.yaml` に `metrics: {cache_ttl_sec, sqlite_cache_mb}` を追加、`MetricsSettings` (pydantic) 型付け | Low |
| ~~TR-DB-23~~ | ~~テスト階層化~~ | ✅ **部分対応で十分**: T24-BK-c で `test_metrics_source_port.py` 追加 (Fake source 注入 + SQLite contract test + 不存在 DB 復旧)。/metrics スナップショット integration は将来再評価 | 解消済 (代替策十分) |
| TR-DB-24 | build_info に commit SHA / build_date 追加 (DR Round 2 C-R2-2) | `{version, commit, build_date}` ラベル拡張 | Low |
| TR-DB-25 | collector ごとの latency Histogram (DR Round 2 C-R2-3) | `fl_metrics_collect_duration_seconds{collector}` Histogram、TR-DB-10 と統合可 | Low |

---

## 8. 参照

- `src/feature_locator/observability/metrics.py` (実装)
- `src/feature_locator/api/handlers/metrics.py` (FastAPI router)
- `grafana/feature_locator_dashboard.json` (Grafana ダッシュボード JSON)
- `doc/runbooks/incident_logging.md` (incident sink 仕様)
- `doc/runbooks/db_operations.md` (DB 操作 + dbstat)
- `doc/architecture/data_model.md` (テーブル定義)
- Prometheus 公式: https://prometheus.io/docs/prometheus/latest/configuration/configuration/
- Grafana 公式: https://grafana.com/docs/grafana/latest/dashboards/

---

## 変更履歴

| 版 | 日付 | 変更内容 |
|----|------|----------|
| v1.0 | 2026-05-25 | 初版 (T24-BJ)。15 メトリクス定義 + /metrics ハンドラ + Grafana 5 行 ダッシュボード + アラート yml 例 |
| v1.1 | 2026-05-25 | DR Round 1 (devops-architect) 反映: ▼M1 `fl_l1_l2_divergence` 削除 (TR-DB-9 完了まで)、Grafana panel id=12 を "Not Implemented" Markdown に置換 ▼M2 §5 ネットワーク制御を「必須」格上げ + Windows Defender Firewall 設定例 ▼M3 `fl_metrics_collect_errors_count{collector}` Counter 追加、各 _collect_* で失敗時 increment、Grafana panel id=13 で監視 ▼M4 `_MetricsCache.touch()` 公開 + Runbook に `--workers 1` 必須を明記 ▼S2 read-only conn に `PRAGMA query_only/cache_size=-20000/temp_store=MEMORY` 追加 ▼S5 Probe matrix §3.0 追加 (liveness=/health、metrics=/metrics の使い分け、`/metrics` を liveness にしない注意) ▼§7 TR-DB-14 (multi-worker) / TR-DB-15 (専用 listener) / TR-DB-16 (auth) 追加 |
| v1.2 | 2026-05-25 | DR Round 2 (system-architect) 軽量反映 + 残課題明示: ▼S-R2-5 §2.1 命名規約注記追加 (Counter の `_total` 自動付与) ▼§7 残課題に Hexagonal アーキテクチャ債務を明示: **TR-DB-17 (layer 違反) / TR-DB-18 (REGISTRY factory 化) / TR-DB-19 (handler→service)** + Should 群 (TR-DB-20〜25)。v2.0 で port-adapter リファクタを別タスク化。本書 v1.2 は **「公開可能だが将来 refactor 必須」** の判定。観点 1-3 の構造的欠陥は **テスト分離 / 設定外出し / 拡張性** に影響するが、現状の運用には支障なし |
| v1.3 | 2026-05-25 | T24-BK-c で **TR-DB-17 解消**、TR-DB-18/19 を Low (代替策あり) に格下げ: ▼`domain/ports/metrics_source.py` 新設 (`MetricsSourcePort` Protocol + `TableCounts` / `DbFileSizes` dataclass) ▼`infrastructure/observability/sqlite_metrics_source.py` 新設 (SQLite read-only 集計実装、PRAGMA 最適化保持) ▼`observability/metrics.py` の `_collect_db_metrics_from_source()` で port 経由に置換、`sqlite3` 直接 import 削除 ▼`collect_all(metrics_source=...)` で Fake source 注入可能、テスト分離を port レイヤで実現 ▼テスト 9 件追加 (`test_metrics_source_port.py`: FakeMetricsSource / SqliteMetricsSource 実 DB / 不存在 / Protocol 適合)。観測性合計 68 件 + middleware 9 件全 pass。あわせて T24-BK-b で `MetricsAclMiddleware` (TR-DB-15) も追加、IP allow-list で多層防御 |
| v1.4 | 2026-05-25 | T24-BL で **TR-DB-10 解消**、TR-DB-15/23 を「実質対応済」に格下げ: ▼`fl_http_request_duration_seconds` Histogram + `fl_http_requests_total` Counter 追加 (route / method / status_class ラベル、bucket は SLO に合わせた 11 段階) ▼`MetricsTimingMiddleware` 新設、各 HTTP ハンドラの所要時間を計測、`/metrics` 自身は循環防止で除外、`/users/{user_id}` 等の動的部分は route テンプレート化で cardinality 制御 ▼例外時も 5xx として記録 (観測の漏れ防止) ▼Grafana panel 51-53 追加 (request rate / p95 latency / error rate) ▼テスト 6 件追加 (`test_metrics_timing_middleware.py`)、観測性 + middleware 合計 83 件全 pass。残存 Medium は TR-DB-9 (L1 BitMap、別タスク T24-BM-c で起票) のみ |
| v1.5 | 2026-05-25 | T24-BM-b で **TR-DB-9 解消** (最後の Medium 残存課題): ▼`L1BitmapCache.total_file_ids()` 新設 (全 BitMap の file_id 累積件数) ▼`AclCacheOrchestrator.get_l1_stats()` 新設 (sid_count / total_file_ids / hit/miss 取得) ▼`metrics.py` に L1↔L2 divergence Gauge 復活 (`fl_l1_sid_count` / `fl_l1_total_file_ids` / `fl_l1_l2_divergence`)、`collect_l1_stats(orchestrator)` 関数 ▼orchestrator 失敗時は `fl_metrics_collect_errors{collector=l1_stats}` を increment、本体集計は継続 ▼テスト 2 件追加。**残存 Medium 0 件、Low 11 件のみ** で観測ダッシュボードは v2.0 まで安定運用可能 |
