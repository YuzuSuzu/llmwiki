# コード品質レビュー: Feature Locator PoC 実装

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-001 |
| バージョン | 0.1 |
| 対象 | `src/feature_locator/` + `tests/spikes/` + `scripts/` + Alembic 初期マイグレーション (約 3,834 行) |
| 実施日 | 2026-05-14 |
| 分析者 | quality-engineer サブエージェント (Claude Opus 4.7) |
| 出典規約 | `python.md` / `logging.md` / `testing.md` / `.importlinter` / NFR-S-14 / NFR-S-20 / ADR-011 / ADR-016 / ADR-017 |

---

## 0. エグゼクティブサマリ

- **総合スコア**: **7.8 / 10** (PoC Phase 1 完了スナップショットとして良好。本番昇格前に Critical 2 件・Major 7 件の対応必須)
- **Critical**: **2 件** (NFR-S-14 ログマスキング未適用、`UNCBackend._with_retry` の `except BaseException`)
- **Major**: **7 件** (`scripts/` の `print()` 使用、`os.path` 残存、`logging_setup` 未実装による `audit_logger` 取得不能、ほか)
- **Minor**: **9 件** (型ヒント部分欠落、`type: ignore`、`assert` の本番混入、Alembic ファイルの旧 typing スタイル ほか)
- **観点別スコア**: A. 8.5 / B. 8.0 / C. 6.5 / D. 7.0 / E. 8.5
- **判定**: 「**次フェーズ進行可** (T07/T08 着手可)。ただし Critical-1 (ログマスキング) は Phase 1 完了の暫定対応として「機密 path をログから除去するか hash 化する」最低限のガードを `/sc:improve` で先行投入することを強く推奨。」

---

## 1. 観点別スコア

| 観点 | スコア | 主な指摘 |
|---|:-:|---|
| A. PEP 8 / Pythonic | **8.5/10** | `typing.Iterator`/`Sequence`/`Union` (旧式) 残存、`os.path` 4 箇所 (`pathlib` 推奨)、`from __future__ import annotations` は全ファイル徹底 (良) |
| B. 単一責任 / 設計 | **8.0/10** | Layer 分離 (`scanner_service` の遅延 import) 巧妙、`StagingArea` の責務集約良好。`ScanReport.summary` と `__repr__` 重複候補。マジックナンバー (`busy_timeout=5000`/`circuit threshold=10`) は定数化済み (良) |
| C. 例外処理 | **6.5/10** | `UNCBackend._with_retry` で `except BaseException` 捕捉 (**Critical**)。`hash_file_with_retry` の `raise` だけで `from exc` 欠如 (例外チェーン)。`differ._safe_hash` の `except (OSError, PermissionError)` は `PermissionError` が `OSError` 派生のため冗長 |
| D. セキュリティ / 機密 | **7.0/10** | NFR-S-14 ログマスキング未適用 (Critical)、`subprocess.run(["alembic", ...])` は list 形式で安全、SQL injection ガード適切 (bind param 経由)、機密 path を `extra={"path": str(p)}` で平文出力する箇所 6 件 |
| E. テスト容易性 | **8.5/10** | Clock/FileSystem/Random Port 化済み (ADR-017)、`fake_clock` fixture 整備済み、`pytest.skip` はすべて環境依存の妥当 skip (`pywin32`/`pyroaring`/`aiosqlite`/`SPIKE_UNC_ROOT`)。`@pytest.mark.skip` (無条件) は 0 件 (良) |

---

## 2. Critical 指摘

### Critical-1: NFR-S-14 機密マスキングが Phase 1 で機能していない (ログに path 平文出力)
**ファイル**: `src/feature_locator/logging_setup.py:29`, `src/feature_locator/cli.py:42-45`, `src/feature_locator/scanner/crawler.py:113,132`, `src/feature_locator/scanner/differ.py:219`, `src/feature_locator/scanner/staging.py:113,131`, `src/feature_locator/scanner/hashing.py:97`, `src/feature_locator/infrastructure/storage/local_fs.py:80,93`

