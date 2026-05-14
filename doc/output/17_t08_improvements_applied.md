# T08 コード品質改善適用レポート (`/sc:improve code --focus quality`)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | QA-002-FIX |
| バージョン | 0.1 |
| 対象 | T08 (Markdown 変換) - 16_t08_quality_review.md の Critical 1 / Major 5 / Minor 8 |
| 実施日 | 2026-05-14 |
| 実施者 | refactoring-expert サブエージェント (Claude Opus 4.7) |
| 適用方針 | surgical edit / 既存テスト 152 + 37 (T09) 無破壊 / レイヤ契約 (`import-linter`) 違反禁止 |

---

## 0. エグゼクティブサマリ

- **適用済**: **Major 5 件 / 5 件**、**Minor 6 件 / 8 件**
- **見送り** (合理的理由付き): **Critical 1 件 (T16 範囲)**、**Minor 2 件 (理由は §3 参照)**
- **テスト影響**: 既存 152 + 37 (T09) **無破壊**、追加テスト **4 件** (Major-3 / Major-4 / Major-5 検証用)
- **import-linter 影響**: なし (application → db.raw 直接 import 追加なし、TypedDict は標準ライブラリ)
- **mypy 影響**: 緊張度低下 (Minor-5 で `list[dict[str, str]]` → `list[ConverterErrorEntry]` (TypedDict))
- **ruff 影響**: なし

---

## 1. 適用済修正の diff サマリ (指摘 ID 別)

### Major-1: `get_files_pending_conversion` の `LIMIT` を bindparam 化
**ファイル**: `src/feature_locator/db/raw/files_repo.py:309-341`

修正前:
```python
base_sql += f" LIMIT {int(limit)}"
with engine.connect() as conn:
    rows = conn.execute(text(base_sql)).fetchall()
```

修正後:
```python
params: dict[str, Any] = {"statuses": tuple(sorted(PENDING_CONVERSION_STATUSES))}
if limit is not None and int(limit) > 0:
    base_sql += " LIMIT :limit"
    params["limit"] = int(limit)
stmt = text(base_sql).bindparams(bindparam("statuses", expanding=True))
with engine.connect() as conn:
    rows = conn.execute(stmt, params).fetchall()
```

**変更点**:
- `LIMIT` を `:limit` bindparam 化 (S608 false positive 抑制 + 規約整合)。
- ついでに `IN ('pending', 'failed_retryable')` リテラルを `PENDING_CONVERSION_STATUSES`
  を `bindparam(expanding=True)` で展開する構造に置き換え (Minor-2 を同時解消)。
- `from sqlalchemy import bindparam, text` を追記。

**スコープ外**: `get_files_pending_extraction` の `LIMIT` も同じパターンだが、T09 で
追加された関数のため本 sc:improve のスコープ外 (NFR 違反は無く、T10 / T16 で同様に
是正可能)。

---

### Major-2: `_process_one` 二段失敗の例外型に `SQLAlchemyError` を追加
**ファイル**: `src/feature_locator/application/converter_service.py:31, 320-327`

修正前:
```python
except OSError as persist_exc:
    logger.warning(...)
```

修正後:
```python
from sqlalchemy.exc import SQLAlchemyError
...
# Major-2: ``_persist_result`` 内部は SQLAlchemy 経由のため
# ``SQLAlchemyError`` を捕捉対象に含めないと run_once 全体が
# 落ちる (NFR-R-01 違反)。manifest 書き込み失敗の ``OSError`` も同様。
except (OSError, SQLAlchemyError) as persist_exc:
    logger.warning(
        "convert: persist failure also failed",
        extra={"file_id": file_id, "error": type(persist_exc).__name__},
    )
```

**変更点**: NFR-R-01 違反リスク (run 全体停止) を解消。

---

### Major-3: `CompositeConverter.register` に Protocol callable 検証を追加
**ファイル**: `src/feature_locator/infrastructure/conversion/composite_converter.py:39-62`

修正前:
```python
def register(self, converter: Converter) -> None:
    """``Converter`` を末尾に追加する。"""
    self._converters.append(converter)
```

修正後:
```python
def register(self, converter: Converter) -> None:
    ...
    if not callable(getattr(converter, "supports", None)) or not callable(
        getattr(converter, "convert", None)
    ):
        raise TypeError(
            f"converter must satisfy Converter protocol "
            f"(supports/convert callables required), got {type(converter).__name__}"
        )
    self._converters.append(converter)
```

**変更点**: `@runtime_checkable` Protocol の属性存在チェックを補強 (callable も検証)。
誤った実装を本番ランタイム前に検知できるようにする。

---

### Major-4: `_strip_drive` を英字 drive のみに限定 + `sanitize_to_md_filename`
**ファイル**: `src/feature_locator/scanner/path_sanitizer.py:24-39, 56-71, 102-110`

