# T21 DR Round 1

- **対象タスク**: T21 NFR-O-05 再校正 / 本番昇格判定
- **DR 担当**: Round 1
- **DR 日付**: 2026-05-15

---

## サマリ

| 重要度 | 件数 |
|--------|------|
| Critical | 5 |
| Major | 6 |
| Minor | 4 |

**T21 評点: 44 / 100**

---
## Critical 指摘

### C-1: calibrate_quality.py が独自ランカーを使い本番 SearchService を呼ばない (自己参照リーク)

- **対象**: scripts/calibrate_quality.py:183-203, 305-317, 332-337, 356-440
- **問題**:
  calibrate() は rank_candidates() という独自スコアリング関数で評価し、本番の SearchService.search を一切呼ばない。candidate pool は gold-set の expected_features を全件含む集合 (_build_candidate_pool) から構築され、さらに _build_alias_index が gold-set の query 自体を alias として自動登録するため、全クエリがスコア 1.0 で top-1 に入ることが構造的に保証されている。

  calibrate_quality.py:307-310 の _build_candidate_pool は pool.update(q.expected_features) で正解全件をプールに追加し、calibrate_quality.py:335 の _build_alias_index は out[_normalize(q.query)] = canonical で query 自体を alias 登録する。

- **影響**: nDCG/F1/alias_recall/mAP が全て 1.0000 になることはこの構造的欠陥から自明。本番 SearchService の検索品質を測定しておらず、NFR-O-05 本番昇格判定としての証拠価値がゼロ。全指標値が無効。

- **推奨修正**: calibrate() を実 DB に対して SearchService.search(query) を呼び出す実装に変更する。候補プールを外部注入せず、検索エンジンの出力結果のみを評価対象にする。_build_alias_index から q.query の自動登録を削除する。

---
### C-2: NFR-P-01 が SQLite in-process ローカル SSD 計測であり本番環境 (FTS5 + ACL JOIN + UNC I/O) を全く含まない

- **対象**: tests/benchmark/test_search_latency.py:56-91, doc/output/36_nfr_calibration_report.md:61-72
- **問題**:
  search_service_from_db_path(benchmark_corpus.db_path) の db_path は pytest tmp_path (ローカル SSD 一時ファイル)。本番は社内 UNC パス上 SQLite + FTS5 fragment 抽出 + ACL JOIN を伴う。クエリも 12 種のアルファベット prefix のみで自然言語クエリと乖離している。レポート 3.1 が「heavy でも 1 桁 ms 圏内との見込み」と書くが根拠のない外挿。

- **影響**: 「130 倍マージン」の主張は計測条件の非現実性を隠蔽する。T20 監査の主条件 (実機ロード再計測) が未達成の可能性が高い。

- **推奨修正**: (1) FTS5 (raw_fts) 有効 DB で計測する。(2) 50k ファイル規模で外挿係数を実測する。(3) レポートに CPU/RAM/ストレージ種別を明記する。

---

### C-3: NFR-P-04 の 100% 命中率は L1 容量内の固定 SID セット反復であり本番の SID 多様性を計測していない

- **対象**: tests/benchmark/test_acl_cache_hit_rate.py:41-105
- **問題**:
  medium プロファイルで 50 SID を warmup 後、同じ 50 SID を 1000 回ループ。L1_MAX_SIDS >= 50 なので全 SID がキャッシュに残り hit=100% は自明。さらに overall_rate = l1_rate と直接代入しており L2/L3 miss を計上しない式になっている。test_acl_cache_hit_rate.py:75-76 で l1_rate = _calc_rate(l1_hit, l1_miss)、overall_rate = l1_rate とあり L2/L3 miss を無視している。

- **影響**: 本番 1,000 同時 SID で LRU eviction が発生するシナリオが未検証。実命中率の下限が不明のまま本番昇格。

- **推奨修正**: user_count > L1_MAX_SIDS プロファイルで計測し eviction 時 hit rate を実測する。overall_rate 算式に L2 hit / L3 pull カウントを組み込む。

---
### C-4: audit throughput が fsync/synchronous PRAGMA 設定を未確認で本番 UNC 環境での性能保証なし

