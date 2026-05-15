# T21 DR Round 2

- **対象タスク**: T21 NFR-O-05 再校正 / 本番昇格判定
- **DR 担当**: Round 2 (3 ラウンド中 2 番目)
- **前提**: Round 1 修正完了 (613 passed、自己採点 88 / 100)
- **DR 日付**: 2026-05-15

---

## サマリ

| 重要度 | 件数 |
|--------|------|
| Critical | 6 |
| Major | 8 |
| Minor | 4 |

**T21 評点: 88 → 62 / 100**

Round 1 修正は C-1 根本欠陥 (自己参照リーク) の撲滅と SRP 分割を達成したが、
本 Round 2 DR では Round 1 修正が新たに持ち込んだ問題、および Round 1 で「引き継ぎ」
扱いとした項目を精査した結果、本番昇格判定の有効性を脅かす Critical が複数発見された。

---

## Critical 指摘

### C-1: calibrate_quality.py の import 依存が tests/ を実行時に参照しており本番経路に汚染

**対象**: `scripts/calibrate_quality.py:347`

```python
from tests.benchmark.metrics import bootstrap_ci
```

`_attach_bootstrap_ci` 関数内で `tests.benchmark.metrics` を本番スクリプトが直接 import
している。本番 DB に対して `calibrate-quality` コマンドを実行した場合、
`tests/` ディレクトリが sys.path 上に無ければ `ModuleNotFoundError` が発生し、
calibration が **サイレントに dry-run にフォールバックする経路が存在しない**ため
`exit(2)` になる。また、`tests/` が混在したビルド成果物が本番環境に展開されると
テストコードが本番プロセスに取り込まれる依存関係反転が生じる。

`bootstrap_ci` は `feature_locator` パッケージ内に移動するか、
`scripts/` ローカルに実装を複製する必要がある。

**影響**: 本番環境では CLI `calibrate-quality` が動作しない可能性が高い。
Round 1 で修正を主張した C-5 (Bootstrap CI 追加) の実装が不完全な状態。

**推奨修正**: `bootstrap_ci` を `src/feature_locator/calibration/stats.py` に移動し、
`tests/benchmark/metrics.py` は同モジュールを import するよう逆転させる。

---

### C-2: Bootstrap CI の independence assumption 違反 — replace=True 再標本化は小サンプルで過小 CI を生成

**対象**: `tests/benchmark/metrics.py:138-140`

```python
for _ in range(n_resamples):
    resample = [values[rng.randrange(n)] for _ in range(n)]
    means.append(sum(resample) / n)
```

gold-set 20 件 (rankable = 最大 15 件) に対して同一 query を `replace=True` で 1000 回
再標本化しているが、これは **Bootstrap の independence assumption が元データの
i.i.d. を前提としている** という理論的要件を満たさない問題ではなく、より重大な問題として
**n=15 の場合 bootstrap 分布は真の標本分布の近似精度が極めて低い** という事実がある。
具体的には n < 30 の非正規分布データでは Bootstrap の漸近正規性 (CLT) が成立せず、
95% CI の幅が実際の不確かさを**過小評価**する方向にバイアスがかかる。

さらに `E-1` 観点として、同一 query セットから replace=True で再標本化すると
**同一 query が複数回選ばれた際の依存性** (queries は独立ではなく gold-set 設計上
カテゴリバランスを意図的に取っている) が CI を歪める。

**影響**: `report.ci` に格納される 95% CI が統計的に過小評価された幅を示す可能性があり、
本番昇格判定の「信頼区間付き合否」が無効な根拠に基づいている。

**推奨修正**:
1. `small_sample=True` (n < 30) の場合は CI の幅ではなく
   `"ci_unreliable": true` フラグを出力し、判定不能と明示する (E-3 整合)。
2. n < 10 では Bootstrap 自体をスキップし警告のみを出力する。
3. 長期的には gold-set 50 件への拡充後に再評価する。