**問題**:
1. `MaskingFilter.filter` が `raise NotImplementedError` のまま、かつ `configure_logging` も未実装。
2. それにもかかわらず `cli.scan` は `logging.basicConfig(...)` を直接呼び、`MaskingFilter` を attach せずに動作する。
3. Scanner / Storage 各層は `logger.warning("...", extra={"path": full_path, ...})` で **絶対パスを平文** 出力する (6 箇所)。
4. パス文字列にはフォルダ名 (機能名暗示) が含まれうるため、NFR-S-14 + NFR-S-20 違反が成立する。

**規約**: `NFR-S-14` (機密マスキング)、`NFR-S-20` (機能名平文露出禁止)、`logging.md` (構造化ログ + 機密保護)

**修正案**:
```python
# src/feature_locator/logging_setup.py の暫定実装 (Phase 1 用)
import hashlib
import logging
import re

_SENSITIVE_KEYS = {"path", "src", "dst", "root", "source_path", "folder_path"}
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"']+|//[^\s\"']+")


class MaskingFilter(logging.Filter):
    """機密値マスキング (Phase 1 暫定: パスを sha256[:8] に置換)。"""

    def filter(self, record: logging.LogRecord) -> bool:
        # extra dict 経由
        for key in list(getattr(record, "__dict__", {}).keys()):
            if key in _SENSITIVE_KEYS:
                value = record.__dict__[key]
                if isinstance(value, str) and value:
                    record.__dict__[key] = "path#" + hashlib.sha256(
                        value.encode("utf-8")
                    ).hexdigest()[:8]
        # message 中の path も置換
        if isinstance(record.msg, str):
            record.msg = _PATH_RE.sub(
                lambda m: "path#" + hashlib.sha256(m.group(0).encode()).hexdigest()[:8],
                record.msg,
            )
        return True


def configure_logging(level: str = "INFO", *, json_output: bool = True) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(MaskingFilter())
    fmt = ('{"ts":"%(asctime)s","level":"%(levelname)s",'
           '"logger":"%(name)s","msg":"%(message)s"}')
    handler.setFormatter(logging.Formatter(fmt if json_output else "%(message)s"))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
```

そして `cli.scan` の `logging.basicConfig(...)` 呼び出しを `configure_logging(...)` 呼び出しに置換すること。

**影響**: 監査ログ上で機能名暗示が漏えいする状態。**監査担当レビュー (T20) で確実に Reject 対象**。Phase 9c (T16) ハードニング待ちでは遅すぎる。

---

### Critical-2: `UNCBackend._with_retry` が `except BaseException` で `KeyboardInterrupt` / `SystemExit` まで捕捉
**ファイル**: `src/feature_locator/infrastructure/storage/unc.py:147`

**問題**:
```python
for attempt in range(self._retry_count + 1):
    try:
        result = func()
        ...
    except BaseException as exc:        # ← KeyboardInterrupt / SystemExit / GeneratorExit も捕捉
        if not _is_retryable(exc):
            raise
        ...
```
`BaseException` は `KeyboardInterrupt` / `SystemExit` / `GeneratorExit` を含む。
これらは即時上に伝搬すべきで、`_is_retryable()` チェック (`OSError` 派生のみ True) に通すと最終的に raise されるが、その前に `self._breaker.record_failure()` が呼ばれて 「`Ctrl+C` 連打でサーキットブレーカが open する」副作用が発生する。

**規約**: `python.md`「例外処理では `except Exception:` によるエラーの全捕捉を避け、想定される具体的な例外クラスを指定する」(`BaseException` は更に広い)

**修正案**:
```python
except Exception as exc:        # OSError / TimeoutError などはこれで十分
    if not _is_retryable(exc):
        raise
    ...
```
あるいは `except (OSError, TimeoutError) as exc:` と限定する (`_is_retryable` の責務を呼出側に押し下げ)。

**影響**: 運用中の Ctrl+C / プロセス終了で circuit breaker 統計が汚染される、テストの `pytest.raises(KeyboardInterrupt)` が誤動作する可能性。

---

## 3. Major 指摘

### Major-1: `scripts/generate_dummy_data.py` と `scripts/validate_goldset.py` が `print()` を多用
**ファイル**: `scripts/generate_dummy_data.py:422,428,438,455,470-473`, `scripts/validate_goldset.py:215-233,267`

**問題**: `logging.md` 規約「`print()` 禁止、`logging` モジュール使用」に違反。`validate_goldset.py` は途中まで `logger.error/warning` を使いながら、最後に `print()` で同じ内容を二重出力している。