- **対象**: tests/benchmark/test_audit_throughput.py:48-101, doc/output/36_nfr_calibration_report.md:109-119
- **問題**:
  3192 events/sec は Windows 11 ローカル NVMe SSD での値。テスト内で PRAGMA synchronous および PRAGMA journal_mode の確認・ログ出力がない。本番 UNC パス上 SQLite では I/O レイテンシが 10〜100 倍になる可能性があり、synchronous=FULL 設定なら更に低下する。

- **影響**: 「30 倍マージン」主張が本番環境で崩壊する可能性。NFR-O-06 (> 100 events/sec) の判定根拠が不十分。

- **推奨修正**: テスト冒頭で PRAGMA synchronous と PRAGMA journal_mode を SELECT してログ出力する。レポートに計測環境のストレージ種別と PRAGMA 設定を明記する。

---

### C-5: gold-set 20 件での統計的信頼区間の不記載、および YAML 閾値と実装定数の不整合

- **対象**: scripts/calibrate_quality.py:52-55, tests/fixtures/classifier_goldset.yaml:171-176
- **問題**:
  rankable カテゴリで nDCG 集計に入るのは最大 15 件。15 サンプルでの 95% CI は ±13% 程度と広く、0.85 閾値の合否判定に統計的根拠がない。さらに gold-set YAML の acceptance_criteria.ndcg_at_20: 0.75 とスクリプトの NFR_O_05_NDCG_AT_20 = 0.85 が不整合であり、どちらが本番昇格基準か不明確。

- **影響**: C-1 の欠陥が修正されても 15 件 gold-set では有意な判定不可。閾値の不整合により CI パイプラインの合否基準が不定。

- **推奨修正**: (1) gold-set を 50 件に拡充する (本番昇格前)。(2) Bootstrap CI を JSON 出力に追加する。(3) YAML acceptance_criteria を single source of truth とし、スクリプトが YAML から閾値を読み込む。

---
## Major 指摘

### M-1: alias_recall_for_query が expected_alias_hits を計算に使わず expected_features との一致のみで判定

- **対象**: scripts/calibrate_quality.py:265-297
- **問題**: 関数の目的は「alias 入力から canonical 解決率」だが expected_alias_hits はログ用変数のみに使われ計算には不参加。計算は expected_features と observed の積集合のみ。alias 展開機能 (FR-09) の品質を指標が反映していない。
- **推奨修正**: expected_alias_hits 各入力で検索し canonical に解決できるかを個別評価、alias_hits / len(expected_alias_hits) で recall 算出する。

---

### M-2: _bulk_insert_mentions がネスト SELECT で N+1 クエリを発生させている

- **対象**: tests/benchmark/helpers.py:215-245
- **問題**: feature x 5 ファイルの INSERT ごとに SELECT folder_path FROM folders WHERE folder_id = (SELECT folder_id FROM files WHERE file_id = :fid_f) を実行。heavy プロファイル (1k feature x 5 = 5k INSERT) で 5k 回のネスト SELECT が発生する。corpus 構築時間増大により計測値への startup 汚染リスクがある。
- **推奨修正**: file_id から folder_path への map を事前構築してループ外に出す、または一括 INSERT/SELECT に書き直す。

---

### M-3: calibrate-quality CLI が importlib で scripts/ を直接ロードしパス解決が脆弱

- **対象**: src/feature_locator/cli.py:576-595
- **問題**: Path(__file__).resolve().parents[2] / scripts / calibrate_quality.py はディレクトリ階層に依存したハードコード。spec.loader.exec_module(mod) はモジュール再実行で sys.modules に副作用が残る。
- **推奨修正**: calibrate_quality を feature_locator.calibration パッケージに移動し通常 import で呼ぶ。

---

### M-4: test_acl_cache_l1_cold_start の size() == len(sids) assert が L1 容量超過時に偽陰性

- **対象**: tests/benchmark/test_acl_cache_hit_rate.py:145
- **問題**: L1_MAX_SIDS < len(sids) のプロファイルで eviction が起きると size() < len(sids) となりテストが容量超過を見逃す可能性がある (heavy: 100 SID で L1_MAX_SIDS=100 丁度なら際どい)。
- **推奨修正**: assert services.l1.size() <= len(sids) に緩和しつつ eviction シナリオを別テストで明示検証する。

---

### M-5: benchmark_results/ の相対パス書き出しが CWD 依存で CI 散逸リスク

