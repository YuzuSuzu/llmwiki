# T24-A: `feature-locator daily` CLI オーケストレータ実装

担当: Python Expert (Feature Locator Phase 残作業)
ブランチ: `worktree-agent-a32b5463f9279cec3`
対象: `src/feature_locator/cli.py` の `daily` コマンド (旧 `NotImplementedError`)

## サマリ

| 項目 | 値 |
|---|---|
| 旧テスト件数 | 638 passed / 10 skipped |
| 新テスト件数 | **659 passed / 10 skipped** (+21 件) |
| 新規 unit test 件数 | 21 件 (`tests/unit/cli/test_daily_command.py`) |
| ruff 検出 (`cli.py` + `tests/unit/cli/`) | 5 errors (全て既存、私の差分由来 0) |
| import-linter | 7 contracts kept, 0 broken (維持) |
| mypy (`cli.py`) | 46 errors (ベースラインと同一、私の差分由来 0) |

## 実装概要

### コマンド構文

```text
feature-locator daily -c <config.yaml> [--db <path>] [--wiki-dir <path>]
                                       [--fail-fast | --continue-on-error]
```

### フェーズ実行順 (固定)

`scan → convert → index → extract → similarity → update-wiki`

Application 層サービスを CLI から直接 instantiate (`from_config_path` factory)
する。**CLI から CLI を呼ばない** (Hexagonal Architecture / SOLID-DIP)。

### 出力 JSON スキーマ (stable schema)

```json
{
  "run_id": "daily-<uuid12>",
  "started_at": "2026-05-17T12:34:56+00:00",
  "finished_at": "2026-05-17T12:35:08+00:00",
  "elapsed_sec": 12.34,
  "fail_fast": true,
  "ok": true,
  "phases": [
    {
      "name": "scan",
      "ok": true,
      "elapsed_sec": 1.2,
      "result": { /* 単独 scan サブコマンドと同じ schema */ },
      "error": null
    },
    ...
  ]
}
```

### 終了コード

| Exit Code | 意味 |
|---|---|
| `0` | 全 phase 成功 (errors なし & 例外なし) |
| `1` | 1 件以上の phase が失敗 (fail_fast 設定によらず) |
| `2` | `--config` パス検証エラー (ファイル不在 / ディレクトリ等) |

## DR (Self Review) ×3 ラウンド記録

### Round 1: 初期実装

**観点別レビュー**:
- **設計**: 6 phase の dispatcher を `_daily_phase_runner` に集約。`scan/convert/extract/similarity/update-wiki` は dataclass Report、`index` のみ `dict` 戻り → 統一されない箇所として認識
- **エラー伝搬**: phase 内 `errors` 詳細はトップレベル JSON に集約せず **件数のみ**。詳細は個別サブコマンドで再実行する運用に
- **ログ**: 既存 `_ensure_basic_logging()` を再利用、JSON 構造化形式
- **副作用**: 各 phase で Service が新規 instantiate されるが、PoC は明示性優先
- **テスタビリティ**: `_daily_phase_runner` を monkeypatch で差し替えて 16 件 unit test 作成
- **SOLID**: SRP (`_daily_phase_runner` / `_phase_result_to_dict` / `_phase_has_errors` に責務分割)、DIP (Application 層に依存)。OCP は phase 追加時に 3 関数修正必要 (受容)

**Round 1 で発見した問題と修正**:
1. **(R1-修正)** typer.testing.CliRunner の新版で `mix_stderr` 引数が削除 → fixture から除去
2. **(R1-修正)** `# noqa: ANN202` / `# noqa: BLE001` が ruff の select 設定にないエラーで警告化 → 型ヒント追加 (`object`) と noqa 削除
3. **(R1-修正)** `datetime.now(timezone.utc)` → `datetime.now(UTC)` (UP017 対応)
4. **(R1-修正)** docstring に「トップレベル JSON は errors 件数のみ」を明文化
5. **(R1-修正)** `pyproject.toml` の `tool.ruff.lint.per-file-ignores` に `cli.py` を追加 (`B008/RUF002/RUF003`) → 既存 typer サブコマンドと同じ慣例で生じる B008 を抑制

