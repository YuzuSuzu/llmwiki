# T24-K: Handler-side mutation 撤去と並列 race condition の防御

| 項目 | 内容 |
| --- | --- |
| 起票元 | T24-H 総点検レポート P1 #3 |
| 対象ファイル | `src/feature_locator/api/handlers/similarity.py` |
| 影響レベル | Hexagonal 設計違反 + 並列リクエスト race (NFR-S-10 visibility filter 経路) |
| Severity | P1 |
| 作業者 | Claude Code (Python Expert agent) |
| 作業ブランチ | `worktree-agent-af6ef93c852bc582a` |

---

## 1. 背景

`similarity.py:95` (旧コード) は以下の通り `impact_service` (AppContainer
singleton) の internal attribute を毎リクエスト書き換えていた。

```python
# 旧コード (削除済)
impact_service._acl = acl_services.query_service  # type: ignore[attr-defined]
```

問題点:

1. **並列リクエスト race condition**: 同時に来た N 件の `/impact-analysis`
   が同じ singleton `_acl` 属性を書き換える。書込自体は atomic だが、
   別 SID 用の ACL service が書込みされた直後に別 request の
   `_resolve_visible_sync` が走ると、誤った可視性スコープで filter
   が走るリスク。
2. **Hexagonal 違反**: handler は application service の内部状態を
   触ってはならない (DI は AppContainer の責務)。
3. **テスタビリティ**: handler 単体テストでは ACL を差し替えづらく、
   integration test に依存させてしまう。
4. **冗長**: そもそも `api/app.py::_build_container` で
   `impact_service_from_db_path(db_path, acl_query_service=acl_services.query_service)`
   と DI 済み。handler 内 mutation は無意味な上書き。

---

## 2. 変更内容

### 2.1 `src/feature_locator/api/handlers/similarity.py`

- L11-26: 不要となった `get_acl_services` / `AclServices` の import を削除
- L78-101: `impact_analysis` ハンドラから以下を削除
  - 依存 `acl_services: AclServices = Depends(get_acl_services)`
  - mutation `impact_service._acl = acl_services.query_service`
- 代わりに「DI invariant の説明」を docstring に追記し、今後の re-introduction
  を防止 (再発防止コメント)。

### 2.2 `tests/unit/api/test_similarity_handlers.py` (新規)

回帰テスト 2 本を追加。

| テスト名 | 目的 |
| --- | --- |
| `test_impact_analysis_does_not_mutate_acl` | handler 通過後も `impact_service._acl` が DI 値 (test 用 recorder) を維持していることを `is` で検証 |
| `test_impact_analysis_concurrent_requests_no_race` | `asyncio.gather` で 5 つの異なる SID を同時送信。全 200、`_acl` が初期値のまま、全 SID が ACL 解決ループを通過したことを検証 |

`_RecordingAclQueryService` という最小 fake を導入し、`get_visible_file_ids`
の呼出回数 / SID を記録する。handler が `_acl` を別オブジェクトに差し替えると
recorder が呼ばれないため、退行を検出可能。

### 2.3 `src/feature_locator/application/impact_service.py`

**変更なし**。コンストラクタは元から `acl_query_service` を受け入れる
設計だったため、application 層には触らず handler / test だけで完結した。

### 2.4 `src/feature_locator/api/app.py`

**変更なし**。`_build_container` は元から
`impact_service_from_db_path(db_path, acl_query_service=acl_services.query_service)`
で正しく DI していた。今回確認のみで修正不要。

→ 並列タスク M (AppContainer 大改修) との conflict 面積を最小化。

---

## 3. 検証

### 3.1 テスト

```text
PYTHONUTF8=1 .venv/Scripts/python -m pytest tests/ -q
724 passed, 11 skipped in 65.28s
```

- ベースライン 722 passed → +2 (新規回帰テスト)
- skip は環境依存 (pywin32 不在、Playwright 未導入等) で全て事前条件不足。

### 3.2 ruff

```text
PYTHONUTF8=1 .venv/Scripts/python -m ruff check \
  src/feature_locator/api/handlers/similarity.py \
  tests/unit/api/test_similarity_handlers.py
All checks passed!
```

- 全体 60 errors は既存 (pre-existing) であり、本 PR で 0 新規警告。

### 3.3 import-linter

```text
Contracts: 7 kept, 0 broken.
- api.handlers → db.raw 直接 import 禁止 KEPT
- application → db.raw 直接 import 禁止 (R2-M-1) KEPT
- domain は infrastructure / db に依存禁止 (DIP) KEPT
- api 層は db.raw に直接依存しない KEPT
- application は api に依存しない KEPT
- feature_locator パッケージは tests に依存しない (Round 2 C-1) KEPT
- calibration / scripts は tests を import しない (Round 2 C-1) KEPT
```

### 3.4 mypy

新規ファイル + 修正ファイルに対する mypy エラーは 0
(既存 36 errors はファイル系 cast / generic 周辺で本 PR と無関係)。

---

## 4. DR (Deep Review) × 2 サイクル

### Round 1

| 観点 | 指摘 | 対応 |
| --- | --- | --- |
| 並列性 | `asyncio.to_thread(TestClient.get)` で実 threadpool 経由になっているか | TestClient は sync、`to_thread` で OS thread に逃がし FastAPI 内の anyio threadpool 並走を確保。複数 TestClient で cookie jar も独立 |
| invariant 表現 | 「DI 段階 OK、handler 段階 NG」の境界が読み手に伝わるか | fixture コメントに「DI 段階の override を模擬」「handler は絶対書換禁止」と明示追加 |
| 他 handler への波及 | 同 pattern が `feature_projects` / `web.py` 等に潜んでいないか | grep で `impact_service._` を探索 → similarity.py のみだった |
| 不要 import | `get_acl_services` / `AclServices` が依然 import されていないか | 削除済 (ruff F401 を回避) |

### Round 2

| 観点 | 指摘 | 対応 |
| --- | --- | --- |
| type ignore 残骸 | mypy が unused-ignore 警告 | `# type: ignore[attr-defined]` を tests から除去 |
| no-any-return | `resp.json()["csrf_token"]` の型が Any | `str(...)` で明示 cast |
| race の本質検出力 | 同一 recorder を使うと別 ACL を割り当てる race を直接 reproduce できないのでは | 採用した invariant: 「handler 通過後に `_acl is recorder` を維持」は元バグ (handler が `_acl = acl_services.query_service` する) を確実に検出する。直接 reproduce より invariant 検証の方が安定 |
| application 層に enforce すべきか | `_acl` を `__slots__` + property で immutable 化 | 並列タスク J が `application/acl_service.py` を touch するため衝突回避。本 PR では handler 側だけに絞り、application 側の hardening は別 PR 候補に残す |

---

## 5. ロールバック手順

```bash
git revert <commit-hash>
```

revert で `impact_service._acl = acl_services.query_service` が復活するが、
DI 経路は `_build_container` 側で正しく注入されているため、視覚的差分以外の
動作変化はない。テスト 724 passed は維持される。

---

## 6. 残課題 (out of scope)

- `ImpactAnalysisService._acl` を `__slots__` + `@property` でコンストラクタ
  以後 immutable 化 → 並列タスク J/L 完了後の clean-up 候補。
- `acl_service.py` / `hardening_service.py` 等にも同様の handler-mutation
  pattern がないか定期 audit (現状 grep で 0)。