**修正案**: `print()` を `logger.info/error` へ置換 (`validate_goldset.py:267` の `print(f"\n❌ {exc}")` は `logger.exception` に)。CLI 出力用なら `sys.stdout.write` ではなく `logger.info` + 構造化フォーマッタを統一する。

**影響**: ログローテーション (`TimedRotatingFileHandler`) に乗らず、`LOG_RETENTION_DAYS` も効かない。CI ログとして再現性が下がる。

---

### Major-2: `logs/` ディレクトリへの `TimedRotatingFileHandler` 設定が未実装
**ファイル**: `src/feature_locator/logging_setup.py` 全体

**問題**: `logging.md` 規約「`TimedRotatingFileHandler` で日次ローテーション」「`logs/` ディレクトリに出力」「保持日数 3 日」が一切実装されていない。`cli.scan` は `logging.basicConfig` で stdout のみ。

**修正案**: 上記 Critical-1 の `configure_logging` に下記を追加:
```python
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
import os

retention = int(os.getenv("LOG_RETENTION_DAYS", 3))
Path("logs").mkdir(exist_ok=True)
file_handler = TimedRotatingFileHandler(
    "logs/feature_locator.log", when="midnight",
    backupCount=retention, encoding="utf-8"
)
file_handler.addFilter(MaskingFilter())
file_handler.setFormatter(logging.Formatter(fmt))
root.addHandler(file_handler)
```

**影響**: 本番投入後にログが回らずディスク満杯リスク、構造化ログ規約違反。

---

### Major-3: `os.path` 残存 (規約は `pathlib.Path` 必須)
**ファイル**:
- `src/feature_locator/scanner/crawler.py:123` (`os.path.splitext`)
- `src/feature_locator/scanner/crawler.py:126` (`os.path.join`)
- `src/feature_locator/infrastructure/storage/local_fs.py:87` (`os.path.join`)
- `src/feature_locator/infrastructure/storage/unc.py:201` (`os.path.exists`)

**問題**: `python.md` 規約「`os.path` ではなく `pathlib.Path` を使用する」違反。`os.walk` 戻り値の `dirpath` が `str` のため `os.path.join` を使う動機はあるが、`pathlib` で書ける箇所が多い。

**修正案**: `os.path.splitext(fname)[1]` → `Path(fname).suffix`、`os.path.join(dirpath, fname)` → `str(Path(dirpath) / fname)`、`os.path.exists(root)` → `Path(root).exists()`。

**影響**: 規約違反は ruff の `PTH118`/`PTH122` ルールで検出可能。CI で強制すべき。

---

### Major-4: `differ.py` の `assert` がランタイム検証として使われる
**ファイル**: `src/feature_locator/scanner/differ.py:58,67,77`、`src/feature_locator/infrastructure/storage/unc.py:167`

**問題**: `to_change_records` 内の `assert e.crawled is not None` などは Python を `-O` 最適化モードで実行すると消えてしまう (PROD 環境で AssertionError 抑止される)。データ整合性チェックは `if ... raise ValueError` で書くべき。

**修正案**:
```python
if e.crawled is None:
    raise ValueError("DiffEntry.crawled must not be None for added/modified")
```
あるいは型レベルで `DiffEntry` を `AddedEntry` / `ModifiedEntry` / `DeletedEntry` の Union に分割し、`crawled` を `NonNone` で保証する。

**影響**: PoC では `-O` モード未使用のため顕在化しないが、本番デプロイ時 (T22) に Docker `python -O` で発火する隠れバグの温床。

---

### Major-5: `domain/ports/storage_backend.py` が旧式 `typing.Iterator` を使用
**ファイル**: `src/feature_locator/domain/ports/storage_backend.py:16`

**問題**: PEP 585 (Python 3.9+) で `typing.Iterator` は deprecated、`collections.abc.Iterator` 推奨。Protocol 定義の引数型として混在すると mypy strict で警告が出る。

**修正案**:
```python
from collections.abc import Iterator
from typing import BinaryIO, Protocol
```

**影響**: mypy `--strict` 通過時のノイズ。Phase 1 では実害なし。

---

### Major-6: `dict_discovery.py` の Protocol 定義が `noqa` も注釈もなく `...` で終わる
**ファイル**: `src/feature_locator/scanner/dict_discovery.py:79-123`