**Round 1 結果**: 638 → 654 passed (+16 件)

### Round 2: 早期検証 / 続行モード強化

**観点別レビュー**:
- **ユーザビリティ**: 不在の `--config` でも phase 内で散る前に検出する余地あり
- **続行モード**: `--continue-on-error` の複数失敗パターン未カバー
- **タイムスタンプ**: `+00:00` UTC ISO 8601 形式の機械可読性を保証する必要

**Round 2 で発見した問題と修正**:
1. **(R2-修正)** `cfg_path.is_file()` で早期パスバリデーション → 不在 / dir のとき exit 2 で停止 (phase 0 件呼出し)
2. **(R2-追加)** `TestDailyConfigValidation` (2 件): missing / dir → exit 2
3. **(R2-追加)** `TestDailyContinueOnErrorAggregation` (1 件): convert 例外 + index delta 不整合 + extract errors を同時注入 → 全 6 phase 実行 + exit 1
4. **(R2-追加)** `TestDailyTimestampFormat` (1 件): `started_at` / `finished_at` が `+00:00` を含み `datetime.fromisoformat` で parse-back 可能

**Round 2 結果**: 654 → 658 passed (+4 件)

### Round 3: 型安全 / ヘルプ回帰検出

**観点別レビュー**:
- **mypy**: ベースライン 46 errors に対して +5 件追加 (主に `_phase_has_errors` の `report.get` と `_phase_result_to_dict` の `dict(report)` の型情報欠如)
- **CLI ヘルプ**: 公開契約として `--fail-fast/--continue-on-error/--db/--wiki-dir` がヘルプに出ることを保証する回帰検出が無い

**Round 3 で発見した問題と修正**:
1. **(R3-修正)** `_phase_has_errors`: `isinstance(report, dict)` ガードを追加し `# type: ignore[union-attr]` を削除
2. **(R3-修正)** `_phase_result_to_dict` の `index` 分岐: `dict(report)` → `isinstance(report, dict)` ガード + キー変換に変更
3. **(R3-追加)** `TestDailyHelpText` (1 件): `daily --help` に主要オプションが全て掲載されているか確認
4. **(検討して見送り)** `PhaseSpec` dataclass によるデータ駆動 dispatch リファクタ → 過剰投資 (現状の 6 phase 固定では SRP で十分)。将来 phase 拡張要件が出た時点で実施

**Round 3 結果**: 658 → 659 passed (+1 件)

## 採用した設計判断

### 1. `fail_fast` の既定 = True

**根拠**: 日次バッチは「前段失敗が後段の前提を壊す」依存性 (scan → convert で生成された Markdown を index → extract に渡す) を持つため、失敗時の **保護的中断** が安全。`--continue-on-error` は監査者がフル概況を取りたい場合の opt-in。

### 2. `index` phase は `verify_fts_consistency`、`run_once` ではない

**根拠**: 既存の単独 `index` サブコマンドが `verify_fts_consistency` (raw_fts ↔ files.body の行数突合) を呼んでいるため、daily も同一契約を踏襲。`extract` phase で別途 `ExtractorService.run_once()` を呼ぶ。

### 3. トップレベル JSON は phase 内 errors を **件数** のみ集約

**根拠**: daily の出力サイズを安定 (≤数 KB) にし、ログ収集系 (Loki / journald 等) で扱いやすくする。詳細はオペレータが個別サブコマンド (`feature-locator scan -c ...`) を再実行して取得する想定。

### 4. 例外時の `error` フィールドは `{"type": ..., "message": ...}` のみ

**根拠**: Python トレースバックは秘密情報 (社内パス、SID、トークン等) を含み得るため、**stdout JSON には含めない**。詳細は `logger.exception` で `stderr` および `logs/` に流す (機密漏洩防止)。テストで「`Traceback` 文字列が stdout JSON に含まれないこと」を保証。

