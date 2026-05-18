# Issue T24-W: config 配置場所に依存した DB パス二重化バグ

**作成日**: 2026-05-18
**重大度**: P1 (機能停止級、UI ログイン不能)
**Status**: 修正完了 (commit pending)
**Reporter**: jingu (実利用中に発見)
**関連**: T24-H 監査レポート未検出項目 (P2 #?)

## 1. 概要

`feature-locator serve --config <path>` で `--db` を明示せずに起動すると、
config の配置場所によって DB パスが二重化され、空の DB が新規作成される
バグ。結果として `users` テーブルが無い空 DB を参照し、全てのログインが
500 Internal Server Error (`sqlite3.OperationalError: no such table: users`)
で失敗する。

## 2. 再現手順

1. `state/config.yaml` を作成 (= プロジェクトルート以外の場所に config を置く)
2. `feature-locator db-upgrade` で `state/index.db` を作成 (正常)
3. `feature-locator user-add jingu --admin ...` でユーザ作成 (正常、`state/index.db` に書き込まれる)
4. `feature-locator serve --config state/config.yaml --port 8443` で起動
5. **bug**: サーバが `state/state/index.db` (二重) を新規作成し、users テーブル無しで動く
6. `POST /login` → 500 Internal Server Error

## 3. 観測ログ抜粋

```
{"level": "INFO", "logger": "feature_locator.db.connection",
 "message": "created parent directory", "dir": "C:\\work\\llmwiki\\state\\state"}
...
INFO:     127.0.0.1:52810 - "POST /login HTTP/1.1" 500 Internal Server Error
sqlite3.OperationalError: no such table: users
```

## 4. 根本原因

`src/feature_locator/api/app.py:244-248`:

```python
resolved_db = db_path or (
    config.config_path.parent.as_posix() + "/state/index.db"
    if config is not None
    else get_default_db_path()
)
```

**問題点**:
- `config.config_path.parent + "/state/index.db"` は「config が プロジェクトルートに
  ある」前提のハードコード推定。
- config を `state/` 配下に置くと parent = `state/` となり、結果として
  `state/state/index.db` が生成される。
- CLI の他コマンド (`scan` / `daily` / `user-add`) は `get_default_db_path()`
  (= cwd 起点 `state/index.db`) を使うため、整合性が崩れて serve だけが空 DB を
  参照する。

## 5. 影響範囲

- `feature-locator serve` で `--db` を省略し、かつ config を非ルートに置いた全ケース
- 開発者がチュートリアルどおりに `state/config.yaml` を使うと必ず遭遇
- T24-E preflight runbook では config 配置場所まで指定していないため、本番でも
  オペレーションミスで発生し得る (P1 評価の根拠)

## 6. 修正方針

### 採用案 (最小差分):

`api/app.py` の `resolved_db` ロジックから「config 起点での自動推定」を削除し、
`get_default_db_path()` フォールバックのみに統一:

```python
resolved_db = db_path or get_default_db_path()
```

### 採用理由:
- **整合性**: CLI 他コマンド (scan / daily / user-add) と同じ解決経路に統一
- **影響範囲最小**: config から DB を推定するユーザは少ない (CLI フローでは --db / env を使う)
- **将来拡張**: 必要なら config.yaml に `db_path` 専用フィールドを追加できる (本 issue では対象外)

### 不採用案:
- config に新 field `db_path` を追加 → スコープ拡大、テスト追加が大きい
- 二重 `state/state` を検出して自動補正 → ハック、別バグの温床

## 7. 検証

### 修正前
```
$ feature-locator serve --config state/config.yaml --port 8443
# → state/state/index.db を新規作成、login 500
```

### 修正後
```
$ feature-locator serve --config state/config.yaml --port 8443
# → state/index.db (cwd 起点) を正しく参照、login 200
$ feature-locator serve --config state/config.yaml --db /custom/db.sqlite --port 8443
# → 明示優先で /custom/db.sqlite を使用
$ FEATURE_LOCATOR_DB_PATH=/env/db.sqlite feature-locator serve --config state/config.yaml
# → 環境変数 /env/db.sqlite を使用
```

## 8. 後続課題

- [ ] `config.yaml` に正式に `db_path` フィールドを追加する設計検討 (将来)
- [ ] T24-E preflight runbook に config 配置場所のベストプラクティス追記
- [ ] CI で「config を非ルートに置いた起動」テストを追加 (回帰防止)

## 9. 関連

- 監査レポート: doc/output/55_t24h_source_audit_report.md
- 起動 runbook: doc/runbooks/preflight_checks.md (T24-E)