---

### C-3: eviction テスト (L1_TEST_SID_COUNT=200) で eviction の数値的観測が保証されていない

**対象**: `tests/benchmark/test_acl_cache_hit_rate.py:324`

```python
assert l1_miss > 0, "L1 eviction did not occur; test setup degraded"
```

Round 1 修正報告では「L1 容量超過 200 SID で eviction 発生時の実 hit rate を測る」と
主張しているが、実際の assertion は `l1_miss > 0` という**最低限の存在チェックのみ**。
以下の問題がある。

1. **eviction の観測証明が欠如**: `l1_miss > 0` は L1 cold-start miss でも成立する。
   LRU eviction が実際に発生した証明は `services.l1.eviction_count > 0` (または相当)
   の assertion が必要だが、そのようなカウンタ参照が存在しない。
2. **overall_rate >= 0.5 の下限は NFR-P-04 (> 95%) と無関係**: レポートは
   「eviction シナリオは lower bound 計測」と定義し直しているが、
   `36_nfr_calibration_report.md` §3.2 の NFR-P-04 実測値テーブルには
   この eviction シナリオの結果が反映されていない。テーブルは依然として
   「定常 100%」しか示しておらず、**eviction 時の実命中率が本番判定材料として
   未記録** である。
3. **Zipf 風分布のパラメータが根拠なし**: `_rng.random() < 0.95` (hot 95%) は
   実際のアクセスパターンの計測に基づかない任意設定。

**推奨修正**:
- `eviction_count` カウンタをアサートする。
- `36_nfr_calibration_report.md` §3.2 に eviction シナリオの overall_rate を
  明示的に追記する。

---

### C-4: 1000 SID シナリオで overall_rate が NFR-P-04 (95%) 未達なのに本番昇格判定が「条件付き OK」のまま

**対象**: `tests/benchmark/test_acl_cache_hit_rate.py:403-407`、
`doc/output/36_nfr_calibration_report.md:§8`

`test_acl_cache_hit_rate_1000_sids` は `overall_rate >= 0.5` を下限として保証するのみ。
Round 1 修正報告の自注釈 (39_t21_round1_fixes.md §6) に
「C-3 eviction で L1+L2 overall が **約 87%** なので NFR-P-04 未達」と明記されている。

しかし `36_nfr_calibration_report.md` §8「本番昇格判定」は
「全 NFR 指標が目標値を上回り」と記載しており、1000 SID シナリオでの **NFR-P-04 未達**
が **本番昇格文章に反映されていない**。

これは NFR-P-04 の「本番 1000 SID 相当の条件では未達」という事実を
本番昇格判定者に正確に伝えない虚偽報告のリスクを持つ。

**推奨修正**:
- `36_nfr_calibration_report.md` §1 サマリテーブルに
  NFR-P-04 の 1000 SID シナリオ結果行を追加し、「NG (約 87%、条件: 1000 SID)」と
  明記する。
- §8 の「全 NFR 達成」記述を「NFR-P-04 は medium 50 SID では OK、1000 SID では未達」
  に修正する。

---

### C-5: conftest の benchmark_corpus が session スコープで gold-set alias を feature_aliases に seed 投入しているが本番 corpus との分離が不完全

**対象**: `tests/benchmark/conftest.py:60-82`、`tests/benchmark/fixtures.py:196-242`

`benchmark_corpus` fixture は `scope="session"` で `feature_aliases` に
`goldset_seed` として alias を投入している。この alias は
`source="goldset_seed"` 列で識別可能だが、以下の問題がある。

1. **corpus は tmp_path 上だが同一プロセス内で session 共有**: 同一テストセッションで
   `calibrate_quality.py` のユニットテスト (`tests/unit/calibration/`) が走ると、
   `test_calibrate_with_perfect_search_does_not_exceed_one` の `_perfect_search` は
   gold-set の `expected_features` を直接返すため、**gold-set の正解が search callable に
   ハードコード**される形になっている。これは C-1 (Round 1) が修正した自己参照リークと
   原理的に同じ構造 (正解が評価器に漏れる) が unit テストに温存されていることを示す。