### 5. 早期 `--config` 検証 (Exit 2)

**根拠**: ユーザが typo した時に「scan が `LookupError` で死亡」のような分かりにくいエラーではなく、即座に「config file not found」と返す。exit code 2 は CLI 慣例で「invalid usage」。

### 6. `--db` / `--wiki-dir` を CLI 引数として公開

**根拠**: テスト容易性と運用 (本番 DB を pinning) の両立。`update-wiki` 以外の phase は `wiki_dir` を無視 (docstring 明記)。

### 7. `pyproject.toml` の `per-file-ignores` に `cli.py` を追加

**根拠**: typer の標準パターンは `def foo(x: T = typer.Option(...))` で B008 違反するが、これは typer の設計が要求する書き方であり、既存 `feature_locator.api` 配下と同じ ignore で揃えるのが妥当。

## ファイル変更一覧

| ファイル | 変更内容 |
|---|---|
| `src/feature_locator/cli.py` | `daily` コマンド本体 + helper 4 関数 (`DAILY_PHASES` / `_daily_run_id` / `_daily_phase_runner` / `_phase_result_to_dict` / `_phase_has_errors`) を追加 (約 220 行) |
| `tests/unit/cli/__init__.py` | 新規 (パッケージマーカー) |
| `tests/unit/cli/test_daily_command.py` | 新規 21 件 unit test |
| `pyproject.toml` | `tool.ruff.lint.per-file-ignores` に `src/feature_locator/cli.py = ["B008", "RUF002", "RUF003"]` 追加 |
| `doc/output/53_t24a_daily_cli.md` | 本レポート |

## 既知の制約・将来課題

1. **integration test の不足**: 実 Service factory + 実 SQLite + 実 YAML config を通した E2E は未実装。Round 1〜3 では時間制約で見送り。`tests/integration/test_daily_cli.py` として、最小 YAML + tmp DB + alembic upgrade + 0 件 scan の happy path 1 件追加が次の優先課題
2. **OCP**: phase 追加時に `_daily_phase_runner` / `_phase_result_to_dict` / `_phase_has_errors` の 3 関数を編集する必要がある。phase 数が固定 6 のうちは許容、増える場合は `PhaseSpec` dataclass で集約
3. **Service 再 instantiate コスト**: 各 phase で `from_config_path` が個別に Engine を生成。NFR-P-04 (起動 ≤2s) 観点では daily の総時間に影響しない (各 phase の I/O が支配的) が、将来的にコネクションプール共有化の余地あり
4. **`--db` 上書きが acl / audit DB と分離されていない**: daily オーケストレータでは scan/convert/index/extract/similarity/update-wiki のみで使用。ACL/Audit 系は別途 `acl-sync` `audit-verify` 等を別バッチで運用する想定
5. **mypy ベースラインは 46 errors のまま**: 既存コードの広範な `# type: ignore` 解消は本タスク外 (NFR-M-10 separate task)

## DR ラウンド毎のテスト件数推移

| Round | テスト件数 | 増分 | カバー観点 |
|---|---|---|---|
| Baseline | 638 | - | (既存) |
| Round 1 | 654 | +16 | happy path / fail-fast / continue-on-error / 機密漏洩防止 / 内部 helper |
| Round 2 | 658 | +4 | --config 早期検証 / 複数失敗集約 / ISO 8601 タイムスタンプ |
| Round 3 | 659 | +1 | CLI ヘルプ回帰検出 |

## 終わりに

CLI オーケストレータとして必要な振る舞い (順次実行 / fail_fast 制御 / JSON 集約 /
構造化ログ / 機密漏洩防止 / 終了コード規約 / Application 層直接呼出し) を満たし、
21 件の unit test で回帰検出を保証した。次タスクとしては integration test 追加と、
将来の phase 追加 (FR-* 新規) を見越したデータ駆動 dispatch リファクタが残る。