- **対象**: tests/benchmark/helpers.py:410-414
- **問題**: Path(os.environ.get(FL_BENCHMARK_DIR, benchmark_results)) の相対パスは pytest 実行時の CWD に依存。CI 設定次第で予期しない場所に出力される。
- **推奨修正**: デフォルトを pyproject.toml 基点もしくは conftest.project_root / benchmark_results に固定する。

---

### M-6: heavy を「本番昇格判定用」と定義しながら全計測が medium で行われており記述と実態が矛盾

- **対象**: doc/output/36_nfr_calibration_report.md:50-57, tests/benchmark/__init__.py:14
- **問題**: レポート 2.2 テーブルで heavy を「本番昇格判定」と定義しているが 3 の実測値はすべて medium。本番昇格判定が実質 5k file 計測のみに基づいており heavy (10k file) すら未計測。
- **推奨修正**: レポート 8 を「heavy 未実施のため条件付き OK」と修正するか、heavy を実施してから判定する。

---
## Minor 指摘

### N-1: helpers.py 462 行に fixture 生成 / 統計 / I/O が同居 (SRP 違反)

- **対象**: tests/benchmark/helpers.py
- **問題**: build_corpus (DB 操作) / percentile・measure_latencies (統計) / write_metrics (I/O) が 1 ファイルに混在。python.md の SRP・ファイル行数ルールに抵触。
- **推奨修正**: benchmark_corpus.py / benchmark_stats.py / benchmark_io.py に分割する。

---

### N-2: calibrate_quality.py のサマリ出力に print() を使用 (logging.md 違反)

- **対象**: scripts/calibrate_quality.py:506-520
- **問題**: print() が使われておりグローバルルール (logging.md / python.md) で禁止されている。CI ログ収集時に構造化できない。
- **推奨修正**: logger.info(quality_calibration_result, extra={...}) に変換する。

---

### N-3: gold-set YAML の acceptance_criteria と calibrate_quality.py 定数が不整合

- **対象**: tests/fixtures/classifier_goldset.yaml:171, scripts/calibrate_quality.py:52
- **問題**: YAML に ndcg_at_20: 0.75、スクリプトに NFR_O_05_NDCG_AT_20 = 0.85 があり不整合。閾値を YAML から読み込む設計に変更し single source of truth を確立する。

---

### N-4: test_audit_throughput.py が apply_migrations を独自定義し helpers.apply_migrations と重複 (DRY 違反)

- **対象**: tests/benchmark/test_audit_throughput.py:38-47
- **問題**: _apply_audit_migrations が helpers.apply_migrations と実質同一の関数を再定義している。
- **推奨修正**: from tests.benchmark.helpers import apply_migrations を使用し重複を削除する。

---
## 評点算出根拠

| カテゴリ | 配点 | 減点 | 主な理由 |
|----------|------|------|----------|
| ベンチマーク計測信頼性 | 30 | -22 | C-1 校正器自己参照 / C-2 計測環境非現実 / C-3 ACL hit 設計欠陥 / C-4 fsync 未確認 |
| プロファイル現実性 | 20 | -12 | M-6 heavy 未実施で本番判定 / C-2 UNC I/O 不在 |
| 品質指標計算の正当性 | 25 | -18 | C-1 全指標無効 / C-5 CI 不在・閾値不整合 / M-1 alias_recall 乖離 |
| 実装品質 | 15 | -4 | N-1 SRP 違反 / M-3 importlib 脆弱 / N-4 DRY 違反 |
| レポート品質 | 10 | 0 | 構成は整備済 (数値根拠は別 Critical で減点済) |

**合計: 100 - 22 - 12 - 18 - 4 = 44点**

---

## Round 2 修正優先度

| 優先度 | 修正内容 | 対応指摘 |
|--------|----------|----------|
| P1 | calibrate_quality.py を本番 SearchService 経由に切り替え | C-1 |
| P1 | 計測環境 (ストレージ / FTS5 / PRAGMA) をレポートに明記 | C-2 / C-4 |
| P1 | heavy 未実施をレポートに明記するか heavy を実施 | M-6 |
| P2 | alias_recall_for_query を expected_alias_hits ベースに再実装 | M-1 |
| P2 | overall_rate を L2/L3 カウント込みに修正 | C-3 |
| P3 | gold-set 閾値を YAML から読み込む / gold-set 50 件拡充 | C-5 / N-3 |
| P3 | helpers.py 分割 / DRY 解消 / print() から logger へ | N-1 / N-4 / N-2 |