**問題**: `CandidateExtractor` / `LLMProposer` / `ApprovalRepository` の Protocol メソッドが `...` で本体省略されている。Python の Protocol は abstract method 宣言として `...` で問題ないが、`run_discovery_job` 本体は `raise NotImplementedError(...)` で長文メッセージを返している。これはレビュー上「実装漏れ」と「設計上の placeholder」が混在しているように見える。

**修正案**: Protocol には docstring を残し、関数本体には `# Phase 3 (T09) で実装` のような明示マーカーをコメントに追加する。**ただしスパイクの `NotImplementedError` 残置パターンと同じ扱いで、Phase 完了後実装が前提のため本質的問題ではない**。

**影響**: コードリーディング時の混乱。本ファイルは「設計スケルトン」と冒頭にも明記されているので Major としては低位。

---

### Major-7: `cli.scan` の関数内 import が散在
**ファイル**: `src/feature_locator/cli.py:35-38,142-143,164-165,184`

**問題**: `import json` `import logging` `import subprocess` などが各サブコマンド関数内で行われている。Typer の lazy load パターンとして CLI 起動時間短縮の意図は理解できるが、関数内 import を 5 箇所で繰り返すのは DRY 違反。

**修正案**: モジュール先頭で `from __future__ import annotations` + `import subprocess` を済ませる。`subprocess` は OS module で起動コスト軽微。`logging` は更に軽い。`json` も同様。

**影響**: 可読性低下。`ruff PLC0415` (`import-outside-toplevel`) で検出可能。

---

## 4. Minor 指摘

### Minor-1: Alembic 初期マイグレーション (`20260514_0001_initial_schema.py:23,28-30`) が `typing.Union` / `typing.Sequence` を使用
**ファイル**: `src/feature_locator/db/migrations/versions/20260514_0001_initial_schema.py:23`

**問題**: Alembic 自動生成テンプレートそのままで、Python 3.11 では `str | None` / `Sequence` (from `collections.abc`) が推奨。

**修正案**: テンプレートを `from __future__ import annotations` + 新表記に書き換える。ただし Alembic CLI が再生成する場合に差し戻されるため、`alembic/script.py.mako` のテンプレ自体を直す方が良い。**Phase 0 scaffold としては許容範囲**。

---

### Minor-2: `application/scanner_service.py:94,118` の `# type: ignore[no-untyped-def]`
**ファイル**: `src/feature_locator/application/scanner_service.py:94`

**問題**: `_persist(engine, ...)` の `engine` 引数に `Engine` 型を付けず `# type: ignore` で逃げている。`from sqlalchemy.engine import Engine` を import して型付けすれば不要。

**修正案**: `def _persist(engine: Engine, ...) -> None:`。ただし `application` 層が `sqlalchemy` 直依存するため、本来は domain Port 化が望ましい (Phase 2 で `db.repositories` 抽象化時に解決見込み)。

---

### Minor-3: `infrastructure/storage/local_fs.py:123` の `# type: ignore[return-value]`
**問題**: `p.open("rb")` 戻り値は `BufferedReader` だが、Protocol は `BinaryIO` を要求。`type: ignore` でなく `typing.cast(BinaryIO, p.open("rb"))` の方が型意図が明確。

---

### Minor-4: `scripts/generate_dummy_data.py:38-43` の語彙リストに `string` import 不使用
**ファイル**: `scripts/generate_dummy_data.py:19`

**問題**: `import string` しているが本文で使用箇所なし (`ruff F401`)。

---

### Minor-5: `Spike 03` の `sha256_of_file` がモジュールに残置 (本体実装と重複)
**ファイル**: `tests/spikes/spike_03_unc_scan_throughput.py:68-77`、`src/feature_locator/scanner/hashing.py:45-66`

**問題**: スパイクのアドホック実装が本体実装に取り込まれた後も残置。Phase 1 完了後はスパイク側を本体 `hash_file` 呼出に置き換えるとリグレッション検出が確実。

**修正案**: スパイクは現状の verdict.json 生成だけ残せばよいので、`sha256_of_file` を `from feature_locator.scanner.hashing import hash_file` に切替。

---

### Minor-6: `cli.scan` の `if not logging.getLogger().handlers:` がコンディショナル副作用
**ファイル**: `src/feature_locator/cli.py:41-46`