2. **alias seed の corpus 分離確認がなし**: `test_acl_cache_hit_rate_eviction` と
   `test_acl_cache_hit_rate_1000_sids` は `tmp_path_factory.mktemp` で別 DB を作るが、
   `build_corpus` に `alias_map=None` を渡すため gold-set alias が入らない。
   その結果 `alias_recall_for_query` が本番と同じ alias テーブルを見ない。
   alias_recall の計測が benchmark_corpus にのみ依存しており、
   eviction シナリオでは alias_recall が計測不能になっている。

**推奨修正**:
- `test_calibrate_with_perfect_search_does_not_exceed_one` の
  `_perfect_search` を「完璧なランカーの代理」として定義するのではなく、
  gold-set 非依存のランダム正解返却 (スコア上限確認目的に限定) に書き換える。
- alias_recall のベンチは benchmark_corpus 専用で行われることをコメントで明示する。

---

### C-6: 計算定義の不明示 — F1 が macro/micro/sample のどれかが一切ドキュメント化されていない

**対象**: `scripts/calibrate_quality.py:215-226`、`doc/output/36_nfr_calibration_report.md:§3.3`

`precision_recall_f1` 関数は per-query F1 を計算し、`calibrate()` が
`f1_list` を単純平均している。これは **macro-F1 (query 単位平均)** に相当するが、
以下のドキュメント欠陥がある。

1. `CalibrationReport.f1` の docstring / JSON スキーマコメントに macro/micro の定義がない。
2. `36_nfr_calibration_report.md` §3.3 の「F1 (macro)」表記は存在するが、
   per-query の F1 計算式 (`hit / max(1, len(top))` で precision、
   `hit / len(relevant)` で recall) が binary relevance @k であることが本文に未記載。
3. `mAP` は AP の単純平均 (macro mAP) だが、AP 自体の分母が `len(relevant)` である
   ため、relevant が 1 件しかない query (直接検索 10 件) では **AP = P@rank(first_hit)**
   となりランキング深さの影響を受けない。これは「mean AP」の意味合いが
   「複数正解をどれだけ早く拾えるか」ではなく「トップ1ヒット率」に近くなることを意味する。

**推奨修正**:
- `calibrate_quality.py` の docstring に「F1: per-query binary F1 @20 の macro 平均、
  mAP: per-query AP (binary relevance) の macro 平均」と明示する。
- `CalibrationReport` の JSON スキーマ (`calibration_v1.json`) に metric_definition
  フィールドを追加する。

---

## Major 指摘

### M-1: Bootstrap CI の幅チェックが実装されていない — E-3 観点 (CI 幅 >= 0.2 で「判定不能」) が未対応

**対象**: `scripts/calibrate_quality.py:447-454`

`_attach_bootstrap_ci` は CI を計算して付与するが、
**CI 幅 (upper - lower) が閾値 (例: 0.2) を超えた場合に `pass_overall=False` または
`warnings` に追記する処理が存在しない**。

gold-set 15 件の nDCG で CI 幅が 0.3 以上になるケースは統計的に頻出するが、
現実装では `pass_overall` の判定が点推定値のみで行われるため、
CI が示す不確実性が本番昇格判定に組み込まれていない。

**推奨修正**: `_attach_bootstrap_ci` 内で `upper - lower > 0.2` の場合に
`"wide_ci"` 警告を `CalibrationReport.warnings` に追記し、
CI 幅過大の場合は `pass_overall` を強制 `False` にする (または `indeterminate` フラグを追加)。

---

### M-2: 性能計測における cold/hot キャッシュの分離がない

**対象**: `tests/benchmark/test_search_latency.py:80-120`