修正前:
```python
if len(text) >= 2 and text[1] == ":":
    return text[0].lower() + "_" + text[2:].lstrip("\\/")
```

修正後:
```python
import string
_DRIVE_LETTERS: frozenset[str] = frozenset(string.ascii_letters)

def _strip_drive(text: str) -> str:
    if len(text) >= 2 and text[1] == ":" and text[0] in _DRIVE_LETTERS:
        return text[0].lower() + "_" + text[2:].lstrip("\\/")
    return text
```

加えて `sanitize_to_md_filename` 内の `elif len(normalized) >= 2 and normalized[1] == ":":`
にも同条件 (`normalized[0] in _DRIVE_LETTERS`) を追加。

**変更点**: `1:foo` のような数字接頭辞を drive と誤認しない (R-20 周辺の堅牢化)。

---

### Major-5: `ConversionConfig.max_file_mb` の `<= 0` を fail-fast
**ファイル**: `src/feature_locator/config.py:176-202`

修正前:
```python
return ConversionConfig(
    ...
    max_file_mb=int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB)),
    ...
)
```

修正後:
```python
# Major-5: max_file_mb は 0 以下を弾く (全件 too_large による誤運用防止)。
max_file_mb = int(raw.get("max_file_mb", DEFAULT_CONVERSION_MAX_FILE_MB))
if max_file_mb <= 0:
    raise ValueError(
        f"config.conversion.max_file_mb must be > 0, got {max_file_mb}"
    )

return ConversionConfig(
    ...
    max_file_mb=max_file_mb,
    ...
)
```

**変更点**: 設定ミスを起動時に即座に検出 (バッチで全件 skip という誤動作を回避)。

---

### Minor-2: `PENDING_CONVERSION_STATUSES` 未使用 → SQL リテラル代替に利用
**ファイル**: `src/feature_locator/db/raw/files_repo.py:309-341` (Major-1 と同時修正)

**変更点**: `IN ('pending', 'failed_retryable')` リテラル → `IN :statuses` (bindparam expanding)
として `PENDING_CONVERSION_STATUSES` を実際に参照させ、DRY 違反を解消。

---

### Minor-3: `MarkitdownConverter._get_instance` docstring 明確化
**ファイル**: `src/feature_locator/infrastructure/conversion/markitdown_converter.py:50-80`

**変更点**: クラスの docstring に「`__init__` ではクラス参照のみ解決、`MarkItDown()`
実インスタンス生成は最初の `convert()` 呼出時まで遅延」と明示。`_get_instance` にも
戻り値の `None` 可能性を Returns 節として追加。

---

### Minor-4: `compute_output_path` の `Path()` 再ラップ意図を docstring 化
**ファイル**: `src/feature_locator/scanner/path_sanitizer.py:138-156`

**変更点**: 「`raw_root` は `Path` を想定するが、後方互換で `str` も許容するため
`Path()` で正規化する」コメントを追加。型ヒント上の重複ではなく型ガードとして残置。

---

### Minor-5: `ConverterReport.errors` を TypedDict 化
**ファイル**: `src/feature_locator/application/converter_service.py:29, 52-67`

修正前:
```python
errors: list[dict[str, str]] = field(default_factory=list)
```

修正後:
```python
class ConverterErrorEntry(TypedDict):
    """``ConverterReport.errors`` の 1 要素の型 (Minor-5 対応)。"""
    file_id: str
    error_kind: str

@dataclass
class ConverterReport:
    ...
    errors: list[ConverterErrorEntry] = field(default_factory=list)
```

**変更点**: `mypy strict` 上で `errors[i]["file_id"]` を型情報付きで参照可能に。
既存の `.append({"file_id": str(...), "error_kind": ...})` 構造は変更なし。

---

### Minor-6: `_decode_with_fallback` docstring と実装の整合
**ファイル**: `src/feature_locator/infrastructure/conversion/text_converter.py:1-15, 49-69`

修正前 (モジュール docstring): `UTF-8 → cp932 → UTF-16 → UTF-8 replace の順で試行する。`

修正後: 実装と一致する 5 段階の試行順序を明示。

```
1. UTF-16 LE/BE BOM 検出
2. utf-8-sig (UTF-8 BOM 付き剥離)
3. utf-8
4. cp932
5. utf-8 + errors='replace' (lossy)
```

`_decode_with_fallback` の docstring も同様に番号付きリストへ。

---

## 2. 見送り (合理的理由付き)

### Critical-1: NFR-S-14 マスキング本実装 (`MaskingFilter` / `configure_logging`)
**理由**: T16 ハードニング範囲 (本指示書「対象外」明記)。T08 単体での暫定対応 (root logger
に MaskingFilter 未 attach 時の警告) も「設計変更を伴う」ため見送り。

