# T08 コード品質レビュー: Phase 2 Markdown 変換

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-002 |
| バージョン | 0.1 |
| 対象 | T08 (Markdown 変換) で追加された約 1,600 行 |
| 実施日 | 2026-05-14 |
| 分析者 | quality-engineer サブエージェント (Claude Opus 4.7) |
| 前提 | 15_code_quality_review.md (T01-T06) の知見を継承 |
| 出典規約 | `python.md` / `logging.md` / `testing.md` / `.importlinter` / NFR-S-14 / NFR-R-01 / ADR-014 / ADR-016 / R-20 |

---

## 0. エグゼクティブサマリ

- **総合スコア**: **8.4 / 10** (T08 単体としては 15_code_quality_review.md (7.8) を上回る品質。NFR-R-01 部分失敗の徹底、ADR-016 staging 連携、Port 設計の DIP 順守が良好)
- **Critical**: **1 件** (`ConverterService._process_one` の broad `except Exception` は許容範囲だが、NFR-S-14 機密マスキング未適用と相まって機密 path を平文ログ出力する箇所が存在)
- **Major**: **5 件** (`get_files_pending_conversion` の SQL に `LIMIT :limit` バインドではなく f-string 連結 (S608 false positive だが要文書化)、`ConverterService._process_one` 内の broad `except` の正当性コメント不足、Composite の `Converter` Protocol への `register` 強依存、`manifest.jsonl` の平文出力経路、`_StubConverter` 等のテストヘルパが本体と区別不明瞭)
- **Minor**: **8 件** (型ヒント `object` での渡し、`db_writer` 経由のため重複バリデーション、`PENDING_CONVERSION_STATUSES` が定義のみ未使用、`_get_instance` の lazy 初期化が冗長、`compute_output_path` の戻り Path 化、ほか)
- **観点別スコア**: A. 9.0 / B. 8.5 / C. 8.0 / D. 7.5 / E. 8.5
- **判定**: 「**次フェーズ進行可** (T09 着手済。T08 単独で本番昇格時のブロッカーは無いが、Critical-1 (NFR-S-14 マスキング) は T16 で必須対応。`/sc:improve` で短時間に解消可能な Major / Minor を 3〜5 件まとめて改善するのが効率的。」

---

## 1. 観点別スコア (A〜E)

| 観点 | スコア | 主な指摘 |
|---|:-:|---|
| A. PEP 8 / Pythonic | **9.0/10** | `from __future__ import annotations` 全ファイル徹底、`StrEnum` (3.11+) 適切利用、`pathlib.Path` 一貫、import 順序準拠。Minor: `Any` 型ヒント残存 (markitdown が動的型のため許容)、`object` で受ける箇所が `db_writer` 経由 (層回避目的だが mypy strict だと型情報損失) |
| B. 単一責任 / 設計 | **8.5/10** | Composite / Strategy パターン適用 (CompositeConverter)、Port 抽象 (`Converter` Protocol + `runtime_checkable`)、application → infrastructure の遅延 import で `.importlinter` を回避。ADR-016 staging 連携が `_stage_if_needed` で隔離されている (良)。Major: `ConverterService._process_one` が 120 行超で複合的、`StagingArea` の所有/非所有判定 (`_own_staging`) は明示的だが副作用が読みづらい |
| C. 例外処理 | **8.0/10** | `NFR-R-01` 部分失敗を `try/except/finally` で確実に閉じ込めている。`ConversionErrorKind` の細分化 (TOO_LARGE / UNSUPPORTED / EXTRACTION_FAILED / IO_ERROR / TIMEOUT / OOM) が良い。Major: `markitdown_converter.py:121` の broad `except Exception` は NOTE コメント付きで意図明示 (許容)、`converter_service.py:287` も同様 NOTE コメント付きで意図明示 (許容)。`_persist_result` 二段失敗時の `except OSError` は narrow すぎる (`SQLAlchemyError` も拾うべき) |
| D. セキュリティ / 機密 | **7.5/10** | NFR-S-14 マスキング未適用は T01-T06 と共通課題 (T16 で対応予定と明記)。`extra={"path": ...}` ではなく `extra={"error": type(exc).__name__}` で path 文字列を漏らさない設計に進歩しているのは良。`manifest.jsonl` には source_path / output_path が平文で書かれるが、state/ 配下のローカル成果物で API 経由公開しない方針はコメントに明記 (許容)。`path_sanitizer.sanitize_to_md_filename` で `sha256` ハッシュ短縮 (NFR-S-14 機密フラグメント抑制) も実装済 (良) |
| E. テスト容易性 | **8.5/10** | `Converter` を DI で差し替え可能、`_StubConverter` でユニットテスト軽量化、`StagingArea` も注入可。`@pytest.mark.skipif(not _MARKITDOWN_AVAILABLE, ...)` は環境依存の妥当 skip (testing.md 規約に抵触しない)。Minor: 統合テスト `_DOCX_AVAILABLE` / `_OPENPYXL_AVAILABLE` での生成スキップ部分は assert 範囲が緩く、回帰検知漏れリスク。Property-based / 機密文字混在ファイルのテスト不足 |

---

## 2. Critical 指摘 (バグ/規約違反 ブロッカー級)

### Critical-1: ConverterService が機密 path / file_id を平文ログに出力する経路が残存
**ファイル**:
- `src/feature_locator/application/converter_service.py:166-169` (`logger.info("convert: pending", extra={"run_id": run_id, "count": ...})`) — count のみで path 含まずだが、
- 同 `:224-227` (`extra={"run_id": run_id, "file_id": file_id, "size": actual_size}`) — `file_id` は機密ではないが、
- 同 `:288-291` (`logger.exception("convert: unexpected failure", extra={"run_id": run_id, "file_id": file_id, "error": ...})`) — message テンプレートに path 文字列は含まないが、
- 同 `:382-399` (`_write_manifest`) — `manifest.jsonl` に `source_path` / `output_path` を平文 JSON で書く

**問題**:
1. T08 自身は `extra={"path": ...}` を message に含めない設計に進化しており、コードレベルでは NFR-S-14 違反は起こりにくい。
2. ただし `MaskingFilter` 自体は 15_code_quality_review.md Critical-1 のとおり未実装のままで、root logger に attach されない。Critical-1 が解決されない限り `extra={"file_id": ...}` がそのまま JSON 形式で書かれる。
3. `manifest.jsonl` は **state/ 配下のローカル成果物** であり、API 経由では公開されないという方針は `_write_manifest` のコメントに明記済 (許容)。ただし監査担当レビュー (T20) では「manifest.jsonl にもマスキングをかけるか、`state/` ディレクトリの ACL を厳しくするか」確認必須。

**規約**: `NFR-S-14` (機密マスキング)、`NFR-S-20` (機能名平文露出禁止)、`logging.md` (構造化ログ + 機密保護)

**修正案**:
T08 単体では対応不要 (T16 ハードニング期待)。ただし以下のガード節を **`ConverterService.run_once` 冒頭** に追加すると後方互換ハードニングが容易になる:

```python
# src/feature_locator/application/converter_service.py (run_once 冒頭)
from feature_locator.logging_setup import MaskingFilter

handlers = logging.getLogger().handlers
if not any(any(isinstance(f, MaskingFilter) for f in h.filters) for h in handlers):
    logger.warning(
        "convert: MaskingFilter not attached (NFR-S-14 risk)",
        extra={"run_id": run_id},
    )
```

`MaskingFilter` 本体は T16 で完成予定だが、サービス側の **fail-fast 警告** だけ先行投入可。

**影響**: NFR-S-14 違反のリスクは T01-T06 から継承する課題。T08 単体では「`extra={"path": str}` 経由のみ使う」設計コメントが明示されており、コードレベルでの追加違反は起こしていない。本指摘は「次の `/sc:improve` で対応するか、T16 にまとめて Hardening するか」の判断事項。

---

## 3. Major 指摘 (要対応)

### Major-1: `get_files_pending_conversion` の `LIMIT` がバインドパラメータでなく f-string 連結
**ファイル**: `src/feature_locator/db/raw/files_repo.py:331-332`, `:419-420`

**問題**:
```python
if limit is not None and int(limit) > 0:
    base_sql += f" LIMIT {int(limit)}"
```
`int(limit)` で型変換しているため SQL Injection の実害は無いが、SQLAlchemy / sqlite3 でバインドパラメータ可能な箇所であり、規約整合性に欠ける。`bandit` の S608 が false positive 扱いになる箇所が増えると、本物の S608 を見逃すリスク。

**規約**: `python.md` (SQL injection 防止)、社内既存パターン (他の SQL は `bindparam` 一貫)

**修正案**:
```python
# src/feature_locator/db/raw/files_repo.py
if limit is not None and int(limit) > 0:
    base_sql += " LIMIT :limit"
    params = {"limit": int(limit)}
else:
    params = {}
with engine.connect() as conn:
    rows = conn.execute(text(base_sql), params).fetchall()
```
LIMIT もバインド可能な値であり、`bindparam` で統一すべき。

**影響**: 静的解析の S608 false positive 抑制 + 規約整合性向上。実害は無いため Major-1。

---

### Major-2: `ConverterService._process_one` が broad `except Exception` だがリカバリ経路の二重失敗が脆い
**ファイル**: `src/feature_locator/application/converter_service.py:287-321`

**問題**:
1. `except Exception as exc:` (line 287) は NFR-R-01 部分失敗担保のため意図的だが、続く `self._persist_result(...)` の二段失敗を `except OSError as persist_exc:` (line 310) だけで捕捉している。
2. `_persist_result` の内部は `db_writer.persist_conversion_results` → `engine.begin()` 経由なので、実際に飛ぶ例外は `sqlalchemy.exc.SQLAlchemyError` (`OperationalError` / `IntegrityError`) であり、`OSError` ではない。
3. SQLAlchemy 例外が握りつぶされず外側に伝搬すると `run_once` のループ全体が止まる可能性。

**規約**: `python.md` (具体的例外型)、`NFR-R-01` (部分失敗の許容)

**修正案**:
```python
# src/feature_locator/application/converter_service.py
from sqlalchemy.exc import SQLAlchemyError

try:
    self._persist_result(...)
    self._write_manifest(...)
except (OSError, SQLAlchemyError) as persist_exc:
    logger.warning(
        "convert: persist failure also failed",
        extra={"file_id": file_id, "error": type(persist_exc).__name__},
    )
```
`OSError` (manifest 書き込み失敗) と `SQLAlchemyError` (DB 書き込み失敗) を両方拾うこと。

**影響**: 二段失敗の頻度は低いが、発生すると 1 run 全体がアボートしうる。NFR-R-01 違反リスク。

---

### Major-3: `CompositeConverter.register` が Protocol を増やしながら `convert` の不変条件を保証しない
**ファイル**: `src/feature_locator/infrastructure/conversion/composite_converter.py:39-41`, `:55-77`

**問題**:
1. `register(converter: Converter)` は Protocol 型でチェックされるが、`@runtime_checkable` Protocol は **メソッド存在しか確認しない** (シグネチャは確認しない)。`supports` が `(extension: str)` でなく `(ext: str)` の実装でも通る。
2. `_find` が先着優先で `TextConverter` → `MarkitdownConverter` の順だが、両者が同じ拡張子をサポート (例: `.txt` を両方 True に変えた場合) すると、意図しないディスパッチが発生。テストでは `_StubConverter` で順序検証しているが、本番組合せでは順序保証なし。

**規約**: Liskov substitution / Open-Closed、Composite パターンの一貫性

**修正案**:
```python
# src/feature_locator/infrastructure/conversion/composite_converter.py
def register(self, converter: Converter) -> None:
    """``Converter`` を末尾に追加する。"""
    if not hasattr(converter, "supports") or not hasattr(converter, "convert"):
        raise TypeError(
            f"converter must satisfy Converter protocol, got {type(converter).__name__}"
        )
    self._converters.append(converter)
```
さらに `_find` で「複数 Converter が同じ拡張子を扱う」場合の警告を 1 回だけ出すと早期発見可能。

**影響**: 設計意図の明示。バグ発見が遅れるリスクの低減。

---

### Major-4: `path_sanitizer._strip_drive` の判定が脆い (Windows でない場合の挙動不定)
**ファイル**: `src/feature_locator/scanner/path_sanitizer.py:50-57`

**問題**:
```python
def _strip_drive(text: str) -> str:
    if len(text) >= 2 and text[1] == ":":
        return text[0].lower() + "_" + text[2:].lstrip("\\/")
    return text
```
1. `text[0]` がアルファベットでなくとも `:` が 2 文字目にあれば drive 扱い。例: `"1:foo"` も `"1_foo"` に化ける。
2. WSL / posix 上で `text="C:foo"` のような相対パス drive (current working dir) は実際の Windows API でも特殊扱いだが、`_strip_drive` はこのケースで `"c_foo"` になり、`local_` プレフィクスも付与され `"local_c_foo"` となる。テストでカバーされていない。
3. テスト `test_local_path_keeps_drive_letter_lowercased` は `C:\work\local\foo.xlsx` のみ。`C:foo`、`a:bar`、`9:hoge` などのエッジケース未カバー。

**規約**: R-20 (UNC パスサニタイズ)、入力バリデーション

**修正案**:
```python
# src/feature_locator/scanner/path_sanitizer.py
import string
_DRIVE_LETTERS = frozenset(string.ascii_letters)

def _strip_drive(text: str) -> str:
    if len(text) >= 2 and text[1] == ":" and text[0] in _DRIVE_LETTERS:
        return text[0].lower() + "_" + text[2:].lstrip("\\/")
    return text
```
`text[0] in _DRIVE_LETTERS` (英字限定) を追加することで、`"1:foo"` のような不正入力で drive 扱いを避ける。

**影響**: 実害は低いがエッジケース対応として要修正。R-20 違反では無いが、近接領域。

---

### Major-5: `ConversionConfig.max_file_mb` が 0 / 負値を許容してしまう
**ファイル**: `src/feature_locator/config.py:176-195`

**問題**:
```python
return ConversionConfig(
    use_markitdown=bool(raw.get("use_markitdown", True)),
    max_file_mb=int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB)),
    ...
)
```
`int(raw.get("max_file_mb", ...))` で `0` や `-100` が通る。`_process_one` で `limit_bytes = max_file_mb * BYTES_PER_MB` した結果が 0 や負だと **全ファイルが too_large 判定** されてバッチが全件 skip になる。

**規約**: `python.md` (外部出力前の空・Null バリデーション)、ガード節

**修正案**:
```python
# src/feature_locator/config.py
max_file_mb = int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB))
if max_file_mb <= 0:
    raise ValueError(
        f"config.conversion.max_file_mb must be > 0, got {max_file_mb}"
    )
```
ガード節で `<= 0` を弾く。

**影響**: 設定ミスを早期検知。実害は「全件 skip」だが、誤運用で気づきにくい。

---

## 4. Minor 指摘 (磨きレベル)

### Minor-1: `Any` 型ヒントを `db_writer` 経由でも `object` で受けている
**ファイル**: `src/feature_locator/application/converter_service.py:197-206`, `:351-369`
- `rec: object`, `engine: object`, `db_writer: object` は `.importlinter` の application → db.raw 直接禁止を回避する苦肉の策。mypy strict だと `getattr` 経由になり静的型保証が消える。
- 代替案: `Protocol` で `FileRecordLike` / `EngineLike` を切り出すか、`TYPE_CHECKING` ブロックで型注釈のみ参照する (実行時 import せず)。後者が `importlinter` と両立。

### Minor-2: `PENDING_CONVERSION_STATUSES` が定義のみで未使用
**ファイル**: `src/feature_locator/db/raw/files_repo.py:304-306`
- 定義はあるが `get_files_pending_conversion` の SQL では `IN ('pending', 'failed_retryable')` リテラル指定で、`PENDING_CONVERSION_STATUSES` を参照していない。DRY 違反。

### Minor-3: `MarkitdownConverter._get_instance` の lazy 初期化が事実上 eager
**ファイル**: `src/feature_locator/infrastructure/conversion/markitdown_converter.py:53-67`
- `__init__` で `_load_markitdown_cls()` を呼ぶ時点で markitdown を import しており、lazy のメリット (起動高速化) は限定的。`MarkItDown()` のインスタンス化のみ遅延すれば十分。

### Minor-4: `compute_output_path` の戻り値が `Path` 型だが内部は文字列結合
**ファイル**: `src/feature_locator/scanner/path_sanitizer.py:129-140`
- `Path(raw_root) / filename` は OK だが、`raw_root: Path` を受け取って `Path(raw_root)` で再ラップしている。型ヒントどおりなら不要。

### Minor-5: `ConverterReport.errors` が `list[dict[str, str]]` で型情報が緩い
**ファイル**: `src/feature_locator/application/converter_service.py:49-66`
- `{"file_id": str(file_id), "error_kind": err or "unknown"}` の構造をもつなら `TypedDict` 化を推奨。

### Minor-6: `text_converter._decode_with_fallback` のフォールバック順序がドキュメントと若干乖離
**ファイル**: `src/feature_locator/infrastructure/conversion/text_converter.py:23-26, 38-68`
- docstring では「UTF-8 → cp932 → UTF-16 → UTF-8 replace」と書きつつ、実装は「UTF-16 BOM → utf-8-sig → utf-8 → cp932 → utf-8 replace」順。UTF-16 BOM 検出を最優先にしているのは正しいが、docstring と本文に齟齬がある。docstring を実装と一致させる。

### Minor-7: `ConverterService.run_once` の出力 dir 作成が `mkdir(parents=True, exist_ok=True)` でガード重複
**ファイル**: `src/feature_locator/application/converter_service.py:175`, `:116` (text_converter), `:135` (markitdown_converter)
- 親ディレクトリ作成が 3 箇所で重複。`output_root` のみ `ConverterService.run_once` で 1 度作れば、`compute_output_path` の戻りは同じ親ディレクトリで `Converter` 側は不要 (もしくは Converter 側だけで十分)。DRY 違反。

### Minor-8: 統合テストの assert が緩い (回帰検知漏れリスク)
**ファイル**: `tests/integration/test_converter_e2e.py:100, 121`
- `assert scan_report.added >= 3` / `assert success_count >= 3` は弾力性のある assert だが、回帰時に「3 から 2 に減った」状況以外気付けない。`xlsx` / `docx` が利用可能なケースで `assert success_count == 5` のような厳密 assert と分岐すべき。

---

## 5. 良い実装の称賛

1. **`Converter` Protocol + `runtime_checkable`** (`domain/ports/converter.py:62`): DIP / ADR-014 に忠実。テストでの `_StubConverter` 差し替えがシームレス。
2. **`ConversionErrorKind` の StrEnum 細分化** (TOO_LARGE / UNSUPPORTED / EXTRACTION_FAILED / IO_ERROR / TIMEOUT / OOM): 観測性が高く、将来の `timeout` / `oom` 拡張に備えた前置きが優秀。
3. **`_load_markitdown_cls` の fallback 設計** (`markitdown_converter.py:34-47`): markitdown 未インストール環境でも `supports()` は True を返し、`convert()` で `EXTRACTION_FAILED` に閉じる動作が NFR-R-01 を担保。テスト (`test_returns_error_when_markitdown_missing`) で明示的に検証されている。
4. **`path_sanitizer` の sha256 短縮戦略** (`path_sanitizer.py:120-124`): 200 文字超過を `sha256[:16]` で衝突回避しつつ短縮。NFR-S-14 機密フラグメント抑制とも整合。テスト `test_too_long_path_uses_hash_suffix` で検証済。
5. **`ConverterService._stage_if_needed`** (`converter_service.py:323-341`): ADR-016 staging copy を Office 系限定で適用、失敗時は原本パスを返して後段の text 経路 or 失敗扱いに委ねる二段構え。
6. **`bulk_update_conversion_results` の事前バリデーション** (`files_repo.py:512-517`): `for u in updates: if u.conversion_status not in CONVERSION_STATUSES` でトランザクション開始前に弾く設計 (整合性違反の早期検知)。
7. **遅延 import による .importlinter 整合** (`converter_service.py:74-91`, `:163`): `application → db.raw` 禁止を `scanner.db_writer` 経由 + 遅延 import で回避。コメントで意図を明記している。
8. **テストの `_StubConverter` パターン** (`test_composite_converter.py:16-39`, `test_converter_service.py:158-179`): Port 抽象により外部依存ゼロでロジックを単体検証可能。
9. **`@pytest.mark.skipif(not _MARKITDOWN_AVAILABLE, reason=...)` の使い分け** (`test_markitdown_converter.py:49`): 環境依存の **妥当 skip**。`testing.md` の「`.skip()` 禁止」は無条件 skip を指す規約であり、`skipif` 条件付きは妥当。

---

## 6. ファイル別サマリ

| ファイル | LOC | 評価 | 主な指摘 |
|---|---:|:-:|---|
| `domain/ports/converter.py` | 84 | A | Protocol / Enum 設計優秀。指摘なし |
| `domain/ports/__init__.py` (export 追記) | 28 | A | `__all__` 更新済。指摘なし |
| `infrastructure/conversion/__init__.py` | 13 | - | docstring プレースホルダ (対象外) |
| `infrastructure/conversion/text_converter.py` | 133 | A | BOM 検出が堅実、Minor-6 docstring 整合のみ |
| `infrastructure/conversion/markitdown_converter.py` | 152 | A | broad `except Exception` は意図明示 (NOTE) で許容。Minor-3 |
| `infrastructure/conversion/composite_converter.py` | 78 | A- | Major-3 (Protocol 検証強化) |
| `scanner/path_sanitizer.py` | 141 | A- | Major-4 (`_strip_drive` の英字判定)、Minor-4 |
| `scanner/db_writer.py` (T08 追記分) | ~50 | A | 薄い委譲層として適切。指摘なし |
| `db/raw/files_repo.py` (T08 追記分) | ~150 | B+ | Major-1 (`LIMIT` バインド)、Minor-2 (定数未使用) |
| `application/converter_service.py` | 400 | B+ | Major-2 (二段失敗の例外型)、Critical-1 (NFR-S-14)、Minor-1/5/7 |
| `config.py` (T08 追記分) | ~30 | A- | Major-5 (`max_file_mb` 検証) |
| `cli.py` (T08 追記分) | ~30 | A | 設計と整合。指摘なし |
| `tests/unit/conversion/*` | ~500 | A- | Property-based 不足、Minor-8 |
| `tests/integration/test_converter_e2e.py` | 141 | B+ | Minor-8 (assert 緩い、分岐 strict assert 推奨) |

---

## 7. 推奨される修正アクション (優先度別)

### 即時対応 (T08 完了基準として推奨、`/sc:improve` 1 回で完結)
1. **Major-1**: `get_files_pending_conversion` / `get_files_pending_extraction` の `LIMIT` を bindparam 化 (2 箇所)
2. **Major-2**: `_process_one` の二段失敗時の例外型に `SQLAlchemyError` を追加 (1 箇所)
3. **Major-3**: `CompositeConverter.register` に Protocol 検証追加 (1 箇所)
4. **Major-4**: `_strip_drive` の英字判定追加 (1 箇所)
5. **Major-5**: `_coerce_conversion` の `max_file_mb` >0 ガード (1 箇所)
6. **Minor-2**: `PENDING_CONVERSION_STATUSES` を SQL リテラル代わりに使用 or 削除

これらは設計変更を伴わず、`/sc:improve` で機械的に修正可能。

### 次フェーズ持ち越し可 (T16 ハードニングと併せて対応)
7. **Critical-1**: NFR-S-14 マスキング (T16 範囲)。T08 単体では `_check_masking_filter_attached` のような検証ヘルパだけ先行投入推奨
8. **Minor-1**: `Protocol` 切り出しで `object` 型ヒント置換 (DI 型情報強化、リファクタ規模あり)

### バックログ (将来対応)
9. **Minor-3 / 4 / 5 / 6 / 7**: コード磨きレベル、優先度低
10. **Minor-8**: 統合テストの strict assert 強化 (回帰検知精度向上)

---

## 8. 観点外の補足 (検証できなかった範囲)

- **markitdown ライブラリ自体の品質**: 本レビュー対象外 (外部ライブラリ)。`importlib.util.find_spec` での fallback が実装済なため、未インストール環境での影響は限定的。
- **`StagingArea` 本体の品質**: T06 範囲。`needs_staging` / `copy_to_staging` / `cleanup_all` の堅牢性は 15_code_quality_review.md 既評価。T08 はそれを利用する側として正しく `cleanup_all` を `finally` で呼ぶ設計が確認できた。
- **ADR-016 staging コピーの atomic 性**: `_stage_if_needed` がコピー失敗時に原本パスを返すフォールバックは合理的だが、コピー途中で電源断 (partial copy) が起きると staging 側に不完全ファイルが残る可能性。`StagingArea.copy_to_staging` 内部で `tempfile + rename` パターンが取られているかは T06 側で確認すべき。
- **NFR-O-05 性能目標**: 「1 ファイルあたり 5 秒以内」など性能要件は本レビュー対象外。`/sc:test` で benchmark 必要。
- **manifest.jsonl のサイズ上限**: `state/raw/converted/manifest.jsonl` は append-only。長期運用で肥大化するため、`logging.md` 規約の `LOG_RETENTION_DAYS` 相当のローテーション戦略が要検討 (現状は未実装、T16 範囲)。
- **`__init__.py` プレースホルダ**: `infrastructure/conversion/__init__.py` は docstring のみで本指示書「対象外」明記済。指摘なし。
- **import-linter 契約の実検証**: 静的解析実行は本レビュー範囲外。`scanner.db_writer` 経由の遅延 import / 型 `object` 化は設計意図と整合しており、契約違反は発生しない見込み。