`test_search_latency_p95` はウォームアップなしで `profile.request_count` 回ループする。
最初の数件は SQLite の OS page cache が cold な状態、後半はホットキャッシュになる。
両者が混在した p95 が「本番 cold-start 時の応答時間」なのか「定常時の応答時間」なのか
が区別できない。

NFR-P-01 の 600ms 制約が cold-start を含む応答保証なのか定常保証なのかが
`01_requirements.md` で未定義のまま、現計測は混在値を報告している。

**推奨修正**:
- warmup フェーズ (`WARMUP_ROUNDS` 件を捨て計測) と
  計測フェーズを明示的に分離する。
- レポートに `warm_p95_ms` / `cold_first_ms` を別フィールドで記録する。

---

### M-3: 計測値の再現性 (CV) が検証されていない — 同一環境 2 回実行での分散が未評価

**対象**: `tests/benchmark/test_search_latency.py`、全 benchmark テスト

Round 1 修正報告で掲げた「B-1 再現性」観点は全面的に未対応。
light プロファイル 100 リクエストでは GC pause / Windows Defender scan /
OS scheduler jitter が p99 に混入し得る。
現在 `write_metrics` は 1 回の計測結果のみを JSON に書き出すが、
coefficient of variation (CV = stddev / mean) を計算・記録する仕組みがない。

`CV > 0.3` (業界標準の「不安定な計測」の目安) の場合に警告を出す実装が不在。

**推奨修正**:
- `LatencyStats` に `stddev_ms` / `cv` フィールドを追加する。
- `WARMUP_ROUNDS` に続いて `REPEAT_RUNS=3` で複数回計測し、run 間の CV を記録する。

---

### M-4: `36_nfr_calibration_report.md` の §3.3 NFR-O-05 実測値が依然として 1.0000 を示しており Round 1 修正後の実測結果が未反映

**対象**: `doc/output/36_nfr_calibration_report.md:§3.3、§1 サマリテーブル`

Round 1 で `calibrate_quality.py` を本番 SearchService 経由に書き換えた場合、
dry-run (search_callable=None) では全指標 0.0000 になる。
しかしレポートの実測値は依然として「1.0000」のままであり、
これは旧実装 (自己参照リーク) 時の計測結果が未更新で残っている。

Round 1 修正後に `search_callable=None` 経由で再実行した場合、
`search_backend = "poc_in_memory_dry"` かつ指標 0 になるはずだが、
レポートにその記録がない。
本番 SearchService 経由での再実行も `--db` オプション必須のため
CI 環境での自動実行証跡が存在しない。

**推奨修正**:
- Round 1 修正後の実際の calibration 実行結果を `state/calibration/quality_*.json`
  から引用してレポートを更新する。
- `--dry-run` と `--db 指定あり` の両モードで CI が実行していることを明示する。

---

### M-5: `_bulk_insert_file_acls` の ACL スライスロジックに境界バグ — `slice_end > len(file_ids)` で subset が空になるケース

**対象**: `tests/benchmark/fixtures.py:310-321`

```python
slice_start = (idx * per_sid) % max(1, len(file_ids))
slice_end = slice_start + per_sid
subset = file_ids[slice_start:slice_end]
if not subset:
    subset = file_ids[:per_sid]
```

`slice_end` が `len(file_ids)` を超えると `file_ids[slice_start:slice_end]` は
`file_ids[slice_start:]` (末尾までのスライス) を返し、
`per_sid` 件より少ない ACL エントリになる。
この状態で `if not subset:` は評価されないため、
末尾付近の SID が期待より少ない ACL 権限しか持たない corpus が生成される。
1000 SID シナリオで `per_sid = 100` の場合、
後半 SID は可視ファイル数が減少し、実際より厳しい ACL 条件になる。

これは benchmark_corpus の決定論的な再現性を損ない、
hit rate の計測値がテスト実行毎の corpus 構築順に依存する。