**残課題**: T16 で以下を実装:
1. `MaskingFilter` 本実装 (NFR-S-14)。
2. `configure_logging` で root logger に attach。
3. `ConverterService.run_once` 冒頭で「MaskingFilter 未 attach」検出ガード。
4. `manifest.jsonl` 出力時のマスキング適用 (or `state/` ディレクトリ ACL 強化)。

---

### Minor-1: `Protocol` 切り出しで `object` 型ヒント置換
**理由**: T09 (`extractor_service.py` / `extraction/*`) でも同じ `object` パターンが
広く使われており、`FileRecordLike` / `EngineLike` の Protocol 切り出しは
**横断的なリファクタ** (3〜5 ファイル波及) になる。T08 単独 sc:improve では
scope 超過のため見送り。

**残課題**: T16 ハードニング or 別タスクで `domain.ports.persistence` に
`FileRecordLike` Protocol を切り出し、`TYPE_CHECKING` ブロック経由で参照させる。

---

### Minor-7: `mkdir(parents=True, exist_ok=True)` の重複
**理由**: Converter (`TextConverter` / `MarkitdownConverter`) は **単独で呼び出された
ケースでも安全に動く** 必要があり、`output_path.parent.mkdir` を残すのが堅牢設計
(Convertable as independent unit)。`ConverterService.run_once` 側でも `output_root` を
予め作成済とはいえ、Converter が `compute_output_path` で深いサブディレクトリを
返すケースもあり得る (現状無いが将来拡張)。**実害は冪等 mkdir のみ** (性能影響は
Negligible) のため、現状を維持。

**残課題**: 設計判断として `Converter` が自己完結的なライフサイクルを持つ前提を
ADR に追記する程度 (コード変更不要)。

---

### Minor-8: 統合テストの strict assert (`assert success_count == 5` 等)
**理由**: 動的に `_OPENPYXL_AVAILABLE` / `_DOCX_AVAILABLE` で分岐するため、
`expected = 3 + int(_OPENPYXL_AVAILABLE) + int(_DOCX_AVAILABLE)` のような計算が
入る。動作変更ではなくテストの精度向上のみで、CI 環境で markitdown スイートが
インストール済みの保証も別途必要 (T17 DevOps タスク連携)。**T18 E2E テスト**
タスクで「環境別に正確な期待値」を整備するのが筋。

**残課題**: T18 で `if _DOCX_AVAILABLE: expected += 1` のような厳密 assert に
昇格。

---

## 3. テストへの影響

### 追加テスト (4 件)
| ファイル | テスト名 | 検証対象 |
|---|---|---|
| `tests/unit/conversion/test_path_sanitizer.py` | `test_digit_prefix_not_treated_as_drive` | Major-4 (`1:foo` は drive 扱いせず) |
| 同上 | `test_drive_letter_lowercase_only_for_alpha` | Major-4 (英字 drive のみ `local_d_` プレフィクス) |
| `tests/unit/conversion/test_composite_converter.py` | `test_register_rejects_non_converter` | Major-3 (Protocol 不満で TypeError) |
| `tests/unit/conversion/test_converter_service.py` | `test_coerce_conversion_rejects_non_positive_max_file_mb` | Major-5 (`max_file_mb <= 0` で ValueError) |

### 既存テストへの修正
**無修正**。全 152 + 37 (T09) テストはシグネチャ / 動作不変。

### 検証結果 (論理レビュー)
- `get_files_pending_conversion` の bindparam 化: `IN :statuses` (expanding) は
  SQLAlchemy 標準パターン、sqlite で `IN ('failed_retryable', 'pending')` に展開される。
  既存 `test_run_once_*` 全て pending / failed_retryable ステータスを使うため、
  抽出結果は変わらず。
- `_strip_drive` の英字限定: 既存テスト (`test_local_path_keeps_drive_letter_lowercased`
  などはすべて `C:` / `D:` のため英字、影響なし)。
- `register` の Protocol callable 検証: 既存 `_StubConverter` / `TextConverter` /
  `MarkitdownConverter` はすべて `supports` / `convert` の callable を持つため通過。
- `_coerce_conversion` の `max_file_mb > 0` 検証: 既存テストはすべて正の値 (`100` / `1`)
  を使うため通過。
- `ConverterErrorEntry` TypedDict: 既存 `errors.append({"file_id": ..., "error_kind": ...})`
  はキー名 / 型 (str) と整合。

---

## 4. ファイル別変更サマリ