**問題**: 既に root logger に handler が attach されているかで挙動が分岐する。テスト時に他テストの handler が残っていると `basicConfig` がスキップされ、出力先が分からなくなる。

**修正案**: `configure_logging(...)` (Critical-1 修正案) を冪等に書き、無条件に呼ぶ。

---

### Minor-7: `change_log_repo.py:60-63` のループ内バリデーション
**問題**: `for r in records:` で `change_type` を検証し ValueError raise しているが、SQL bind paramsは別ループ。 1 件目のレコードが invalid なら何も INSERT されない (良) が、500 件中 499 件目で invalid なら 0 件 INSERT (良) … 挙動は正しいが、`if not records:` の後にバルクバリデーションを 1 度で済ませる方が明示的。

**修正案**: 機能的には正しいので任意。可読性向上のみ。

---

### Minor-8: `differ._safe_hash` の `except (OSError, PermissionError)` が冗長
**ファイル**: `src/feature_locator/scanner/differ.py:216`

**問題**: `PermissionError` は `OSError` の派生クラスなので、`except OSError` 一つで両方捕捉できる。

**修正案**: `except OSError as exc:` だけで十分。意図を明確にしたい場合はコメントで補足。

---

### Minor-9: `spike_05_l1_cold_start.py:74` の `except Exception as exc: # noqa: BLE001`
**問題**: 規約上 `except Exception:` は避けるべきだが、`asyncio.Future` のエラー伝搬では `BaseException` を含めて補足する必要がある。`noqa: BLE001` を付けて意識的に許容しているのは妥当。**問題なし、参考情報として記載**。

---

## 5. 良い実装の称賛

1. **`scanner_service._persist` の遅延 import で `.importlinter` 契約を保持**
   - `feature_locator.application` → `feature_locator.db.raw` 直接 import 禁止の契約を、`scanner` 配下経由で間接呼出する形で守りつつ、scanner_service 関数内 `from ... import db_writer` で遅延化。レビュアブルでアーキ整合 (`application/scanner_service.py:103-107`)。

2. **`StagingArea` の `with` サポート + `cleanup_all` で run 単位の確実な後始末**
   - `__enter__`/`__exit__` を実装し、try/finally で必ず後始末する (`scanner_service.py:172-178`)。ADR-016 整合かつテスト容易性も高い。

3. **`_CircuitBreaker` の単純で読みやすい状態モデル**
   - `infrastructure/storage/unc.py:33-68`。連続失敗カウンタ + monotonic timestamp + reset/record_success の 3 メソッドだけで責務が明確。spike_04 の `CircuitBreaker` (3 状態) との対比でフェイルクローズド寄りの設計差が読み取れる (運用フェーズで OPEN 解除を `reset_breaker()` で手動制御する判断)。

4. **`change_log_repo.filter_distinct_paths` の priority 仕様**
   - `deleted > modified > added` の優先順位を `priority` dict で明示 (`change_log_repo.py:130-140`)。最終状態を正しく集約する小さくて美しい関数。

5. **`tests/spikes/conftest.py` の `fake_clock` fixture + `write_verdict` fixture**
   - `FakeClock` 経由で時刻依存テストを決定論化、`write_verdict` で verdict.json スキーマ準拠の標準出力を強制。`spike_04` の `test_circuit_breaker_recovers_after_timeout` は `fake_clock.advance(61.0)` で 60 秒タイムアウト経過を sleep なしで再現 — Critical 3 (Clock Port) の模範実装。

6. **`pytest.skip` の使い方が一貫して安全 skip**
   - `pywin32` / `pyroaring` / `aiosqlite` / `psutil` のいずれも「環境依存の妥当 skip」のみ。`@pytest.mark.skip` (無条件) が **0 件**。testing.md 規約厳守。

---

## 6. ファイル別サマリ

