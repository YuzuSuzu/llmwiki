# PoC スパイク計画書: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント | PoC Spike Plan |
| プロジェクト | Feature Locator (社内機能横断検索) |
| バージョン | **0.3 (Draft)** |
| 作成日 | 2026-05-14 |
| 出典 | `04_architecture.md` v0.3 §21.3 / `01_requirements.md` v0.9 §6.3 NFR-P / `02_functional_design.md` v0.3 §4 / §11.6 |
| 対象読者 | PoC 実装着手前のアーキテクト / バックエンド / 品質保証 |
| 位置付け | **実装着手前の設計仮定検証** (実装ではない計画 + サンプル + 合否基準のみ) |

## 改版履歴

| Ver | Date | 内容 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版。アーキ §21.3 の 8 項目を計画化、共通計測環境・サンプルスクリプト・合否判定基準・Plan B を整備 |
| 0.2 | 2026-05-14 | DR1 (backend-architect) 反映。スパイク 01 に Bitmap 構築統合シナリオ追加、スパイク 02 の段別予算/warm 定義明確化、スパイク 04 サーキットブレーカ定量化、スパイク 08 計測プロトコル確立、ダミーデータ詳細補強、NFR-P-09 ファセット明示、FD §11.6.1 との関係明示 |
| 0.3 | 2026-05-14 | DR2 (quality-engineer) 反映。統計プロトコル統一 (N≥200 規定)、CI 統合の所要時間見積追加、決定論性 (Clock Port) 厳格化、Conditional Pass 統一定義、meta.json スキーマ確定、verdict.json 拡張 (plan_b 欄)、報告書テンプレートに再実施欄、グラフ必須種別マッピング、スパイク 08 GC 設定明示、要件再交渉プロトコル整合確認 |

---

## 0. 目次