**推奨修正**:
```python
subset = file_ids[slice_start:slice_end] or file_ids[:per_sid]
# → wrap-around を正しく処理
slice_start = (idx * per_sid) % max(1, len(file_ids))
slice_end = min(slice_start + per_sid, len(file_ids))
if len(file_ids[slice_start:slice_end]) < per_sid:
    # wrap-around
    subset = (file_ids[slice_start:] + file_ids[:per_sid])[:per_sid]
```

---

### M-6: 計測環境メタデータの CPU / RAM 情報が不正確 — `platform.processor()` が Windows で空文字列を返すことがある

**対象**: `tests/benchmark/helpers.py:70`

```python
"cpu": platform.processor() or platform.machine(),
```

Windows 11 では `platform.processor()` が空文字列を返すことが多く、
`platform.machine()` にフォールバックすると `"AMD64"` しか得られない。
コア数・クロック周波数・キャッシュサイズが記録されないため、
本番機 (xeon/epyc) vs 開発機 (notebook) の差異が JSON に残らない。

**推奨修正**: `psutil.cpu_count()` / `psutil.virtual_memory().total` を使用する。
psutil が不在なら `os.cpu_count()` と fallback メッセージを記録する。

---

### M-7: `load_acceptance_targets` が YAML キー `classifier_macro_f1` と `f1` の**両方を受け入れ、後者が前者を上書き**する設計バグ

**対象**: `scripts/calibrate_quality.py:157-162`

```python
if "classifier_macro_f1" in raw:
    out["f1"] = float(raw["classifier_macro_f1"])
if "f1" in raw:
    out["f1"] = float(raw["f1"])
```

gold-set YAML が `classifier_macro_f1: 0.7` を持ち、かつ将来的に `f1: 0.8` が
追加された場合、後者が無条件に前者を上書きする。
現状の YAML には `f1` キーが存在しないため問題は顕在化していないが、
SSOT (single source of truth) の意図に反して **2 つの競合キーを同時許容**している。

**推奨修正**: `classifier_macro_f1` を deprecated key として警告を出し、
`f1` を正式キーに一本化する、または YAML スキーマで排他的に定義する。

---

### M-8: F1 監査対応 — `calibrate-quality` の実行が audit_log に記録されていない (NFR-S-13 / F-1)

**対象**: `scripts/calibrate_quality.py:611-644` (main 関数)

`calibrate-quality` コマンドは品質校正という**本番昇格判定の証跡生成行為**であるにもかかわらず、
`AuditService.record_event(action="calibrate_quality", ...)` の呼び出しが存在しない。
NFR-S-13 は「すべてのデータ変更・判定行為を audit log に記録」を要求しており、
本番昇格判定者のサインオフ証跡 (F-2) の前提として calibration 実行自体の記録が必要。

また `write_report` で出力される JSON に対する改竄検知 (ハッシュ値の audit_log への記録)
も存在しない。

**推奨修正**:
- `main()` 内で `write_report` 後に `AuditService.record_event` を呼び、
  出力 JSON のパス・SHA-256・pass_overall を audit_log に記録する。

---

## Minor 指摘

### N-1: `_attach_bootstrap_ci` が calibrate_quality.py から `tests.benchmark.metrics` を import する問題 (C-1 の Minor側面)

**対象**: `scripts/calibrate_quality.py:347`

C-1 で Critical として扱ったが、回避策として `try/except ImportError` で
import を保護し、失敗時は CI を空にしてフォールバックする
防衛的コードも追加すべきである。

---

### N-2: `conftest.py` の `benchmark_corpus` が `build_corpus` を直接 import しているが `helpers.py` の再エクスポートを経由していない — 二重経路

**対象**: `tests/benchmark/conftest.py:18-24`

```python
from tests.benchmark.helpers import (
    BuiltCorpus,
    LoadProfile,
    build_corpus,
    get_active_profile,
)
```