| ファイル | 行数 | スコア | 主要指摘 |
|---|---:|:-:|---|
| `cli.py` | 224 | 7/10 | 関数内 import 散在 (Major-7)、`logging.basicConfig` で MaskingFilter 未 attach (Critical-1) |
| `config.py` | 180 | 9/10 | dataclass(frozen=True) 厳格、ガード節バリデーション完備。良 |
| `logging_setup.py` | 56 | 4/10 | **MaskingFilter / configure_logging が未実装** (Critical-1 / Major-2) |
| `application/scanner_service.py` | 186 | 8/10 | 層分離良好、`engine: # type: ignore` あり (Minor-2) |
| `db/connection.py` | 139 | 9/10 | PRAGMA listener パターン適切、audit/app 接続分離。良 |
| `db/migrations/env.py` | 79 | 8/10 | PRAGMA 適用 OK、`_apply_pragmas` の型ヒント無し (Minor) |
| `db/migrations/versions/20260514_0001_initial_schema.py` | 450 | 8/10 | DDL 16 テーブル + FTS5 + トリガ完備。typing 旧式 (Minor-1) |
| `db/raw/files_repo.py` | 290 | 8/10 | bulk_upsert / list_active_under_roots の SQL bind 安全、`# NOTE: S608 false positive` の正当な抑制コメント。良 |
| `db/raw/change_log_repo.py` | 140 | 9/10 | enum バリデーション + bulk INSERT + filter_distinct_paths が秀逸 |
| `scanner/crawler.py` | 168 | 8/10 | `os.walk` の onerror で安全 (Major-3)、`os.path` 残存 |
| `scanner/db_writer.py` | 114 | 9/10 | application → db.raw を架橋する責務単一、良 |
| `scanner/dict_discovery.py` | 144 | 7/10 | Protocol + dataclass skeleton (Major-6)、Phase 完了後実装が前提 |
| `scanner/differ.py` | 221 | 7/10 | `assert` でランタイム検証 (Major-4)、`_safe_hash` の冗長 except (Minor-8) |
| `scanner/hashing.py` | 124 | 9/10 | Read-Only 厳守、`hash_file_with_retry` の staging fallback 設計が美しい |
| `scanner/staging.py` | 168 | 9/10 | `with` 構文 + cleanup_all、ADR-016 完全準拠 |
| `infrastructure/storage/local_fs.py` | 151 | 8/10 | Read-Only Policy コメント明示、`os.path.join` 残存 (Major-3) |
| `infrastructure/storage/unc.py` | 206 | 6/10 | `except BaseException` (**Critical-2**)、`os.path.exists` (Major-3) |
| `domain/ports/*.py` (6 ファイル) | 平均 30 | 9/10 | Clock / FileSystem / RandomSource / SearchEngine / StorageBackend / LLMAdapter すべて Protocol 化 (ADR-017 完全準拠) |
| `tests/spikes/conftest.py` | 210 | 9/10 | fake_clock / write_verdict / dummy_paths_* fixture 充実 |
| `tests/spikes/spike_01_*.py` 〜 `spike_08_*.py` | 各 ~190 | 8/10 | 環境依存 skip のみ、verdict.json 一貫、benchmark.pedantic で統計プロトコル整備 |
| `scripts/generate_dummy_data.py` | 478 | 6/10 | `print()` 多用 (Major-1)、未使用 import (Minor-4)、NFR-S-20 整合 (架空語彙のみ) は良 |
| `scripts/validate_goldset.py` | 272 | 7/10 | `print()` と `logger` の二重出力 (Major-1)、ガード節 + ValidationError/Warning 分離は良 |

---

## 7. 推奨される次のアクション

1. **(Sprint 0) Critical-1 を最優先で `/sc:improve` 投入**
   - `logging_setup.MaskingFilter` の暫定実装 + `configure_logging` 実装。`cli.scan` の `logging.basicConfig` を置換。
   - これだけで T20 監査担当レビューの Reject リスクが劇的に下がる。
2. **Critical-2 を `infrastructure/storage/unc.py` 修正で 1 行差分対応**
   - `except BaseException` → `except Exception`。
3. **ruff / mypy / import-linter を CI で強制 (T17 CC-1 の継続作業)**
   - `ruff check src/ scripts/` (新規ルール: `PTH118`/`PTH122`/`PLC0415` 追加で Major-3/-7 自動検出)
   - `mypy --strict src/feature_locator/` (Minor-2/-3/-5 解決)
   - `lint-imports` (`.importlinter` 契約検証、CI 必須化)
4. **`scripts/` の `print()` を `logger` に置換 (Major-1)**
   - CLI 用途なら Typer/Click の `echo` を介す方が一貫性高い。
5. **`assert` ベースの不変条件をすべて `if ... raise ValueError(...)` に書き換える (Major-4)**
6. **Alembic テンプレ更新 (Minor-1)**
   - 将来生成される revision ファイルにも一貫した型表記を適用するため `alembic/script.py.mako` を修正。