1. [スパイクの目的と範囲](#1-スパイクの目的と範囲)
2. [共通計測環境](#2-共通計測環境)
3. [スパイク詳細](#3-スパイク詳細)
   - 3.1 [NTFS ACL スループット](#31-スパイク-01-ntfs-geteffectiverightsfromacl-スループット)
   - 3.2 [FTS5 + Bitmap pre-filter p95](#32-スパイク-02-fts5--bitmap-pre-filter-の-p95)
   - 3.3 [UNC SMB スキャンスループット](#33-スパイク-03-unc-smb-スキャンスループット)
   - 3.4 [ネットワーク断シミュレーション](#34-スパイク-04-ネットワーク断シミュレーション)
   - 3.5 [L1 コールドスタート + L2 並列再構築](#35-スパイク-05-l1-コールドスタート時の-l2-並列再構築)
   - 3.6 [audit_log 非同期キュー + バッチ書込](#36-スパイク-06-audit_log-非同期キュー--バッチ書込スループット)
   - 3.7 [Wiki Renderer 全件再生成](#37-スパイク-07-wiki-renderer-全件再生成所要時間)
   - 3.8 [L1 Bitmap 容量実測](#38-スパイク-08-l1-bitmap-容量実測)
4. [並列実施計画](#4-並列実施計画)
5. [リスクと緩和策](#5-リスクと緩和策)
6. [結果報告テンプレート](#6-結果報告テンプレート)
7. [合格時の次アクション](#7-合格時の次アクションpoc-実装着手)
8. [失敗時のエスカレーション](#8-失敗時のエスカレーション)
9. 付録 A: [サンプル Python スクリプト集](#付録-a-サンプル-python-スクリプト集)
10. 付録 B: [pytest-benchmark / pytest-asyncio 等の設定例](#付録-b-pytest-benchmark--pytest-asyncio-等の設定例)

---

## 1. スパイクの目的と範囲

### 1.1 目的

本スパイク群は、**PoC 実装着手前に行う設計仮定の検証**である。Feature Locator は NFR-P-01 (温時 p95 ≤ 600ms 合算) / NFR-P-04 (Bitmap 構築 ≤ 200ms) / NFR-P-08 (UNC スキャン 1 万 / ルート ≤ 15 分) など **定量目標が密** に設定された設計であり、これらが現実の Windows 環境 + SMB + NTFS + SQLite/FTS5 + Roaring Bitmap で達成可能であることを実装前に確認しなければ、後戻りコストが極端に大きくなる。

本計画書のスコープ:

- アーキテクチャ §21.3 に列挙された **8 項目のベンチマーク** の計測計画
- 各項目の **再現可能な計測手順** + **サンプル Python スクリプト** (pytest + pytest-benchmark)
- **Pass / Conditional Pass / Fail** の閾値
- **Fail 時の代替設計 (Plan B)**

本計画書のスコープ外:

- 実際のベンチマーク **実行結果** (本計画書には数値は記載しない、実施後に別 PR で `spike_results/` に記録)
- 機能 (FR) 系の正当性検証 (それは §11.3 F1 gold-set / §11.7 アーキ契約 lint の責務)

### 1.2 合格条件

- 8 項目すべてが **Pass** または **Conditional Pass** (Plan B 適用可能)
- **Fail が 1 件でもあれば PoC 着手不可**、Plan B を採用するか設計を再検討

### 1.3 関連 NFR / アーキ ID マップ

| スパイク | 主要 NFR / アーキ参照 |
|---|---|
| 01. NTFS ACL throughput | NFR-P-04 (200ms 上限) / NFR-P-05 (差分 30 秒) / NFR-C-08 (`NtfsAclProvider`) |
| 02. FTS5 + Bitmap p95 | NFR-P-01 (600ms) / NFR-P-09 (ファセット 100ms) / NFR-P-11 (FTS5 段 200ms) |
| 03. UNC スキャン | NFR-P-08 (≤ 15min) / NFR-R-09 (staging copy) / ADR-016 |
| 04. ネットワーク断 | NFR-R-07 / NFR-R-08 / サーキットブレーカ §4.1 |
| 05. L1 コールドスタート | NFR-P-01 冷時 ≤ 2,000ms / ADR-015 / FD §8.2 thundering herd / FD-M6 |
| 06. audit_log キュー | NFR-O-06 / NFR-S-13 hash chain |
| 07. Wiki Renderer | アーキ §13.x Wiki Renderer / 機能 1,000 件 / 1 分 |
| 08. L1 Bitmap 容量 | NFR-P-10 ベンチ規模 / アーキ 容量試算 / 16GB RAM 制約 |

---

## 2. 共通計測環境

### 2.1 ハードウェア

| 項目 | 仕様 | 備考 |
|---|---|---|
| OS | Windows Server 2022 Standard (build 20348 以上) | 本番想定と同一系統。Server 2019 / Win11 Pro でも動作確認可、ただし結果は Server 2022 を正とする |
| CPU | 8 vCPU (Intel Xeon Gold 6248R 相当 / 物理コア 4 + HT 8) | NFR-P-10 主要シナリオ前提 |
| メモリ | 16 GB DDR4 | アーキ §16 容量試算で「L1 全体上限 1GB」前提と一致 |
| ストレージ | NVMe SSD 500GB、4K random read 100k IOPS 以上 | SQLite ページ I/O の punctuation 効果排除 |
| ネットワーク | 1 Gbps LAN、有線、ジャンボフレーム無効 | NFR-P-08 SMB 前提 |
| ドメイン | Active Directory 参加、サービスアカウント `svc_featlocator` | NTFS ACL Effective Rights 計測の前提 |

### 2.2 ソフトウェア・スタック

| カテゴリ | 採用 | バージョン |
|---|---|---|
| Python | CPython | 3.11.9 (固定) |
| パッケージ管理 | uv | 0.4.x |
| benchmark | `pytest` + `pytest-benchmark` | pytest 8.x / pytest-benchmark 4.x |
| async | `pytest-asyncio` | 0.23.x |
| Roaring Bitmap | `pyroaring` | 1.0.x |
| SQLite | `sqlite3` (CPython 同梱) + `pysqlite3-binary` (FTS5 オプション付) | 3.45.x |
| Windows API | `pywin32` | 306 |
| 負荷生成 | `locust` | 2.x (Spike 02, 05, 06 で使用) |
| 統計 | `numpy` + `scipy.stats` | numpy 1.26 / scipy 1.12 |
| 可視化 | `matplotlib` + `pandas` | 描画は `spike_results/<id>/plot.png` |

### 2.3 計測ツールと使い分け

| ツール | 用途 | スパイク |
|---|---|---|
| `pytest-benchmark` | 関数粒度のスループット / レイテンシ (in-process) | 01, 05, 07, 08 |
| `locust` | HTTP 負荷生成 (100 同時並列、warmup → measure 区間分離) | 02, 04, 06 |
| `hyperfine` | プロセス起動を含む CLI 全体 (Renderer など) | 07 (補助) |
| `psutil` + `tracemalloc` | RSS / Peak / Heap 計測 | 08 |
| Windows Performance Recorder (WPR) | I/O / context-switch / page-fault プロファイリング | 01, 03 (深掘り時のみ) |
| `tc` (WSL2) / `clumsy` (Win) | 帯域絞り / 遅延 / 切断のネットワーク劣化シミュレーション | 04 |

### 2.4 計測手法 (統計プロトコル、v0.3 で統一)

すべてのスパイクで以下を遵守する。

1. **環境固定**: 同一マシン、他プロセス停止、Windows Update 一時無効化、Defender リアルタイム除外を計測対象パスに設定 (NFR の評価は実環境想定なので、Defender 有効版も別途参考計測)
2. **Warmup**: 各ベンチで最初の 10% (または 3 回) は **計測対象外** とする (`pytest-benchmark` の `--benchmark-warmup-iterations=3`)
3. **試行数 (v0.3 で厳格化・DR2 Critical 1)**:
   - **p50 評価まで**: N ≥ 90 (3 ラウンド × N=30)
   - **p95 評価**: **N ≥ 200** (信頼区間幅 ±5% 以内の必要条件)
   - **p99 評価**: N ≥ 500
   - 該当スパイク: p95 評価を行う **02 / 04 / 05 / 06 / 07 は N ≥ 200 必須**、08 (容量) と 01 / 03 (スループット主体) は N ≥ 90 可
4. **記録統計量**: `p50 / p90 / p95 / p99 / max / mean / stddev / min`、加えて **95% 信頼区間 (bootstrap、`scipy.stats.bootstrap`、n_resamples=10000)**
5. **外れ値**: **Tukey の IQR ルール (k=3.0) で記録上の外れ値マーク**、ただし **削除しない** (p95 評価の正当性確保)。外れ値率 > 5% の場合は notes.md に異常記録、再計測を検討
6. **再現性 (v0.3 で Clock Port 厳格化・DR2 Critical 3)**:
   - 乱数: `PYTHONHASHSEED=0` + `random.seed(42)` + `numpy.random.seed(42)`
   - **Clock**: レイテンシ計測自体は `time.perf_counter()` 直接利用 OK (計測の本質)。**業務ロジック側 (audit_log の hash chain、TTL 判定など) には `FakeClock` 注入必須** (NFR-M-12 整合)。具体的には スパイク 06 の hash chain 入力に `time.time()` を使うことを禁止し、`fake_clock.now()` を注入する
   - FileSystem: テスト用 staging も `InMemoryFileSystem` または明示的な `tmp_path` を使用、絶対パスのハードコード禁止
7. **GC 設定 (v0.3 で明示・DR2 Major 7)**:
   - 既定: `--benchmark-disable-gc` (CPU バウンド計測の歪曲回避)
   - **例外**: スパイク 08 (L1 Bitmap 容量) は **GC を有効化** して計測 (Roaring C 側の free を含めた真の RSS 評価のため)
8. **結果保存**: `spike_results/<spike_id>/<YYYYMMDD-HHMMSS>/` 配下に CSV + JSON + `meta.json` (環境スナップ) + `plot.png` を出力
9. **スパイク間干渉対策 (v0.3 新規・DR2 Major 5)**:
   - **シリアル実行義務**: 同一マシンで複数スパイクを並列実行しない。`pytest-xdist` 不使用、`pytest -x --maxfail=1` で逐次
   - **同時実行禁止ペア**: (02 ↔ 05) は SQLite/FTS5 を共有するため不可、(01 ↔ 04) は ACL ストアを共有するため不可
   - ジョブスケジューラ: GitHub Actions の `concurrency.group=spike-runner` でシリアル化

### 2.5 ダミーデータ生成

すべてのスパイクで共通の **ダミーデータ生成スクリプト** `scripts/generate_dummy_data.py` を使用する。

**スキーマ準拠**: NFR-O-01 (PoC スキーマと本番スキーマ同一) に従い、生成データは **本番スキーマと完全同一の DDL** に投入する。語彙分布の差は NFR-O-05 本番昇格時に再校正する。

```
scripts/generate_dummy_data.py
  --files 10000           # ファイル数 (10000 / 100000 を切替)
  --users 100             # ユーザ数 (≒ SID 数)
  --visibility-rate 0.5   # 可視率 (0.1 / 0.5 / 0.9)
  --extensions .xlsx,.docx,.md,.pdf
  --depth 5               # フォルダ階層深さ
  --seed 42
  --output state/spike_fixtures/
```

**生成物**:

- `files.sqlite` (FTS5 indexed、本番スキーマと同一 DDL)
- `acl_matrix.json` (SID × file_id → R/W bool)
- `target_root/` 配下のダミーファイル (拡張子別、適切な ACE 付き NTFS ACL を `icacls` で設定)
- `dummy_sids.txt` (SID 100 件、AD テスト OU の機械生成アカウント)

**本番スキーマ準拠の詳細 (v0.2、DR1 Major 7 対応)**: 投入対象テーブルは FD §3 DDL の以下 (主要のみ):

- `files` / `file_acls` / `acl_cache` / `feature_acls` / `features` / `file_groups` / `audit_log` / `acl_sync_state` / `acl_invalidation_queue`

ACE 設定の **`icacls` 構文例** (target_root のダミーファイル):

```powershell
# 基本 ACE (svc_featlocator は読込のみ、target_roots Read-Only 強制)
icacls "C:\spike_fixtures\target_root\file_00001.txt" `
  /inheritance:r `
  /grant:r "SVC_FEATLOCATOR:(R)" `
  /grant:r "DOMAIN\TestUser_01:(R)" `
  /grant:r "DOMAIN\TestUser_02:(R)"

# 可視性切替 (TestUser_03 は不可視)
icacls "C:\spike_fixtures\target_root\file_00002.txt" /remove "DOMAIN\TestUser_03"

# 全 ACE 設定後の検証 (各ファイルの DACL が想定通りか)
icacls "C:\spike_fixtures\target_root\file_00001.txt" /verify
```

NTFS ACL 設定の自動化は `scripts/apply_dummy_acls.ps1` (PowerShell) で `acl_matrix.json` を読込みつつバルク適用する。10,000 ファイル設定で約 1〜2 分を見込む。

ダミーファイル内容: **Lorem ipsum + ランダム選択された 200 語彙**。語彙コーパスは `scripts/lorem_jp.txt` (PoC 用 5,000 語) を参照。**本番語彙との分布差は NFR-O-05 で再校正フェーズに送る** (本スパイクで保証する事項ではない)。

### 2.6 結果フォーマット

```
spike_results/<spike_id>/<YYYYMMDD-HHMMSS>/
├── meta.json           # 環境スナップ (OS, CPU, RAM, Python, deps freeze)
├── raw.csv             # 全試行の生データ (試行 ID, 時刻, 値, ラベル)
├── summary.json        # p50/p95/p99/CI/外れ値件数
├── plot.png            # 箱ひげ図 + 散布図 (種別は §6.1 必須マッピング参照)
├── verdict.json        # {"verdict": "pass|conditional|fail", "rationale": "..."}
└── notes.md            # 実施者所感、Anomaly 記録、再実施履歴
```

**`meta.json` スキーマ (v0.3 で確定・DR2 Major 6)**:

```json
{
  "spike_id": "01",
  "timestamp_utc": "2026-05-21T07:23:11Z",
  "operator": "user@example.com",
  "host": {
    "os": "Windows Server 2022",
    "windows_build": "20348.2402",
    "kb_hotfixes": ["KB5034122", "KB5034441"],
    "cpu_model": "Intel Xeon Gold 6248R",
    "cpu_cores_logical": 8,
    "cpu_governor": "high_performance",
    "ram_gb": 16,
    "storage_type": "NVMe SSD"
  },
  "runtime": {
    "python_version": "3.11.9",
    "pyroaring_version": "1.0.0",
    "pywin32_version": "306",
    "sqlite_version": "3.45.1"
  },
  "environment": {
    "defender_realtime_enabled": false,
    "defender_excluded_paths": ["C:\\spike_fixtures"],
    "windows_update_paused_until": "2026-05-22",
    "domain_controller": "dc01.example.lan",
    "dc_response_time_ms_baseline": 12,
    "network_bandwidth_mbps_baseline": 940
  },
  "deps_freeze_sha256": "9f8a7b6c..."
}
```

**`verdict.json` スキーマ (v0.3 で拡張・DR2 Major 8)**:

```json
{
  "spike_id": "01",
  "verdict": "pass",
  "metrics": {"p95_ms": 4823.1, "ci_95_lower": 4711, "ci_95_upper": 4937, "n_samples": 200, "outlier_count": 4},
  "threshold": {"target_ms": 5000, "operator": "<="},
  "rationale": "p95 と CI 上限とも閾値内",
  "plan_b_applicable": false,
  "plan_b_id": null,
  "requires_requirement_change": false,
  "requires_arch_change": false,
  "operator": "user@example.com",
  "timestamp_utc": "2026-05-21T07:23:11Z",
  "re_execution_count": 0,
  "previous_verdict_id": null
}
```

**Conditional Pass 統一定義 (v0.3 新規・DR2 Critical 4)**:

Conditional Pass は以下の **3 条件すべて** を満たす場合のみ宣言可能:

1. **数値**: p95 が閾値の **+15% 以内** (一部スパイクで個別に明示、例: スパイク 02 は ±15%、スパイク 03 は ±25% など §3.X に記載)
2. **Plan B 適用可能**: 当該スパイクの §3.X.4 Plan B のうち **少なくとも 1 つが実装可能** (要件・アーキ変更不要、もしくは既決事項の範囲内)
3. **影響範囲限定**: Plan B 適用が **他スパイクの判定を変更しない** (連鎖 Fail を引き起こさない)

これら 3 条件のいずれかが満たされない場合は **Fail**。Conditional Pass は最大 2 件まで許容、3 件以上の場合は §8 エスカレーション発動。

---

## 3. スパイク詳細

### 3.1 スパイク 01: NTFS `GetEffectiveRightsFromAcl` スループット

#### 3.1.0 目的

`NtfsAclProvider` (NFR-C-08) のコア API `win32security.GetEffectiveRightsFromAcl` (もしくは `GetEffectiveRightsFromAclW`) のスループットが、想定並列度 (1 / 10 / 50 / 100) で **NFR-P-04 / NFR-P-05 / NFR-P-11 の予算配分** に耐えるかを検証する。

**v0.2 拡張 (DR1 Critical 1)**: 単体 ACL 評価のスループット計測に加え、**NFR-P-04 (10 万ファイル × 1 ユーザの可視 Bitmap 構築 ≤ 200ms)** を満たすための「ACL 評価 → Bitmap への bit 集約」までを含めた **統合シナリオ** をサブベンチ §3.1.6 として追加する。これにより NFR-P-04 達成判定が可能になる。

**仮定**:

- 1 ファイル評価は **2 ms** で完了する (PoC 設計の暗黙仮定)
- 100 並列で 1 万ファイル → 5 秒以内 (= NFR-P-05 の 1 / 6)
- 並列度上昇によるスケーリング効率 ≥ 0.6 (理想線形比 60% 維持)
- **L2 ヒット時の Bitmap 構築は ≤ 50ms** (NFR-P-11 ACL 段予算)、L2 ミス時の NTFS pull は非同期 (NFR-P-11 注記)

#### 3.1.1 計測手順

1. ダミーデータ `--files 10000 --users 1` を生成、`target_root/` に NTFS ACL を `icacls` で設定 (各ファイルに 3 ACE: Domain Users:R, svc_featlocator:R, テスト SID:R)
2. テスト SID で `GetEffectiveRightsFromAcl` を **1 ファイル単独計測** → 2 ms 仮定の妥当性確認 (warm 後)
3. `ThreadPoolExecutor(max_workers=P)` で並列度 `P ∈ {1, 10, 50, 100}` を切替え、各 1 万ファイル評価の total elapsed を計測
4. **異常系**: 削除済み path / 権限なし path / シンボリックリンクを各 1% 混入、例外発生時の追加コストも記録
5. **メモリ計測**: `tracemalloc.start()` + `get_traced_memory()` で peak メモリを記録

#### 3.1.2 期待結果

| 並列度 | 期待 total elapsed | 期待 per-file p95 | 期待 RSS 増分 |
|---|---|---|---|
| 1 | ≤ 22 秒 (2.2 ms × 10k) | ≤ 3 ms | ≤ 50 MB |
| 10 | ≤ 3 秒 | ≤ 5 ms | ≤ 80 MB |
| 50 | ≤ 1.0 秒 | ≤ 20 ms | ≤ 150 MB |
| 100 | ≤ 0.8 秒 | ≤ 40 ms | ≤ 200 MB |

#### 3.1.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 全並列度で期待値内、かつ 100 並列で **エラー率 < 0.1%** |
| **Conditional Pass** | 100 並列で期待 ±20% (~ 1.0 秒)、エラー率 < 0.5%、GIL 競合の挙動が説明可能 |
| **Fail** | 100 並列で 2.0 秒超 / エラー率 ≥ 1% / RSS が 500MB 超 |

#### 3.1.4 Fail 時の代替設計 (Plan B)

1. **Plan B-1**: `concurrent.futures.ProcessPoolExecutor` への切替 (GIL 回避、ただし pickle コストと SID コンテキスト共有コストを再計測)
2. **Plan B-2**: NTFS Effective Rights を **諦めず、別実装** に切替 (`pywin32` の低レベル API: `LookupAccountSidW` + `AuthzAccessCheck` 直接呼出)
3. **Plan B-3 (要件再交渉)**: NFR-P-05 を「1,000 ファイル 30 秒」→「1,000 ファイル 60 秒」に緩和、L3 イベント駆動の頻度上げで補償
4. **Plan B-4 (アーキ変更)**: 「all-or-nothing 評価」を「サンプリング評価 + 楽観的 cache」に変更、不整合検出時のみ再評価

#### 3.1.5 関連要件 / アーキ ID

- NFR-P-04 / NFR-P-05 / NFR-P-11 (ACL 50ms 段予算)
- NFR-C-08 (`NtfsAclProvider` 具象クラス)
- アーキ §5.2 ACL Authority / §16 容量試算

#### 3.1.6 サブベンチ: 可視 Bitmap 構築統合シナリオ (v0.2 新規・DR1 Critical 1 対応)

**目的**: NFR-P-04 (10 万ファイル × 1 ユーザで Bitmap 構築 ≤ 200ms) を直接検証。スパイク 01 単体は ACL 評価器のスループットのみで NFR-P-04 と直結しないため、L2 ヒット相当の Bitmap 構築シナリオを追加。

**手順**:

1. ダミーデータ `--files 100000 --users 1 --visibility-rate 0.5` 投入、`acl_cache` (L2 SQLite) を **事前 populate** (L2 ヒット前提)
2. `build_visible_bitmap(sid)` を実装相当のスケルトンで呼出 (L2 SQLite から SID の可視 file_id 集合を SELECT → `BitMap()` 構築)
3. warmup 3 回後、200 試行で p50/p95/p99 を計測

**期待**: L2 ヒット時 p95 ≤ 50 ms、p99 ≤ 80 ms (NFR-P-11 ACL 段予算 50 ms と一致)

**合否**: Pass = p95 ≤ 50 ms / Conditional = 50〜80 ms / Fail = > 100 ms

**Plan B**: L2 SELECT を `ATTACH DATABASE` 経由でメモリ DB に複製、もしくはアプリ起動時に L2 全 SID 分を事前ロード。

---

### 3.2 スパイク 02: FTS5 + Bitmap pre-filter の p95

#### 3.2.0 目的

検索本体 (`SearchEngine.match`) の **NFR-P-11 FTS5 段予算 (≤ 200ms)** が **可視率 × コーパス規模** の 6 マトリクスで満たされるかを検証する。**注意 (DR1 Critical 2)**: 本スパイクは **FTS5 段のみ** を測定し、**リランキング段 / 最終 AccessCheck 段 / ファセット集計段は別途**。NFR-P-01 合算 600ms の判定は本スパイクの結果と各段別 (リランキングは未スパイク・実装後実測予定、ファセットは §3.2.6 サブベンチ) を集約して行う。

**warm 定義 (DR1 Critical 3 対応)**: NFR-P-01 「同一クエリを 3 回連続実行し、3 回目以降を計測」に厳密に従い、**同一 (query, sid) ペアで 3 回 warmup → 200 試行を計測** とする。warmup 中の試行は raw.csv に記録するが summary.json の p95 計算からは除外。

**仮定**:

- FTS5 MATCH 単独は 1 万ファイルで p95 ≤ 80ms (LIKE クエリ無 / `MATCH` 利用)
- Bitmap pre-filter (AND 演算) は p95 ≤ 30ms
- 合算 p95 ≤ 200ms (NFR-P-11 FTS5 段予算)
- **ファセット集計 (NFR-P-09 ≤ 100ms)** はサブベンチ §3.2.6 で別途検証

#### 3.2.1 計測手順

1. ダミーデータを `--files {10000, 100000} --visibility-rate {0.1, 0.5, 0.9}` の **6 組** で生成
2. `Fts5LexicalEngine.match(query, visible_bitmap, limit=100)` を **直接 (HTTP を介さず)** in-process で呼出、p50/p95/p99 を計測
3. クエリ語彙は `scripts/spike02_queries.txt` (50 種、ランダムサンプリング)
4. **キャッシュ条件分離**: cold (起動直後) / warm (3 回目以降) で別計測
5. **比較対象**: pre-filter なし (Bitmap=ALL) との差分も同時に記録 (Bitmap 演算オーバヘッドの抽出)

#### 3.2.2 期待結果

| コーパス | 可視率 | 期待 p95 (warm) | 期待 p95 (cold) |
|---|---|---|---|
| 1 万 | 10% | ≤ 120 ms | ≤ 300 ms |
| 1 万 | 50% | ≤ 200 ms | ≤ 400 ms |
| 1 万 | 90% | ≤ 250 ms | ≤ 500 ms |
| 10 万 | 10% | ≤ 250 ms | ≤ 600 ms |
| 10 万 | 50% | ≤ 400 ms | ≤ 900 ms |
| 10 万 | 90% | ≤ 500 ms | ≤ 1200 ms |

#### 3.2.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 主要シナリオ (1 万 × 50%) で **p95 ≤ 200ms (warm)** かつ全シナリオで期待 ±15% 以内 |
| **Conditional Pass** | 1 万 × 50% は満たすが、10 万シナリオで期待 ±30% 以内 (NFR-P-03 視野扱い) |
| **Fail** | 1 万 × 50% で p95 > 250ms / 10 万 × 50% で p95 > 1,200ms |

#### 3.2.4 Plan B

1. **B-1**: FTS5 → FTS5 + `fts5vocab` 補助テーブル、`rank` カスタム化
2. **B-2**: Bitmap AND を **Roaring に limit 適用** (top-K 早期打ち切り) し、後段リランキング段で再選別
3. **B-3**: NFR-P-11 配分を再交渉 (FTS5 200ms → 250ms、リランキング 150ms → 100ms)
4. **B-4**: `EXPLAIN QUERY PLAN` 結果から index hint / `MATCH` 構文最適化

#### 3.2.5 関連 ID

NFR-P-01 / NFR-P-09 / NFR-P-11 / NFR-C-07 (SearchEngine 抽象) / FD §4 / §4.1

#### 3.2.6 サブベンチ: ファセット集計遅延 (v0.2 新規・DR1 Minor 12 対応)

**目的**: NFR-P-09 (ファセット集計の追加遅延 ≤ 100ms、合算 600ms に含まれる) を直接検証。

**手順**:

1. スパイク 02 と同じデータセット (1 万 × 可視率 50%) で `FacetAggregator.aggregate(hits, facets, visible)` を直接呼出
2. ファセット種別: `{folder, year, owner, extension}` の 4 軸同時集計
3. 200 試行、p50/p95/p99 計測

**期待**: p95 ≤ 80 ms (NFR-P-09 100ms に対し 20ms マージン)

**合否**: Pass = p95 ≤ 80 ms / Conditional = 80〜100 ms / Fail = > 100 ms

**Plan B**: ファセット軸を 4 → 3 に削減 / 事前集計テーブル `feature_facets_cache` 導入。

---

### 3.3 スパイク 03: UNC SMB スキャンスループット

#### 3.3.0 目的

NFR-P-08 (1 ルートあたり 1 万ファイルの差分検知を ≤ 15 分) が SMB / 1Gbps LAN / Read-Only 強制下 (ADR-011) / staging copy あり (ADR-016 / NFR-R-09) で達成可能かを検証する。

#### 3.3.1 計測手順

1. 別マシン (ファイルサーバ役) を 1Gbps LAN で接続、SMB 共有 `\\fileserver\share\` を公開
2. `target_root` 上に 1 万ファイル (Office 系 50% / .md 30% / .pdf 20%)、平均サイズ 80KB、最大 5MB を配置
3. `target_roots` の ACL を **Read-Only** に設定 (svc_featlocator:R のみ)、書込が物理的に不可能であることを `icacls` で確認
4. PoC Scanner の差分検知ロジック (mtime + size) を実装相当のスケルトンで模擬、全件初回スキャン + 差分 1,000 ファイル変更時の 2 シナリオを計測
5. **staging copy 込み**: Office 系ファイル (50%) のみ `state/staging/` への copy → 変換シミュレーション (`time.sleep(50ms)` で代替) → 削除
6. **TTL 動作**: GC ジョブが mtime 基準で 1 時間超の staging を破棄することを確認

#### 3.3.2 期待結果

| シナリオ | 期待時間 |
|---|---|
| 全件初回 (1 万) | ≤ 12 分 |
| 差分 (1,000 ファイル) | ≤ 90 秒 |
| staging copy ピーク使用量 | ≤ 500 MB (同時 50 ファイル分) |

#### 3.3.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 全件 ≤ 15 分、差分 ≤ 2 分、書込違反 0 件 (検証手段: FD §11.7.2 `scripts/lint_storage_readonly.py` + Scanner プロセスの ACL 違反 syscall 監視 `Process Monitor` ログ) |
| **Conditional Pass** | 全件 15〜18 分 (±20%)、Plan B 適用で 15 分以内達成見込み、書込違反 0 件 |
| **Fail** | 全件 > 20 分 / 書込違反 ≥ 1 件 (NFR-S-24 違反は即時 Fail、Plan B 不可) / staging GC が機能しない |

**Read-Only 強制検証 (DR1 Major 8 対応)**: NFR-S-24 (Scanner の target_root へのアクセスは読込専用) の検証手段として、(i) FD §11.7.2 の `scripts/lint_storage_readonly.py` を CI で実行、(ii) Scanner プロセスを Process Monitor (procmon.exe) で監視し target_root への `WriteFile` / `SetFileInformation` syscall が 0 件であることを実機検証、の 2 段で担保する。

#### 3.3.4 Plan B

1. **B-1**: `os.scandir()` → Win32 `FindFirstFileExW` 直接呼出、`FIND_FIRST_EX_LARGE_FETCH` フラグ利用
2. **B-2**: SMB クライアントオプション (`smbclient.ClientConfig`) で大ブロック転送
3. **B-3**: 差分検知を **ファイル系 USN Journal 監視** (NTFS) に切替 (ローカルマウントのみ可、UNC 側は非該当)
4. **B-4**: NFR-P-08 緩和 (≤ 15 分 → ≤ 20 分)、夜間バッチ運用前提

#### 3.3.5 関連 ID

NFR-P-08 / NFR-R-09 / NFR-S-24 / ADR-011 / ADR-016 / FD §4.1 §4.1.2

---

### 3.4 スパイク 04: ネットワーク断シミュレーション

#### 3.4.0 目的

NFR-R-07 (UNC ルート 1 つが到達不能でも他継続) / NFR-R-08 (タイムアウト 30 秒 × 3 回 → サーキットブレーカ) が想定通り動作することを検証。**他ルートのスキャン継続 + 検索 API の継続応答** が両立するかを実機で確認する。

#### 3.4.1 計測手順

1. 2 つの UNC ルート (`\\fs01\share` / `\\fs02\share`) を構成、各 5,000 ファイル
2. スキャナ + API を起動、定常状態を確認
3. `clumsy` (Windows ネットワーク条件シミュレータ) または iptables/Windows Firewall で **`fs01` の SMB ポート (445/tcp) を完全遮断**
4. 以下を 10 分間継続観測:
   - `fs02` 側のスキャン継続率 (期待: 100%)
   - `/search-feature` / `/health` API の応答 (期待: 200 OK 継続)
   - `fs01` ルートのサーキットブレーカ状態遷移 (closed → open へ N 回連続失敗で遷移)
   - リトライ間隔 / バックオフ動作
5. `fs01` 復旧 (遮断解除) 後の half-open → closed 遷移を確認

#### 3.4.2 期待結果 (v0.2 で定量化、DR1 Major 5 対応)

| メトリクス | 期待値 | 出典 / 根拠 |
|---|---|---|
| サーキットブレーカ open 遷移時間 | ≤ 30 秒 (= 30 秒 timeout × 3 回 / 並列発射 = 約 30 秒) | NFR-R-08 タイムアウト 30 秒・リトライ 3 回 |
| サーキットブレーカ open に要する **連続失敗回数** | **N = 3 回連続** | NFR-R-08 リトライ 3 回と整合 |
| half-open リトライ間隔 | 30 秒 (固定) | サーキットブレーカ標準動作 |
| half-open 試行成功 → closed | 1 回成功で closed | サーキットブレーカ標準動作 |
| 復旧自動検知時間 | ≤ 60 秒 (open 後 30 秒 wait + 1 回試行) | 上記から算出 |
| `fs02` スループット影響 | ≤ 5% (CPU 競合のみ) | 別ルートの非干渉性 |
| `/search-feature` p95 影響 | ≤ 100 ms (NFR-P-01 マージン 50ms + ヘッドルーム 50ms) | NFR-P-11 マージン |
| `/health` `roots[fs01].status` | "circuit_open" を 1 秒以内に反映 | ヘルスチェックの即時性 |
| 切断中の `fs01` リクエストレスポンス | 即時 503 (サーキットブレーカ open 後は I/O を試みない) | サーキットブレーカ標準 |

#### 3.4.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | §3.4.2 全期待値達成 (連続失敗 N=3、open 30 秒以内、closed 60 秒以内、`fs02` 影響 ≤ 5%) |
| **Conditional Pass** | サーキットブレーカ遷移は機能 (open ≤ 60 秒)、復旧検知遅延が 60〜180 秒、`fs02` 影響 5〜10% |
| **Fail** | `fs02` 側がスタール (スループット低下 > 10%) / `/search-feature` が 503 を返す / サーキットブレーカが N=3 失敗後も open にならず無限リトライ / `/health` ステータス未反映 |

#### 3.4.4 Plan B

1. **B-1**: タイムアウト値を再調整 (30 秒 → 15 秒)、リトライ回数を削減 (3 → 2)
2. **B-2**: サーキットブレーカライブラリ採用 (`pybreaker` または自前 → `aiocircuitbreaker`)
3. **B-3**: ヘルスチェックとスキャナの実行スレッド分離 (ヘルスチェックは別 task)

#### 3.4.5 関連 ID

NFR-R-07 / NFR-R-08 / FD §4.1 §4.1.2 / NFR-O-04

---

### 3.5 スパイク 05: L1 コールドスタート時の L2 並列再構築

#### 3.5.0 目的

ADR-015 (Bitmap snapshot 永続化非採用) を踏まえ、サーバ再起動直後の **100 SID 同時アクセス** で **NFR-P-01 冷時 p95 ≤ 2,000 ms** が達成可能か、かつ **thundering herd が抑制される** ことを検証。

**FD §11.6.1 との関係 (DR1 Major 6 対応)**: FD §11.6.1 は **実装後の性能テスト (CI 月次)** として同一シナリオを規定している。本スパイクはその **実装着手前の事前検証** に位置付け、合格基準を **一部厳格化** している:

| 基準 | FD §11.6.1 (実装後 CI) | 本スパイク §3.5 (実装前) |
|---|---|---|
| p95 | ≤ 2,000ms | ≤ 2,000ms (同一) |
| `inflight_dedupes` | ≥ 0 (機能していれば可) | ≥ 80 (singleflight が **実質効いている** ことを確認、より厳格) |
| `semaphore_wait_ms` p95 | ≤ 1,500ms (同一) | ≤ 1,500ms (同一) |
| エラー率 | < 0.1% (同一) | < 0.1% (同一) |
| 収束時間 | 規定なし | ≤ 30 秒 (新規) |

本スパイクで `inflight_dedupes ≥ 80` を要求するのは、実装スケルトンが singleflight 機能を正しく実装していることを **実装前** に検証するためである。実装本番では FD §11.6.1 の緩い基準 (≥ 0) で CI 通過させる。

#### 3.5.1 計測手順

1. ダミーデータ `--files 10000 --users 100 --visibility-rate 0.5` 投入
2. サーバ起動、warmup ジョブを **無効化** し L1/L2 cache を完全削除
3. サーバ起動 直後 (warm 前) に locust で **100 SID 同時** `GET /search-feature?query=A機能` を発射 (`spawn_rate=100/s`、ピーク 100 並列を維持)
4. 30 秒間 RPS 一定で継続
5. 計測:
   - 各リクエストの p50/p95/p99
   - `acl.l1.inflight_dedupes` カウンタ (singleflight 統合回数)
   - `acl.l2.semaphore_wait_ms` (Semaphore(8) の wait 分布)
   - L2 SQLite 読込 IOPS
   - エラー率 (timeout, 503)

#### 3.5.2 期待結果

- 全リクエスト **p95 ≤ 2,000 ms** (NFR-P-01 冷時)
- `inflight_dedupes ≥ 80` (100 並列の 80% 以上が dedupe される)
- `semaphore_wait_ms` p95 ≤ 1,500 ms (FD-M6)
- エラー率 < 0.1%
- 30 秒経過後の RPS は **p95 ≤ 600 ms (warm)** 域に収束

#### 3.5.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 全期待値達成、収束時間 ≤ 30 秒 |
| **Conditional Pass** | p95 が 2,000〜2,500 ms (±25%)、収束 30〜60 秒、Plan B 適用見込みあり |
| **Fail** | p95 > 3,000 ms / `inflight_dedupes < 50` (singleflight 機能不全) / エラー率 ≥ 1% |

#### 3.5.4 Plan B

1. **B-1**: Semaphore 値の再調整 (8 → 16 もしくは 4)、CPU コア数に依存
2. **B-2**: warmup ジョブ採用 (起動時にアクティブユーザ TOP N の Bitmap を事前構築) — ただし起動時間トレードオフ
3. **B-3**: L2 SQLite を `WAL` モード化、`mmap_size` 拡大
4. **B-4**: ADR-015 を再評価 (snapshot 採用、機密性リスクを再交渉)

#### 3.5.5 関連 ID

NFR-P-01 / NFR-P-07 / ADR-015 / FD §8.2 / §11.6.1 / FD-M6

---

### 3.6 スパイク 06: audit_log 非同期キュー + バッチ書込スループット

#### 3.6.0 目的

NFR-O-06 (audit_log 非同期キュー、100ms drain、深さ 1,000) と NFR-S-13 (hash chain) の両立が **100 同時 `/ask`** で成立するかを検証。**hash chain 直列計算の限界** を測定し、`/ask` 応答のテイルレイテンシ影響を確認する。

#### 3.6.1 計測手順

1. ダミー認証で `/ask` エンドポイントのスケルトンを起動、audit_log writer task (asyncio coroutine、100ms drain) を有効化
2. locust で **100 同時 `/ask`** を 1 分間継続 (各リクエストは audit イベントを 1 件以上 enqueue)
3. 計測:
   - `/ask` p50/p95/p99 (writer 影響の有無)
   - キュー深さ ヒストグラム (`audit.queue.depth`)
   - drain 周期 (実測 100ms 周期維持率)
   - hash chain 計算スループット (events/s)
   - writer task の **CPU 占有率**
   - キューあふれ時の **503 fail-closed** 動作

#### 3.6.2 期待結果

- `/ask` p95 < 600 ms (audit 由来の遅延 ≤ 100 ms 内)
- キュー最大深さ < 800 (上限 1,000 の 80%)
- drain 周期 100±20 ms を 95% 以上維持
- hash chain 計算 ≥ 1,000 events/s
- writer task CPU < 30% (single core)
- 故意の負荷増大 (200 同時) で **503 を返す**、API がフリーズしない

#### 3.6.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 全期待値達成、503 fail-closed が想定通り動作 |
| **Conditional Pass** | キュー深さ最大が 800〜950 (上限近接)、Plan B で drain 周期短縮可 |
| **Fail** | キュー深さが 1,000 に張り付く / writer task が停止 / hash chain が破綻 (検証で chain 不整合) |

#### 3.6.4 Plan B

1. **B-1**: drain 周期を 100ms → 50ms に短縮
2. **B-2**: hash chain 計算を **batch sha256** に最適化 (1 イベントごと → N イベントまとめて 1 つの digest)
3. **B-3**: キュー深さ上限を 1,000 → 5,000 に拡大 (メモリ予算と相談)
4. **B-4**: NFR-O-06 を変更し、`/ask` のみ同期書込に戻す (パフォーマンス劣化を受容)

#### 3.6.5 関連 ID

NFR-O-06 / NFR-S-13 / FD §7.2 / FD-M5

---

### 3.7 スパイク 07: Wiki Renderer 全件再生成所要時間

#### 3.7.0 目的

アーキ §13.x の「PoC は全件再生成、機能 1,000 件で 1 分以内」という設計仮定が達成可能かを検証。**原子的 swap (`os.replace`)** の動作 + 配信時の半生成ファイル混入なしを確認。

#### 3.7.1 計測手順

1. ダミー機能データ 1,000 件 (`features` テーブル、平均 10 ファイル / 機能、合計 1 万ファイル) を投入
2. Renderer スケルトンを実装 (Markdown テンプレート + Jinja2)
3. 全件再生成を **5 回連続** 実行、`hyperfine --runs 5 'python -m feature_locator.renderer'` で計測
4. 計測中に並行して `/wiki/<feature_id>.md` を 10 RPS で配信、**半生成ファイル混入が 0 件** であることを確認
5. **TMP ディレクトリ動作**: `wiki/.tmp/<file>.md.<pid>` → `wiki/<file>.md` の atomic rename を確認

#### 3.7.2 期待結果

- 1,000 件再生成 ≤ 60 秒 (mean)
- 並行配信時の half-rendered file 検出 = 0
- 並行配信時の 5xx エラー = 0
- ディスク I/O ピーク < 50 MB/s

#### 3.7.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 1,000 件 ≤ 60 秒、half-rendered = 0 |
| **Conditional Pass** | 60〜90 秒 (±50%)、増分更新導入で改善見込み |
| **Fail** | > 120 秒 / half-rendered ≥ 1 件 / atomic rename が動作しない |

#### 3.7.4 Plan B

1. **B-1**: 並列化 (`ProcessPoolExecutor`)、4 ワーカーで線形比 0.7
2. **B-2**: 増分更新採用 (`features.updated_at` ベース、本番昇格時に予定だった機能を前倒し)
3. **B-3**: Jinja2 → `mako` 等の高速テンプレートエンジンに切替

#### 3.7.5 関連 ID

アーキ §13.x / NFR-O-05

---

### 3.8 スパイク 08: L1 Bitmap 容量実測

#### 3.8.0 目的

アーキ §16 容量試算 (L1 全体上限 1GB、シングル ワーカー前提) が **100 ユーザ × 10 万ファイル × 可視率 50%** で成立するかを **実測** する。Roaring Bitmap の圧縮率はビット分布に強く依存するため、ダミー分布での実測が必須。

#### 3.8.1 計測手順 (v0.2 で計測プロトコル確立、DR1 Critical 4 対応)

**v0.2 計測プロトコル**: psutil RSS の 4KB ページ単位離散誤差と C 拡張 (pyroaring) メモリの捕捉漏れを回避するため、以下の **3 階層計測** を採用:

| 階層 | 計測対象 | 手段 | 信頼性 |
|---|---|---|---|
| L1 (主) | Roaring Bitmap の **論理サイズ** | `BitMap.serialized_size_in_bytes()` (C 側 API) | 高 (Roaring の C 内部) |
| L2 (副) | Python オブジェクトラッパ | `sys.getsizeof(bm)` | 中 (PyObject ヘッダ) |
| L3 (補助) | プロセス全体 RSS | `psutil.Process.memory_info().rss` のデルタ | 低 (OS 4KB ページ離散、他要因混入) |

**判定は L1 (Roaring serialized_size) を主基準**、L3 は参考値として記録する。

1. ダミーデータ `--files 100000 --users 100 --visibility-rate 0.5` 投入
2. 100 SID 分の `RoaringBitmap` を順次構築、**各構築直後** に `serialized_size_in_bytes()` を記録
3. 100 SID 構築完了後、合算サイズと L3 RSS デルタを比較 (差分が C 拡張側オーバヘッド = 圧縮以外のメモリ)
4. **可視率バリエーション**: 10% / 50% / 90% で別計測
5. **ビット分布バリエーション**:
   - 一様ランダム: 5 万 file_id をランダム選択
   - クラスタ化: 連続 file_id 5 万 (Run-length encoding 効果最大)
   - 飛び石: 偶数 file_id のみ (圧縮効率最悪)
6. **追加検証**: `BitMap.run_optimize()` 呼出後のサイズ削減効果を別記録 (本番ではこれを自動適用予定)

#### 3.8.2 期待結果

| 分布 | 1 SID あたり Bitmap | 100 SID 合計 (Bitmap のみ) | プロセス RSS (合計) |
|---|---|---|---|
| クラスタ化 | ≤ 50 KB | ≤ 5 MB | ≤ 200 MB |
| 一様ランダム | ≤ 200 KB | ≤ 20 MB | ≤ 300 MB |
| 飛び石 | ≤ 800 KB | ≤ 80 MB | ≤ 500 MB |

L1 全体上限 1 GB は **最悪ケースでも余裕 (≥ 50%)** が必要。

#### 3.8.3 合否判定基準

| 判定 | 条件 |
|---|---|
| **Pass** | 一様ランダム ≤ 20 MB、飛び石 ≤ 80 MB、RSS ≤ 500 MB |
| **Conditional Pass** | 飛び石が 80〜200 MB (圧縮効率悪化が顕著)、Plan B 検討必要 |
| **Fail** | 飛び石 > 200 MB / RSS > 1 GB / Roaring Bitmap が想定外のメモリ消費 |

#### 3.8.4 Plan B

1. **B-1**: L1 上限を 1 GB → 2 GB に拡大 (16 GB RAM の 12.5% 占有許容)
2. **B-2**: Bitmap を SID 別 → ユーザグループ別に集約、共通可視性 Bitmap 化
3. **B-3**: LRU eviction を SID 単位で導入、アクティブユーザのみ L1 常駐
4. **B-4**: NFR-P-10 ベンチ規模を 100 ユーザ → 50 ユーザに緩和

#### 3.8.5 関連 ID

NFR-P-04 / NFR-P-07 / NFR-P-10 / アーキ §16 容量試算 / ADR-015

---

## 4. 並列実施計画

### 4.1 スパイク間の依存関係

```mermaid
graph LR
    S01[01 NTFS ACL] --> S05[05 L1 cold start]
    S02[02 FTS5+Bitmap] --> S05
    S08[08 L1 Bitmap 容量] --> S05
    S03[03 UNC scan] --> S04[04 ネット断]
    S06[06 audit queue]
    S07[07 Wiki Renderer]
    S01 -.測定基盤共有.-> S08
    S02 -.測定基盤共有.-> S06
```

- **基礎スパイク (前提)**: 01 / 02 / 03 / 08 (それぞれ独立に着手可能)
- **統合スパイク (後段)**: 05 (01 / 02 / 08 の結果が前提) / 04 (03 の結果が前提)
- **完全独立**: 06 / 07

### 4.2 期間目安

| スパイク | 着手週 | 期間 | 担当役割 |
|---|---|---|---|
| 01 NTFS ACL | Week 1 | 2 日 | Windows プラットフォーム担当 |
| 02 FTS5+Bitmap | Week 1 | 3 日 | 検索エンジン担当 |
| 03 UNC scan | Week 1 | 2 日 | ストレージ担当 |
| 08 L1 Bitmap 容量 | Week 1 | 1 日 | 検索エンジン担当 |
| 04 ネット断 | Week 2 (03 完了後) | 2 日 | ストレージ + SRE |
| 05 L1 cold start | Week 2 (01/02/08 完了後) | 2 日 | 検索 + パフォーマンス担当 |
| 06 audit queue | Week 1〜2 並列 | 2 日 | バックエンド担当 |
| 07 Wiki Renderer | Week 1〜2 並列 | 1 日 | フロント担当 |

**総期間目安**: **約 2 週間 (10 営業日)**、3 名で並列。

### 4.3 役割定義

| ロール | 責務 |
|---|---|
| アーキテクト (リード) | スパイク全体の進捗管理、Fail 時の Plan B 採否決定 |
| Windows プラットフォーム担当 | スパイク 01 / 04 |
| 検索エンジン担当 | スパイク 02 / 05 / 08 |
| ストレージ担当 | スパイク 03 / 04 |
| バックエンド担当 | スパイク 06 / 07 |
| 品質保証 | 計測手法レビュー、統計妥当性、結果報告レビュー |

---

## 5. リスクと緩和策

| # | リスク | 影響 | 緩和策 |
|---|---|---|---|
| R-01 | 計測環境 (ハード / OS / Defender) の差異で結果が再現しない | スパイク結果の信頼性低下 | §2.1 を厳密に固定、`meta.json` に Windows build / hotfix 一覧を記録、Defender 除外設定を版管理 |
| R-02 | ダミーデータ語彙分布と本番分布の乖離 | スパイク 02 の p95 が本番で再現しない | NFR-O-05 再校正フェーズへ明示的に送る、本スパイクでは保証範囲外と宣言 |
| R-03 | 計測中の Windows Update 自動再起動 | ベンチ中断・部分データ消失 | Group Policy で Update を計測期間中無効化、再起動時刻を `meta.json` に記録 |
| R-04 | 1Gbps LAN の実効帯域が 800 Mbps 程度 | NFR-P-08 の評価がボーダーで揺らぐ | `iperf3` で事前に実効帯域を計測、結果に併記、Conditional Pass の判定根拠とする |
| R-05 | locust 自体のオーバヘッド | スパイク 05 / 06 で測定値が水増し | locust worker を別マシンで実行、もしくは `asyncio.gather` 直接実装で代替計測も並走 |
| R-06 | 同一マシンでの並列実施でリソース競合 | スパイク 02 と 05 が同時実行で相互干渉 | スケジューラに `--exclusive` 制約を実装、同時実行禁止スパイクペアを §4.1 に明示 |
| R-07 | サーキットブレーカ実装の品質次第で 04 の結果が変動 | 04 が Plan B 連鎖発動 | スパイク 04 着手前に `pybreaker` 等の OSS ライブラリ採否を確定 |
| R-08 | NTFS ACL 評価結果がドメインコントローラの応答性に依存 | スパイク 01 の p99 が著しく劣化 | DC キャッシュ温前と温後で別計測、Local SID は別シナリオで計測 |
| R-09 | Roaring Bitmap のメモリ計測が tracemalloc では Python 側のみ捕捉 | スパイク 08 で実 RSS との乖離 | `psutil.Process.memory_info()` + `tracemalloc` 両方記録、差分が C 拡張側 |
| R-10 | hash chain 計算の決定論性 (FakeClock 未注入時の time-based 値) | スパイク 06 で結果が flaky | NFR-M-12 の `FakeClock` を計測コードに必ず注入、シードも固定 |

---

## 6. 結果報告テンプレート

各スパイクの実施完了時、以下のテンプレートで報告書を `spike_results/<spike_id>/<YYYYMMDD>/REPORT.md` として作成する。

```markdown
# スパイク <ID> 実施報告

| 項目 | 内容 |
|---|---|
| スパイク ID | <01〜08> |
| 実施日 | YYYY-MM-DD |
| 実施者 | <氏名> |
| 環境 | (meta.json サマリ) |
| 結論 | **Pass / Conditional Pass / Fail** |
| 再実施回数 | <0/1/2/...> |
| 前回 verdict ID | <初回は null> |

## 1. 目的 (本計画書 §3.X.0 を要約)

## 2. 実施手順実績
   - 計画通りの箇所
   - 逸脱した箇所 (理由付き)

## 3. 計測結果
### 3.1 主要メトリクス
| メトリクス | 値 | 期待値 | 判定 |
|---|---|---|---|

### 3.2 グラフ
[plot.png 埋込]

### 3.3 統計的妥当性
- サンプル数 N=
- 95% 信頼区間
- 外れ値件数 (Tukey k=3.0)
- warmup 設定

## 4. 判定根拠

## 5. Plan B 適用の要否
- Plan B 候補:
- 適用可能性 (要件変更要否 / アーキ変更要否):

## 6. 再実施履歴 (v0.3 新規・DR2 Minor 9)
| 実施日 | verdict | 変更点 | Plan B ID |
|---|---|---|---|
| YYYY-MM-DD | initial | - | - |

## 7. 次アクション (PoC 実装着手 / 設計再検討 / 要件再交渉)

## 8. 添付
- raw.csv
- summary.json
- verdict.json
- meta.json
- notes.md
```

### 6.1 グラフ生成

`scripts/plot_spike.py` で以下を生成:

- **箱ひげ図**: パラメータ別 (並列度 / 可視率 / 規模) の p50/p95/p99
- **散布図**: 試行 ID × 値 (時系列でドリフトしていないか)
- **CDF**: 全試行の累積分布 (テイル特性確認)

実装は `matplotlib` 直接呼出、または `pandas.DataFrame.boxplot` で簡潔に。

**必須グラフマッピング (v0.3 新規・DR2 Minor 11)**:

| Spike | 箱ひげ図 | 散布図 (時系列) | CDF | 備考 |
|---|---|---|---|---|
| 01 | 必須 (並列度別) | 任意 | 必須 (テイル確認) | |
| 02 | 必須 (可視率×規模 6 セル) | 任意 | 必須 | |
| 03 | 任意 | 必須 (試行ID×時間) | 任意 | 試行数少ない |
| 04 | 任意 | **必須** (10 分時系列) | 任意 | 切断時点の遷移可視化 |
| 05 | 必須 | 必須 (収束過程) | 必須 | |
| 06 | 必須 (depth 分布) | 必須 (時系列キュー深さ) | 任意 | |
| 07 | 任意 | 任意 | 必須 | 5 試行のみ |
| 08 | 必須 (分布種別×SID) | 任意 | 任意 | |

---

## 7. 合格時の次アクション (PoC 実装着手)

**8 項目すべて Pass / Conditional Pass であれば、以下の順で PoC 実装に着手する**:

1. **import-linter 契約** (アーキ §7.2) を `.importlinter` として実装、CI ジョブ化
2. **DDL マイグレーション** (FD §3) を Alembic 初期リビジョン化
3. **Domain 層実装** (Hexagonal 3 ポート: Storage / Search / LLM)
4. **AclProvider 具象** (`NtfsAclProvider`) 実装、スパイク 01 のサンプルコードを基底化
5. **Scanner 実装** (LocalFs / UNC backend)、スパイク 03 のコードを基底化、Read-Only lint (FD §11.7.2) 同時導入
6. **SearchEngine 実装** (`Fts5LexicalEngine`)、スパイク 02 のコードを基底化
7. **L1/L2 ACL キャッシュ実装**、スパイク 05 / 08 の結果を反映 (Semaphore 値 / 上限値)
8. **API レイヤ** (`/search-feature` / `/impact-analysis` / `/ask`)、スパイク 06 の audit writer を組込
9. **Wiki Renderer 実装**、スパイク 07 の atomic swap を基底化

---

## 8. 失敗時のエスカレーション

### 8.1 Fail 1 件発生時のフロー

1. **48 時間以内** にスパイクオーナーが Plan B を提示
2. アーキテクトがレビュー、3 営業日以内に採否決定
3. Plan B が **要件変更を伴う場合**:
   - 要件オーナー (PdM) にエスカレーション
   - `01_requirements.md` の影響 NFR を再評価
   - 監査担当 (NFR-O-02) のレビュー再取得
4. Plan B が **アーキ変更を伴う場合**:
   - アーキテクトが ADR を新規作成、ADR インデックスに追加
   - 関連スパイクの再実施可否を判定 (依存関係 §4.1 に従う)
5. **どの Plan B も成立しない場合**: PoC スコープから当該機能を除外、もしくはプロジェクト Hold

### 8.2 Fail 2 件以上の同時発生

- アーキテクト + PdM + 監査の **緊急レビュー会議** を 1 週間以内に開催
- アーキテクチャ全体の見直し (例: SQLite → PostgreSQL、ローカル → コンテナ等) を選択肢に含める
- 最終判断は PdM の権限、結果は `04_architecture.md` v0.4 として版上げ

### 8.3 要件再交渉プロトコル

| 対象 NFR | 緩和上限の目安 | 監査確認要否 |
|---|---|---|
| NFR-P-01 (温時 600ms / 冷時 2,000ms) | 温時 800ms / 冷時 2,500ms まで許容、それ以上は再交渉 | 不要 (技術判断、ただし AC-07.6 とセット更新が必要) |
| NFR-P-04 (200ms) | 300 ms まで許容 | 不要 |
| NFR-P-08 (15min) | 20min まで許容 | 不要 |
| NFR-S-* (機密性) | **緩和不可** | 必須 (緩和提案自体を要監査確認) |
| NFR-R-* (可用性) | 個別評価 | 必須 |

---

## 付録 A: サンプル Python スクリプト集

すべて Python 3.11+ / `pytest` + `pytest-benchmark` 前提。プレースホルダ実装を含む (PoC 着手後に実装を肉付けする)。

### A.1 共通フィクスチャ `tests/spike/conftest.py`

```python
# tests/spike/conftest.py
import json
import os
import random
import time
from pathlib import Path
import pytest
import numpy as np

@pytest.fixture(scope="session", autouse=True)
def fix_seeds():
    """乱数シード固定 (NFR-M-12 整合)"""
    random.seed(42)
    np.random.seed(42)
    os.environ["PYTHONHASHSEED"] = "0"

@pytest.fixture(scope="session")
def spike_results_dir(tmp_path_factory):
    base = Path(os.environ.get("SPIKE_RESULTS_DIR", "spike_results"))
    base.mkdir(parents=True, exist_ok=True)
    return base

@pytest.fixture
def write_verdict(spike_results_dir):
    """verdict.json を書き出すヘルパ"""
    def _write(spike_id: str, verdict: str, metrics: dict, threshold: dict, rationale: str):
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        out_dir = spike_results_dir / spike_id / timestamp
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "verdict.json").write_text(json.dumps({
            "spike_id": spike_id,
            "verdict": verdict,
            "metrics": metrics,
            "threshold": threshold,
            "rationale": rationale,
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }, indent=2))
    return _write

@pytest.fixture
def dummy_paths_10k(tmp_path):
    """1 万ファイルのダミーパス (実体は touch のみ)"""
    root = tmp_path / "target_root"
    root.mkdir()
    paths = []
    for i in range(10000):
        p = root / f"file_{i:05d}.txt"
        p.write_text(f"dummy {i}")
        paths.append(str(p))
    return paths

@pytest.fixture
def test_sid():
    """テスト SID (AD テスト OU の機械生成アカウント)"""
    # 環境変数から取得、未設定なら skip
    sid = os.environ.get("SPIKE_TEST_SID")
    if not sid:
        pytest.skip("SPIKE_TEST_SID 未設定")
    return sid
```

### A.2 スパイク 01: NTFS ACL スループット

```python
# tests/spike/test_spike_01_ntfs_acl_throughput.py
"""
スパイク 01: NTFS GetEffectiveRightsFromAcl スループット
NFR-P-04 / NFR-P-05 / NFR-P-11
"""
import time
from concurrent.futures import ThreadPoolExecutor
import pytest

# pywin32
try:
    import win32security
    import ntsecuritycon
    PYWIN32_AVAILABLE = True
except ImportError:
    PYWIN32_AVAILABLE = False

pytestmark = pytest.mark.skipif(not PYWIN32_AVAILABLE, reason="pywin32 必須")


def get_effective_rights(path: str, sid_str: str) -> int:
    """NTFS Effective Rights を取得し、READ_DATA フラグの有無を bit で返す"""
    sd = win32security.GetFileSecurity(
        path,
        win32security.DACL_SECURITY_INFORMATION,
    )
    dacl = sd.GetSecurityDescriptorDacl()
    sid = win32security.ConvertStringSidToSid(sid_str)
    # GetEffectiveRightsFromAcl 呼出
    trustee = {
        "TrusteeForm": win32security.TRUSTEE_IS_SID,
        "TrusteeType": win32security.TRUSTEE_IS_USER,
        "Identifier": sid,
    }
    rights = win32security.GetEffectiveRightsFromAcl(dacl, trustee)
    return rights & ntsecuritycon.FILE_GENERIC_READ


@pytest.mark.benchmark(group="spike_01")
@pytest.mark.parametrize("parallelism", [1, 10, 50, 100])
def test_ntfs_acl_throughput(benchmark, parallelism, dummy_paths_10k, test_sid, write_verdict):
    """1 万ファイルに対し並列で Effective Rights 取得"""

    def task():
        with ThreadPoolExecutor(max_workers=parallelism) as ex:
            results = list(ex.map(lambda p: get_effective_rights(p, test_sid), dummy_paths_10k))
        return len(results)

    # warmup 3 回
    for _ in range(3):
        task()

    result = benchmark.pedantic(task, rounds=30, iterations=1, warmup_rounds=0)

    # 期待値マップ
    expected_max = {1: 22.0, 10: 3.0, 50: 1.0, 100: 0.8}[parallelism]
    p95 = benchmark.stats.stats.median  # pytest-benchmark の median (代理 p50)

    verdict = "pass" if p95 <= expected_max else (
        "conditional" if p95 <= expected_max * 1.2 else "fail"
    )

    write_verdict(
        spike_id="01",
        verdict=verdict,
        metrics={"parallelism": parallelism, "elapsed_p50_sec": p95},
        threshold={"target_sec": expected_max, "operator": "<="},
        rationale=f"並列度 {parallelism} で elapsed p50={p95:.2f}s、閾値 {expected_max}s",
    )
    assert verdict != "fail", f"Spike 01 Fail: {p95}s > {expected_max}s"
```

### A.3 スパイク 02: FTS5 + Bitmap pre-filter

```python
# tests/spike/test_spike_02_fts5_bitmap.py
"""
スパイク 02: FTS5 + Bitmap pre-filter の p95
NFR-P-01 / NFR-P-09 / NFR-P-11
"""
import sqlite3
import random
import pytest
from pyroaring import BitMap


@pytest.fixture(scope="module")
def fts5_db(tmp_path_factory):
    """1 万ファイル分の FTS5 index"""
    db_path = tmp_path_factory.mktemp("fts5") / "files.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE VIRTUAL TABLE files USING fts5(file_id, content)")
    conn.executemany(
        "INSERT INTO files (file_id, content) VALUES (?, ?)",
        [(i, f"lorem ipsum 機能 {random.choice(['A', 'B', 'C'])} 文書 {i}") for i in range(10000)],
    )
    conn.commit()
    return conn


@pytest.fixture
def visible_bitmap_factory():
    def _make(visibility_rate: float, total: int = 10000) -> BitMap:
        ids = random.sample(range(total), int(total * visibility_rate))
        return BitMap(ids)
    return _make


@pytest.mark.benchmark(group="spike_02")
@pytest.mark.parametrize("visibility_rate", [0.1, 0.5, 0.9])
def test_fts5_bitmap_p95(benchmark, fts5_db, visible_bitmap_factory, visibility_rate, write_verdict):
    """FTS5 MATCH + Bitmap AND の p95"""
    visible = visible_bitmap_factory(visibility_rate)

    def task():
        cursor = fts5_db.execute("SELECT file_id FROM files WHERE files MATCH '機能 A'")
        hits = BitMap([row[0] for row in cursor])
        return hits & visible

    # warmup
    for _ in range(3):
        task()

    result = benchmark.pedantic(task, rounds=200, iterations=1, warmup_rounds=0)

    # pytest-benchmark の stats から p95 を取得
    p95_sec = sorted(benchmark.stats.stats.data)[int(len(benchmark.stats.stats.data) * 0.95)]
    p95_ms = p95_sec * 1000

    expected_max = {0.1: 120, 0.5: 200, 0.9: 250}[visibility_rate]
    verdict = "pass" if p95_ms <= expected_max else (
        "conditional" if p95_ms <= expected_max * 1.15 else "fail"
    )

    write_verdict(
        spike_id="02",
        verdict=verdict,
        metrics={"visibility_rate": visibility_rate, "p95_ms": p95_ms},
        threshold={"target_ms": expected_max, "operator": "<="},
        rationale=f"可視率 {visibility_rate} で p95={p95_ms:.1f}ms、閾値 {expected_max}ms",
    )
    assert verdict != "fail"
```

### A.4 スパイク 03: UNC SMB スキャン

```python
# tests/spike/test_spike_03_unc_scan.py
"""
スパイク 03: UNC SMB スキャンスループット
NFR-P-08 / NFR-R-09 / ADR-016
"""
import os
import time
from pathlib import Path
import pytest


def list_files_with_metadata(root: str) -> list[dict]:
    """差分検知用 (mtime + size) のメタデータ列挙"""
    results = []
    for entry in os.scandir(root):
        if entry.is_file():
            stat = entry.stat()
            results.append({
                "path": entry.path,
                "mtime": stat.st_mtime,
                "size": stat.st_size,
            })
    return results


@pytest.mark.benchmark(group="spike_03")
@pytest.mark.parametrize("scenario", ["full_initial", "incremental_1000"])
def test_unc_scan_throughput(benchmark, scenario, write_verdict):
    """1 万ファイル / UNC ルートの差分検知"""
    unc_root = os.environ.get("SPIKE_UNC_ROOT")
    if not unc_root:
        pytest.skip("SPIKE_UNC_ROOT 未設定 (例: \\\\fileserver\\share\\spike03)")

    def task():
        if scenario == "full_initial":
            return list_files_with_metadata(unc_root)
        else:
            # 差分シミュレーション (上位 1,000 ファイルのみ mtime チェック)
            files = list_files_with_metadata(unc_root)
            return [f for f in files[:1000] if f["mtime"] > time.time() - 3600]

    result = benchmark.pedantic(task, rounds=3, iterations=1)
    elapsed = benchmark.stats.stats.median

    expected_max = {"full_initial": 720.0, "incremental_1000": 90.0}[scenario]  # 12min / 90sec
    verdict = "pass" if elapsed <= expected_max else (
        "conditional" if elapsed <= expected_max * 1.25 else "fail"
    )

    write_verdict(
        spike_id="03",
        verdict=verdict,
        metrics={"scenario": scenario, "elapsed_sec": elapsed},
        threshold={"target_sec": expected_max, "operator": "<="},
        rationale=f"{scenario}: {elapsed:.1f}s / 閾値 {expected_max}s",
    )
    assert verdict != "fail"
```

### A.5 スパイク 04: ネット断シミュレーション

```python
# tests/spike/test_spike_04_network_partition.py
"""
スパイク 04: ネット断シミュレーション
NFR-R-07 / NFR-R-08

注: clumsy / Windows Firewall を別途操作する手動オペが入る。
このスクリプトは "監視 + 集計" 部分のみを実装する。
"""
import asyncio
import time
import statistics
import pytest
import httpx


async def probe_health(client: httpx.AsyncClient, base_url: str) -> dict:
    r = await client.get(f"{base_url}/health", timeout=5.0)
    return r.json()


async def probe_search(client: httpx.AsyncClient, base_url: str) -> float:
    t0 = time.perf_counter()
    r = await client.get(f"{base_url}/search-feature?query=A%E6%A9%9F%E8%83%BD", timeout=5.0)
    return time.perf_counter() - t0


@pytest.mark.asyncio
async def test_network_partition_recovery(write_verdict):
    """切断 → 監視 10 分間 → 復旧後の遷移を観測"""
    base_url = "http://localhost:8000"
    duration_sec = 600

    health_samples = []
    search_latencies = []

    async with httpx.AsyncClient() as client:
        t_start = time.time()
        while time.time() - t_start < duration_sec:
            try:
                h = await probe_health(client, base_url)
                health_samples.append((time.time() - t_start, h))
                lat = await probe_search(client, base_url)
                search_latencies.append(lat)
            except Exception as e:
                search_latencies.append(float("inf"))
            await asyncio.sleep(1.0)

    # 集計: fs01 の status が "circuit_open" になったタイミング
    circuit_open_at = next(
        (t for t, h in health_samples if h.get("roots", {}).get("fs01", {}).get("status") == "circuit_open"),
        None,
    )

    p95_lat_ms = statistics.quantiles(
        [l for l in search_latencies if l != float("inf")],
        n=20,
    )[18] * 1000

    verdict = "pass" if (
        circuit_open_at is not None
        and circuit_open_at < 30.0
        and p95_lat_ms < 100.0
    ) else "fail"

    write_verdict(
        spike_id="04",
        verdict=verdict,
        metrics={
            "circuit_open_at_sec": circuit_open_at,
            "search_p95_ms": p95_lat_ms,
        },
        threshold={"circuit_open_within_sec": 30.0, "search_p95_ms": 100.0},
        rationale="サーキットブレーカ遷移時刻と継続中の検索 p95",
    )
    assert verdict != "fail"
```

### A.6 スパイク 05: L1 コールドスタート + L2 並列再構築

```python
# tests/spike/test_spike_05_cold_start_thundering_herd.py
"""
スパイク 05: L1 コールドスタート時の L2 並列再構築
NFR-P-01 / ADR-015 / FD §8.2 / §11.6.1 / FD-M6
"""
import asyncio
import statistics
import time
import pytest
import httpx


async def fire_search(client: httpx.AsyncClient, base_url: str, sid: str) -> float:
    t0 = time.perf_counter()
    r = await client.get(
        f"{base_url}/search-feature?query=A%E6%A9%9F%E8%83%BD",
        headers={"X-Test-Sid": sid},
        timeout=10.0,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert r.status_code == 200
    return elapsed_ms


@pytest.mark.asyncio
async def test_cold_start_thundering_herd(write_verdict):
    """100 SID 同時発射、起動直後 (warm 前)"""
    base_url = "http://localhost:8000"
    sids = [f"S-1-5-21-1234567890-1234567890-1234567890-{1000+i}" for i in range(100)]

    # 注: サーバは別プロセスで起動済 + cache 削除済の前提
    async with httpx.AsyncClient() as client:
        latencies = await asyncio.gather(*(fire_search(client, base_url, sid) for sid in sids))

    p95 = statistics.quantiles(latencies, n=20)[18]
    errors = sum(1 for l in latencies if l == float("inf"))

    verdict = "pass" if (p95 <= 2000.0 and errors == 0) else (
        "conditional" if p95 <= 2500.0 and errors / len(sids) < 0.01 else "fail"
    )

    write_verdict(
        spike_id="05",
        verdict=verdict,
        metrics={"p95_ms": p95, "errors": errors, "total": len(sids)},
        threshold={"p95_ms": 2000.0, "operator": "<="},
        rationale=f"100 SID 同時、p95={p95:.1f}ms、エラー {errors}",
    )
    assert verdict != "fail"
```

### A.7 スパイク 06: audit_log キュー

```python
# tests/spike/test_spike_06_audit_queue.py
"""
スパイク 06: audit_log 非同期キュー + バッチ書込
NFR-O-06 / NFR-S-13
"""
import asyncio
import hashlib
import time
import pytest


class FakeClock:
    """NFR-M-12 整合の Clock Port (DR2 Critical 3)"""
    def __init__(self, start: float = 0.0):
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, dt: float):
        self._now += dt


class AuditQueue:
    """簡易プレースホルダ実装 (Clock 注入対応、v0.3)"""
    def __init__(self, clock: FakeClock, max_depth: int = 1000, drain_interval_ms: int = 100):
        self.clock = clock
        self.q: asyncio.Queue = asyncio.Queue(maxsize=max_depth)
        self.drain_interval = drain_interval_ms / 1000
        self.last_hash = b"\x00" * 32
        self.drained = 0
        self.depth_samples: list[int] = []

    async def enqueue(self, event: dict):
        # v0.3: time.time() ではなく Clock Port を使用 (NFR-M-12)
        event["ts"] = self.clock.now()
        try:
            self.q.put_nowait(event)
        except asyncio.QueueFull:
            raise RuntimeError("503 fail-closed")

    async def writer(self):
        while True:
            await asyncio.sleep(self.drain_interval)
            self.depth_samples.append(self.q.qsize())
            batch = []
            while not self.q.empty():
                batch.append(self.q.get_nowait())
            for ev in batch:
                # 決定論的 hash chain: Clock からの ts を含めるが flaky にならない
                self.last_hash = hashlib.sha256(
                    self.last_hash + repr(sorted(ev.items())).encode()
                ).digest()
                self.drained += 1


@pytest.mark.asyncio
async def test_audit_queue_throughput(write_verdict):
    # v0.3: FakeClock 注入 (NFR-M-12 / DR2 Critical 3)
    fake_clock = FakeClock(start=0.0)
    queue = AuditQueue(clock=fake_clock)
    writer_task = asyncio.create_task(queue.writer())

    async def fake_ask():
        # ts はキュー側で fake_clock から付与される
        await queue.enqueue({"action": "ask"})

    # 計測経過時間は perf_counter で OK (純粋なベンチ時間計測)
    t_start = time.perf_counter()
    iteration = 0
    try:
        while time.perf_counter() - t_start < 60:
            await asyncio.gather(*(fake_ask() for _ in range(100)))
            iteration += 1
            fake_clock.advance(1.0)  # 業務ロジック上の時刻を進める
            await asyncio.sleep(1.0)
    finally:
        writer_task.cancel()

    max_depth = max(queue.depth_samples) if queue.depth_samples else 0
    throughput = queue.drained / 60

    verdict = "pass" if (max_depth < 800 and throughput >= 1000) else (
        "conditional" if max_depth < 950 else "fail"
    )

    write_verdict(
        spike_id="06",
        verdict=verdict,
        metrics={"max_queue_depth": max_depth, "throughput_eps": throughput},
        threshold={"max_queue_depth": 800, "throughput_eps": 1000},
        rationale=f"max depth={max_depth}, throughput={throughput:.0f} events/s",
    )
    assert verdict != "fail"
```

### A.8 スパイク 07: Wiki Renderer

```python
# tests/spike/test_spike_07_wiki_renderer.py
"""
スパイク 07: Wiki Renderer 全件再生成所要時間
"""
import os
import time
from pathlib import Path
import pytest
from jinja2 import Template


TEMPLATE = Template("""# {{ feature.name }}
## 概要
{{ feature.description }}
## 関連ファイル
{% for f in feature.files %}- {{ f }}
{% endfor %}""")


def render_feature(feature: dict, wiki_dir: Path):
    """atomic swap で 1 機能を生成"""
    pid = os.getpid()
    tmp = wiki_dir / ".tmp" / f"{feature['id']}.md.{pid}"
    tmp.parent.mkdir(exist_ok=True)
    tmp.write_text(TEMPLATE.render(feature=feature), encoding="utf-8")
    final = wiki_dir / f"{feature['id']}.md"
    os.replace(tmp, final)


@pytest.mark.benchmark(group="spike_07")
def test_wiki_renderer_full_regen(benchmark, tmp_path, write_verdict):
    """1,000 機能を全件再生成"""
    features = [
        {
            "id": f"FT-{i:04d}",
            "name": f"機能 {i}",
            "description": "lorem ipsum " * 50,
            "files": [f"file_{j}.xlsx" for j in range(10)],
        }
        for i in range(1000)
    ]
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir()

    def task():
        for f in features:
            render_feature(f, wiki_dir)

    result = benchmark.pedantic(task, rounds=5, iterations=1)
    elapsed = benchmark.stats.stats.median

    verdict = "pass" if elapsed <= 60.0 else (
        "conditional" if elapsed <= 90.0 else "fail"
    )

    write_verdict(
        spike_id="07",
        verdict=verdict,
        metrics={"elapsed_sec": elapsed},
        threshold={"target_sec": 60.0, "operator": "<="},
        rationale=f"1000 機能再生成 = {elapsed:.1f}s",
    )
    assert verdict != "fail"
```

### A.9 スパイク 08: L1 Bitmap 容量

```python
# tests/spike/test_spike_08_l1_bitmap_capacity.py
"""
スパイク 08: L1 Bitmap 容量実測
NFR-P-04 / NFR-P-07 / NFR-P-10
"""
import random
import sys
import psutil
import pytest
from pyroaring import BitMap


@pytest.mark.parametrize("distribution", ["cluster", "uniform", "sparse"])
def test_bitmap_capacity(distribution, write_verdict):
    """100 SID × 10 万ファイル × 可視率 50% の Bitmap 総容量"""
    total_files = 100_000
    n_visible = 50_000
    n_sids = 100

    process = psutil.Process()
    rss_before = process.memory_info().rss

    bitmaps: list[BitMap] = []
    for _ in range(n_sids):
        if distribution == "cluster":
            start = random.randint(0, total_files - n_visible)
            ids = list(range(start, start + n_visible))
        elif distribution == "uniform":
            ids = random.sample(range(total_files), n_visible)
        else:  # sparse
            ids = list(range(0, total_files, 2))[:n_visible]
        bitmaps.append(BitMap(ids))

    rss_after = process.memory_info().rss
    total_bitmap_bytes = sum(b.serialized_size_in_bytes() for b in bitmaps)
    per_sid_avg_kb = total_bitmap_bytes / n_sids / 1024
    rss_delta_mb = (rss_after - rss_before) / 1024 / 1024

    expected_per_sid_kb = {"cluster": 50, "uniform": 200, "sparse": 800}[distribution]
    expected_rss_mb = {"cluster": 200, "uniform": 300, "sparse": 500}[distribution]

    verdict = "pass" if (
        per_sid_avg_kb <= expected_per_sid_kb and rss_delta_mb <= expected_rss_mb
    ) else (
        "conditional" if per_sid_avg_kb <= expected_per_sid_kb * 2 else "fail"
    )

    write_verdict(
        spike_id="08",
        verdict=verdict,
        metrics={
            "distribution": distribution,
            "per_sid_avg_kb": per_sid_avg_kb,
            "rss_delta_mb": rss_delta_mb,
        },
        threshold={
            "per_sid_kb": expected_per_sid_kb,
            "rss_mb": expected_rss_mb,
        },
        rationale=f"{distribution}: {per_sid_avg_kb:.1f} KB/SID, RSS +{rss_delta_mb:.0f} MB",
    )
    assert verdict != "fail"
```

### A.10 共通レポートツール

```python
# scripts/aggregate_spike_results.py
"""
全スパイクの verdict.json を集計し、サマリ MD を生成
"""
import json
from pathlib import Path

def main():
    results_dir = Path("spike_results")
    summary = []
    for spike_dir in sorted(results_dir.iterdir()):
        if not spike_dir.is_dir():
            continue
        latest = sorted(spike_dir.iterdir())[-1]
        verdict_file = latest / "verdict.json"
        if verdict_file.exists():
            v = json.loads(verdict_file.read_text())
            summary.append(v)

    overall = "PASS" if all(s["verdict"] != "fail" for s in summary) else "FAIL"
    print(f"# Spike Summary\n\nOverall: **{overall}**\n")
    print("| Spike | Verdict | Rationale |")
    print("|---|---|---|")
    for s in summary:
        print(f"| {s['spike_id']} | {s['verdict']} | {s['rationale']} |")

if __name__ == "__main__":
    main()
```

---

## 付録 B: pytest-benchmark / pytest-asyncio 等の設定例

### B.1 `pyproject.toml` 追記

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
markers = [
    "spike: PoC スパイク (実装着手前ベンチ)",
    "benchmark: pytest-benchmark 計測",
]
addopts = [
    "--strict-markers",
    "--benchmark-disable-gc",
    "--benchmark-warmup=on",
    "--benchmark-warmup-iterations=3",
    "--benchmark-min-rounds=30",
    "--benchmark-columns=min,max,mean,stddev,median,iqr,outliers,rounds",
    "--benchmark-storage=file://spike_results/_pytest_benchmark",
]

[tool.pytest-benchmark]
sort = "mean"
group_by = "group"
```

### B.2 依存パッケージ (uv `pyproject.toml`)

```toml
[project.optional-dependencies]
spike = [
    "pytest==8.*",
    "pytest-benchmark==4.*",
    "pytest-asyncio==0.23.*",
    "pyroaring==1.*",
    "httpx==0.27.*",
    "locust==2.*",
    "pywin32==306; sys_platform == 'win32'",
    "psutil==5.*",
    "numpy==1.26.*",
    "scipy==1.12.*",
    "matplotlib==3.8.*",
    "pandas==2.2.*",
    "pysqlite3-binary==0.5.*",  # FTS5 オプション付ビルド
]
```

### B.3 CI 統合 (GitHub Actions / self-hosted Windows runner)

**所要時間見積 (v0.3 で算出・DR2 Critical 2)**:

| Spike | N | 1 試行所要 | warmup | 計測時間 | 備考 |
|---|---|---|---|---|---|
| 01 | 90 × 4 並列度 = 360 | 1〜22 秒 | 12 試行 | **~ 45 分** | 並列度別の最大値合算 |
| 02 | 200 × 6 マトリクス = 1200 | 50〜500 ms | 18 試行 | **~ 15 分** | warm 計測 |
| 03 | 3 × 2 シナリオ = 6 | 90 秒〜12 分 | 0 (環境準備時間) | **~ 40 分** | UNC 実機 |
| 04 | 1 ラウンド × 10 分継続 | - | - | **~ 15 分** | 切断 + 復旧含む |
| 05 | 200 SID 同時 × 30 秒 × 3 ラウンド | - | - | **~ 5 分** | warmup 含む |
| 06 | 1 ラウンド × 1 分継続 × 3 | - | - | **~ 5 分** | |
| 07 | 5 試行 | 60 秒 | 1 | **~ 8 分** | |
| 08 | 90 × 3 分布 = 270 | < 1 秒 | 3 | **~ 5 分** | |
| **合計 (シリアル)** | | | | **~ 140 分** | timeout 240 分の 60% 利用 |

**runner 運用設計 (DR2 Critical 2 補足)**:

- **self-hosted runner**: AD 参加済み Windows Server 2022 を 1 台専用、`svc_featlocator` で常駐
- **labels**: `[self-hosted, Windows, Server2022, spike-runner]`
- **concurrency**: `concurrency.group: spike-runner` でシリアル化 (§2.4 #9 整合)
- **失敗時の自動再実行**: なし (flaky 起因の偽陽性回避)
- **コスト**: マシン保守 + AD アカウント維持、共有ストレージ不要

```yaml
# .github/workflows/spike.yml
name: PoC Spike Benchmarks

concurrency:
  group: spike-runner
  cancel-in-progress: false

on:
  workflow_dispatch:
    inputs:
      spike_id:
        description: '実行スパイク (01-08, all)'
        required: true
        default: 'all'

jobs:
  spike:
    runs-on: [self-hosted, Windows, Server2022, spike-runner]
    timeout-minutes: 240
    steps:
      - uses: actions/checkout@v4
      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11.9'
      - name: Install uv
        run: pip install uv
      - name: Install deps
        run: uv sync --extra spike
      - name: Run spike
        env:
          SPIKE_TEST_SID: ${{ secrets.SPIKE_TEST_SID }}
          SPIKE_UNC_ROOT: ${{ secrets.SPIKE_UNC_ROOT }}
        run: |
          if ("${{ inputs.spike_id }}" -eq "all") {
            uv run pytest tests/spike/ -m spike --benchmark-json=spike_results/all.json
          } else {
            uv run pytest "tests/spike/test_spike_${{ inputs.spike_id }}*" --benchmark-json="spike_results/${{ inputs.spike_id }}.json"
          }
      - name: Aggregate
        run: uv run python scripts/aggregate_spike_results.py > spike_results/SUMMARY.md
      - name: Upload artifacts
        uses: actions/upload-artifact@v4
        with:
          name: spike-results-${{ github.run_id }}
          path: spike_results/
```

### B.4 ローカル実行コマンド (PowerShell)

```powershell
# 全スパイク実行
uv run pytest tests/spike/ -m spike --benchmark-only

# 個別スパイク
uv run pytest tests/spike/test_spike_01_ntfs_acl_throughput.py -v --benchmark-only

# 集計
uv run python scripts/aggregate_spike_results.py | Out-File spike_results/SUMMARY.md
```

---

## 終わりに

本計画書は PoC 実装着手前の **設計仮定検証** の計画書である。**8 項目すべての Pass / Conditional Pass 達成** をもって PoC 実装着手の条件とする。実施結果は `spike_results/` に永続化し、後の本番昇格フェーズ (NFR-O-05) でも参照する。

— Feature Locator Architecture Team