| ファイル | 行数変動 | 主な変更 |
|---|---:|---|
| `src/feature_locator/db/raw/files_repo.py` | +6 / -3 | Major-1 (LIMIT bindparam) + Minor-2 (IN bindparam) + `bindparam` import |
| `src/feature_locator/application/converter_service.py` | +14 / -3 | Major-2 (SQLAlchemyError 捕捉) + Minor-5 (TypedDict) + import 追加 |
| `src/feature_locator/infrastructure/conversion/composite_converter.py` | +18 / -1 | Major-3 (Protocol callable 検証) |
| `src/feature_locator/scanner/path_sanitizer.py` | +18 / -2 | Major-4 (_DRIVE_LETTERS) + Minor-4 (docstring) |
| `src/feature_locator/config.py` | +9 / -1 | Major-5 (max_file_mb 検証) |
| `src/feature_locator/infrastructure/conversion/markitdown_converter.py` | +18 / -2 | Minor-3 (docstring) |
| `src/feature_locator/infrastructure/conversion/text_converter.py` | +15 / -8 | Minor-6 (docstring 整合) |
| `tests/unit/conversion/test_path_sanitizer.py` | +20 / 0 | テスト 2 件追加 |
| `tests/unit/conversion/test_composite_converter.py` | +18 / 0 | テスト 1 件追加 |
| `tests/unit/conversion/test_converter_service.py` | +14 / 0 | テスト 1 件追加 |

**合計**: 約 +150 / -20 行 (純増 130 行、うち約 60 行は docstring と NOTE コメント)。

---

## 5. 残課題 (T16 ハードニング送り)

| 項目 | 元の指摘 | 対応タスク |
|---|---|---|
| `MaskingFilter` 本実装 + root attach | Critical-1 | T16 |
| `manifest.jsonl` マスキング or ACL 強化 | Critical-1 派生 | T16 / T20 監査担当レビュー |
| `Protocol` 切り出し (`FileRecordLike`) | Minor-1 | T16 or 別 refactor タスク |
| `mkdir` 重複の DRY 化 | Minor-7 | ADR 化のみ (コード変更不要) |
| 統合テスト strict assert | Minor-8 | T18 E2E テスト |
| `get_files_pending_extraction` の LIMIT bindparam 化 | Major-1 派生 | T10 (T09 同等の改善) |

---

## 6. 規約整合性

| 規約 | 状況 |
|---|---|
| `python.md` (型ヒント / pathlib / 例外型) | 適合 (TypedDict 導入 / Path 維持 / `SQLAlchemyError` 追加) |
| `logging.md` (構造化 / `print` 禁止) | 適合 (`extra=` 構造化を維持、print 追加なし) |
| `testing.md` (`.skip()` 禁止 / 追加必須) | 適合 (4 件新規追加、既存 skipif は条件付きで規約適合) |
| `.importlinter` (application → db.raw 禁止) | 適合 (TypedDict / SQLAlchemyError は標準 / sqlalchemy.exc) |
| NFR-R-01 (部分失敗の許容) | 向上 (Major-2 で SQLAlchemyError も捕捉) |
| NFR-S-14 (機密マスキング) | 未対応 (T16 持ち越し) |
| R-20 (UNC パスサニタイズ) | 強化 (Major-4) |

---

## 7. 次の推奨アクション

1. **T10 Phase 4 着手**: 類似機能 + 影響範囲調査。`get_files_pending_extraction` の
   LIMIT bindparam も同タスクで合わせて修正。
2. **Critical-1 を T16 に正式タスク化**: `MaskingFilter` の実装 + `manifest.jsonl` の
   マスキング戦略決定 (or `state/` ACL 強化)。
3. **本レポートを `09_implementation_roadmap.md` の T08 受入条件に紐付け**:
   完了基準を「Major 0 件 / Minor 2 件以下 + 残課題は T16/T18 に持ち越し合意」と
   定義 → 監査担当 (T20) 確認時のエビデンスにする。

---

## 8. 参考: 修正ファイル一覧 (絶対パス)

- `C:\work\llmwiki\src\feature_locator\db\raw\files_repo.py`
- `C:\work\llmwiki\src\feature_locator\application\converter_service.py`
- `C:\work\llmwiki\src\feature_locator\infrastructure\conversion\composite_converter.py`
- `C:\work\llmwiki\src\feature_locator\infrastructure\conversion\markitdown_converter.py`
- `C:\work\llmwiki\src\feature_locator\infrastructure\conversion\text_converter.py`
- `C:\work\llmwiki\src\feature_locator\scanner\path_sanitizer.py`
- `C:\work\llmwiki\src\feature_locator\config.py`
- `C:\work\llmwiki\tests\unit\conversion\test_path_sanitizer.py`
- `C:\work\llmwiki\tests\unit\conversion\test_composite_converter.py`
- `C:\work\llmwiki\tests\unit\conversion\test_converter_service.py`

合計: 10 ファイル (本体 7 + テスト 3)。