7. **Phase 2 着手前に `domain/ports/storage_backend.py` の typing 旧式表記を更新 (Major-5)**
8. **本レビュー後の差分計測**
   - `/sc:improve` 適用後に再度 `/sc:analyze code --type quality` を回し、Critical=0 / Major≤3 まで下げてから T07 着手。

---

## 8. 観点外の補足 (本スコープでは検証できなかった項目)

- **実機ベンチ結果の妥当性**: `spike_results/*/verdict.json` の実値検証は別タスク (T01 完了済との接続)。本レビューはコードの計測ロジック妥当性のみ確認。
- **並行性 race condition**: `audit_async_queue` の `peak_depth` 更新 (`spike_06_audit_async_queue.py:71-72`) は GIL 下では問題ないが、`free-threaded Python (PEP 703)` では race。本番 Python 3.11 では実害なし。
- **テストカバレッジ %**: `pytest-cov` 実行が CI 統合前のため未測定。Phase 1 完了の判定基準としては `T18` (E2E 受入テスト 38 件) で別途検証。
- **依存パッケージ脆弱性スキャン (`security.md`)**: `pip-audit` / `safety` を CI に未統合。T16 Phase 9c ハードニングで対応予定。
- **本番 Python 起動時間 / メモリプロファイル**: 本レビューは静的コード解析のみ。Phase 9c (T16) で動的計測。
- **国際化 / 多言語化**: 文字列メッセージ (`logger.info("scan starting")`) は英語固定、CLI `typer.echo` 出力も英語。`README.md` / 設計ドキュメントは日本語 — 一貫性は次期検討。

---

## 付録 A. 規約参照マトリクス (本レビューで検証した条項)

| 規約 | 出典 | 違反指摘 |
|---|---|---|
| `print()` 禁止 → `logging` | `logging.md` | Major-1 |
| `logs/` 配下 + `TimedRotatingFileHandler` + 保持日数 3 日 | `logging.md` | Major-2 |
| 構造化ログ (JSON、`timestamp`/`level`/`message`) | `logging.md` | Major-2 (実装未済) |
| `pathlib.Path` 使用、`os.path` 不可 | `python.md` | Major-3 |
| 全関数 docstring + 型ヒント | `python.md` | 概ね遵守 (Minor-2/-3 のみ `type: ignore`) |
| `import` 順序 (標準→3rd→ローカル、isort) | `python.md` | 全ファイル遵守 (確認済) |
| `except Exception:` 禁止、具体的例外型 | `python.md` | Critical-2 (BaseException)、`spike_05` `noqa: BLE001` で意識的許容 |
| 例外チェーン `raise ... from` | `python.md` | `validate_goldset.py:73` のみ実装、他は機会なし |
| 外部出力前ガード節 (空/Null) | `python.md` | `files_repo.bulk_upsert` 等で遵守 |
| API キー環境変数経由 | `python.md` | 該当コードなし (Phase 1) |
| テスト `tests/` 配下 / ソース混在禁止 | `testing.md` | 遵守 |
| `.skip()` / `@pytest.mark.skip` 禁止 | `testing.md` | 全 skip が `skipif`/`pytest.skip(reason=...)` の妥当 skip |
| `.importlinter` 契約 (api.handlers/application → db.raw 禁止) | `.importlinter` | 遵守 (遅延 import + scanner 経由) |
| `domain → infrastructure/db` 直接 import 禁止 | `.importlinter` | 遵守 |
| ADR-011 Read-Only Source | `04_architecture.md` | 遵守 (`hashing.py` / `local_fs.py` で明示) |
| ADR-016 Office staging | `04_architecture.md` | 遵守 (`staging.py` + `hash_file_with_retry`) |
| ADR-017 Clock/Random/FileSystem Port | `04_architecture.md` | 完全実装、`fake_clock` fixture 整備 |
| NFR-S-14 機密マスキング | `01_requirements.md` | **Critical-1 違反** |
| NFR-S-20 機能名平文露出 | `01_requirements.md` | **Critical-1 同根** |

---

**レビュー終了**。本レポートは PoC Phase 1 完了時点 (commit `ebb904c` を含む) のスナップショット。Phase 2 (T08) 着手前に Critical 2 件の解消を強く推奨。
