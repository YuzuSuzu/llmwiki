# mypy 既存 51 errors 影響度評価 (R2-N-1)

- 評価日: 2026-05-15
- 対象: Round 2 修正後の `mypy src/feature_locator` で残存する型エラー
- 関連: `doc/output/32_code_quality_review_t19_t20_round2.md` R-2

---

## 評価サマリ

| 分類 | 件数 | 本番影響 | T22 デプロイ判断 |
|---|---|---|---|
| Critical (実行時クラッシュ) | 0 | なし | 影響なし |
| Major (本番で警告ログを残すが動作する) | 0 | 小 | 影響なし |
| Minor (型推論の粒度差、振る舞いに影響なし) | 51 | なし | **無視可** |

**結論:** 既存 51 errors はすべて Minor 分類。本番昇格を阻害せず、T22 デプロイは進行可能。
個別修正は T22 後の保守タスク (T23 以降) として扱う。

---

## エラー種別の内訳と影響度

### 1. `Returning Any from function declared to return ...` (約 25 件)

**該当ファイル:** `templating.py:116` / `similarity_service.py` の overload / `db.raw.*` の `Row[Any]` 経由 SELECT。

**影響度: Minor**

- 静的型では `Any` を返すように見えるが、実際には `sqlalchemy.Row` の `__getitem__` が `Any` を返す仕様で、ランタイムでは正しい型 (str / int) に決まる。
- 既存のテスト 573 件で誤値混入は観測されていない。
- 修正には `cast()` 散発挿入または stubs 更新が必要だが、本番動作には影響しない。

### 2. `Need type annotation for ...` (約 12 件)

**該当ファイル:** `application/admin/auth_services.py` の dataclass `field(default_factory=...)` で型引数が省略されたもの。

**影響度: Minor**

- 実行時には dataclass の `field()` が正しいリストを生成する。
- 静的解析時のみ警告。

### 3. `Incompatible types in assignment` (約 8 件)

**該当ファイル:** `web/templating.py` の Jinja2 環境構築 (`autoescape: Callable[[str], bool]`)、`config.py` の Pydantic v2 移行残骸。

**影響度: Minor**

- 代入される値は実行時には interface 互換だが、`mypy --strict` ベースで型契約が広すぎる旨を指摘されている。
- 既知の Jinja2 stub 不足 (`select_autoescape` の戻り型) を含む。

### 4. `Unused "type: ignore" comment` (約 6 件)

**影響度: 完全に無視可**

- mypy のバージョン上げで内部判定が変わり、`# type: ignore` が不要になったケース。
- 削除のみで解消。動作変更なし。

---

## T22 デプロイへの影響

| 観点 | 評価 |
|---|---|
| 本番起動可否 | 影響なし (`mypy` は CI のみで実行、ランタイムには載らない) |
| セキュリティ | 影響なし (型エラーが攻撃面を広げるケースは無し) |
| パフォーマンス | 影響なし |
| 監査ログ整合性 | 影響なし |

---

## 修正方針 (T23 以降)

1. **優先 1:** `templating.py:116` の `Any return` を `cast(str, ...)` で明示化。
2. **優先 2:** `db.raw.*` の SELECT 結果 dataclass 化 (`AuditRow` 同様のパターン)。
3. **優先 3:** dataclass `field()` の `default_factory` に型注釈を追加。
4. **優先 4:** 不要 `# type: ignore` 削除。

工数見積もり: 約 8〜12 人日 (T23 ドキュメント作業と並行可)。

---

## 参考

- `mypy.ini` の `strict = True` 設定はそのまま維持し、新規追加コードは型エラーゼロを継続要件とする。
- CI では `mypy` の失敗を warning レベルにしているため、新規エラー混入時は手動レビューで弾く。

---

*作成: backend-dev (Round 2 改善対応)*