`helpers.py` がリエクスポートするため実質問題はないが、
一部のテストは `fixtures.py` から直接 import し、別のテストは `helpers.py` 経由で
import している。import 経路が 2 本になり、リファクタ時の追従漏れリスクがある。

---

### N-3: `test_acl_cache_hit_rate.py` に `import random as _random` が関数本体内部に埋め込まれており PEP 8 / isort 違反

**対象**: `tests/benchmark/test_acl_cache_hit_rate.py:290,364`

```python
import random as _random  # 関数本体内
```

モジュールトップレベルに移動すべき。

---

### N-4: `36_nfr_calibration_report.md` §2.1 ファイルリストが Round 1 修正前の旧構成 (helpers.py 350 行) を記載したまま

**対象**: `doc/output/36_nfr_calibration_report.md:61-71`

```
- tests/benchmark/helpers.py (1 ファイル / 350 行)
```

Round 1 修正で `helpers.py` は 161 行に削減され、`fixtures.py` / `metrics.py` /
`constants.py` が新設されたが、§2.1 が旧構成のままである。
また「7 ベンチマークケース」の記述も Round 1 で 9 件に増加しているため不整合。

---

## 指摘別評点表

| 観点区分 | 観点 ID | 深刻度 | 評点影響 | 根拠 |
|----------|---------|--------|----------|------|
| A. Round 1 安全性 | A-2 (Bootstrap 小サンプル警告) | C-2 として検出 | -8 | 小サンプル CI 過小評価、判定無効 |
| A. Round 1 安全性 | A-3 (eviction 数値 assertion) | C-3 として検出 | -5 | eviction 証明欠如、NFR 判定不能 |
| A. Round 1 安全性 | A-4 (1000 SID overall 95% 未達の報告反映) | C-4 として検出 | -5 | レポート偽陽性、判定者誤認リスク |
| A. Round 1 安全性 | A-5 (gold-set corpus 分離) | C-5 として検出 | -4 | unit テストへの gold-set リーク残存 |
| B. 新規 Critical | B-3 (cold/hot cache 未分離) | M-2 | -3 | 計測値の解釈不能 |
| B. 新規 Critical | B-1 (再現性 CV 未検証) | M-3 | -2 | jitter 混入リスク |
| C. 残課題再評価 | C-4 (1000 SID 87% 本番昇格条件未達) | C-4 | (上記に含む) | |
| D. 計算正当性 | D-1/D-2/D-3/D-4 | C-6/M-7 | -4 | 定義不明示 |
| E. 統計健全性 | E-1/E-2/E-3 | C-2/M-1 | (上記に含む) | |
| F. 監査対応 | F-1/F-2 | M-8 | -3 | audit log 未記録 |
| G. ドキュメント整合性 | G-1/G-4 | M-4/N-4 | -3 | レポート旧情報残存 |
| Round 1 import 汚染 | (新発見) | C-1 | -6 | 本番 CLI 動作不能リスク |

---

## 評点算出根拠

Round 1 修正後の自己採点 88 点を基点として再減点を算出する。

| カテゴリ | 配点 | Round1 後減点 | Round2 追加減点 | 主な理由 |
|----------|------|--------------|----------------|----------|
| ベンチマーク計測信頼性 | 30 | -3 | -8 | M-2 cold/hot 未分離、M-3 CV 未評価、M-5 ACL スライスバグ |
| プロファイル現実性 | 20 | -5 | -3 | C-4 1000 SID NFR-P-04 未達がレポート未反映 |
| 品質指標計算の正当性 | 25 | -3 | -8 | C-2 Bootstrap CI 過小評価、C-6 F1/mAP 定義不明示、C-1 import 汚染 |
| 実装品質 | 15 | -1 | -4 | C-5 gold-set corpus 分離不完全、M-8 audit 未記録、N-3 isort 違反 |
| レポート品質 | 10 | 0 | -3 | M-4 レポート数値 1.0 未更新、N-4 旧ファイル構成記述残存、C-4 判定誤記 |

**合計: 88 - (8+3+8+4+3) = 88 - 26 = 62 点**

---

## Round 1 残課題の状態

| Round 1 引き継ぎ | 状態 | 備考 |
|------------------|------|------|
| heavy プロファイル実機計測 (T22 初週) | 未着手 (引き継ぎ維持) | 具体的な CI job 定義なし |
| gold-set 50 件拡充 (6 ヶ月) | 未着手 (引き継ぎ維持) | 期限設定は要件と矛盾なし |
| L1_MAX_SIDS 100→500〜1000 チューニング | 未着手 (引き継ぎ維持) | Round 2 C-4 で本番昇格判定への影響が明確化 |
| 1000 SID overall 87% NFR-P-04 未達 | **悪化** — Round 2 C-4 で本番昇格文章の偽陽性を新規発見 | レポート修正が急務 |
| feature_aliases corpus 分離 | **不完全** — Round 2 C-5 で unit テストへのリーク残存を確認 | |
| Bootstrap CI 信頼性 | **不完全** — Round 2 C-2 で小サンプル過小評価を確認 | |

---

## Round 3 修正優先度

| 優先度 | 対応 | 対応指摘 |
|--------|------|----------|
| P1 (ブロッカー) | `bootstrap_ci` を `src/feature_locator/calibration/stats.py` に移動し `tests.benchmark` 依存を解消 | C-1 |
| P1 (ブロッカー) | `36_nfr_calibration_report.md` §1 / §8 で NFR-P-04 1000 SID 未達を明記 | C-4 |
| P1 (ブロッカー) | CI 幅 > 0.2 の場合 `pass_overall=False` / `indeterminate` フラグ追加 | M-1 / C-2 |
| P2 | eviction テストに `eviction_count > 0` アサートを追加、レポートに eviction overall_rate を記録 | C-3 |
| P2 | `main()` に `AuditService.record_event(action="calibrate_quality")` を追加 | M-8 |
| P2 | `precision_recall_f1` / `mAP` の定義を docstring と JSON スキーマに明記 | C-6 |
| P3 | `LatencyStats` に `stddev_ms` / `cv` 追加、warm/cold フェーズ分離 | M-2 / M-3 |
| P3 | `_bulk_insert_file_acls` の wrap-around スライスバグを修正 | M-5 |
| P3 | `load_acceptance_targets` の競合キー (`classifier_macro_f1` vs `f1`) を一本化 | M-7 |
| P3 | `36_nfr_calibration_report.md` §2.1 ファイルリストを Round 1 修正後構成に更新 | N-4 |

---

## 最重要 Critical top 3

1. **C-1: `tests.benchmark.metrics` への本番スクリプト直接依存**
   — 本番環境で `calibrate-quality` CLI が `ModuleNotFoundError` で失敗するリスク。
   Round 1 の C-5 修正 (Bootstrap CI) が逆に本番実行可能性を破壊した。

2. **C-4: 1000 SID シナリオで NFR-P-04 未達 (87%) が本番昇格判定文書に未反映**
   — `36_nfr_calibration_report.md` §8 が「全 NFR 達成」と記述しており、
   本番昇格判定者が NFR-P-04 未達を見落とす可能性が高い。

3. **C-2: Bootstrap CI が小サンプル (n=15) で統計的に過小評価された幅を生成**
   — 本番昇格判定の信頼区間根拠が無効。CI 幅チェックが未実装のため
   判定不能状態が自動検出されない。

---

## 出力レポートパス

- **本レポート**: `C:\work\llmwiki\doc\output\41_t21_dr_round2.md`
- **参照レポート**:
  - `C:\work\llmwiki\doc\output\37_t21_dr_round1.md`
  - `C:\work\llmwiki\doc\output\39_t21_round1_fixes.md`
  - `C:\work\llmwiki\doc\output\36_nfr_calibration_report.md`
  - `C:\work\llmwiki\doc\output\29_audit_review_t20.md`
