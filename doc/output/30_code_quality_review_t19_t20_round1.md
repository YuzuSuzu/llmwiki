# T19 + T20 DR Round 1

- レビュー日: 2026-05-15
- レビュー担当: code-quality-reviewer (DR Round 1)
- 対象コミット: ebb904c (T18+T19 完了時点)
- ベースライン: 569 passed (T17) -> T19 追加後 578 件

---

## サマリ

| 区分 | T19 axe-core 実装 | T20 監査報告書 | 合計 |
|------|:-----------------:|:------------:|:----:|
| Critical | 2 | 1 | **3** |
| Major   | 4 | 0 | **4** |
| Minor   | 3 | 1 | **4** |

- T19 評点: **58 / 100**
- T20 評点: **72 / 100**
- 追加本番昇格ブロッカー (T20 見落とし): **3 件**

---

## Critical 指摘

### C-1: package-lock.json に axe-core が未記録 — CI a11y-axe job は必ず失敗する

- 対象: `package.json` / `package-lock.json` / `.github/workflows/ci.yml`
- 観点: A-1 / A-7
- 問題:
  - `package.json` の devDependencies に axe-core を追加したが `npm install` が未実行
  - `package-lock.json` (lockfileVersion: 3) に axe-core エントリなし (実確認済)
  - `node_modules/axe-core/` ディレクトリが存在しない (実確認済)
  - CI a11y-axe job の `npm ci` は lock ファイルと package.json の差分で失敗
    フォールバック `npm ci || npm install` があるが stale な lock ファイルのマージが継続する
- 影響:
  - T19 が実装した NFR-Q-03 CI ゲートが一度も green になっていない
  - ローカルでも axe_js fixture が pytest.skip() で 9 件全スキップ
  - 28_a11y_compliance_report.md の WCAG 2.1 AA PASS に実行根拠がない
- 推奨修正:
  1. `npm install` を実行して package-lock.json に axe-core を追加しコミット
  2. CI の `npm ci || npm install` を `npm ci` のみに変更 (lock file integrity 保証)
  3. C-1 修正後に CI を 1 回 green にしてから T19 完了とする
### C-2: resultTypes 指定で passes/inapplicable が常に空 — AxeReport 型定義と実挙動が矛盾

- 対象: `tests/a11y/helpers.py:129-145`
- 観点: A-1 / A-2
- 問題:
  options["resultTypes"] = ["violations", "incomplete"] と指定しているため
  axe.run は passes と inapplicable を空配列で返す (axe-core 仕様通り)。
  しかし JS 側は passes/inapplicable を返そうとし、AxeReport dataclass も
  passes/inapplicable フィールドを保持する。コメントも全 4 カテゴリを記載。
  テスト合否判定 (violations のみ参照) は正常だが AxeReport.passes は常に 0 件。
  型定義・コメント・実挙動の 3 者不整合により保守リスクが高い。
- 推奨修正:
  - A案: resultTypes に passes/inapplicable を追加してフルデータを取得
  - B案: AxeReport から passes/inapplicable フィールドを削除しコメントを修正

### C-3 (T20): 監査担当の独立性が未開示 — 利益相反が報告書に記載されていない

- 対象: `doc/output/29_audit_review_t20.md` 監査担当承認サイン
- 観点: B-5
- 問題:
  T20 監査担当 (security-engineer サブエージェント) は T14〜T18 実装指摘も担当しており
  自分が指摘した問題を自分が監査する利益相反が成立。
  AUD-C-1 (TOTP DPAPI 未結線) は T16 設計関与者が未実装と指摘しており
  設計段階の見落とし責任と監査責任が同一主体に帰属する。
  監査報告書は利益相反を開示せず独立した第三者レビューのように記載。
- 影響:
  - AUD-C-1 の期限「T21 中に着手推奨」が甘くなっている可能性 (NFR-S-23 は T16 当初要件でビハインド)
  - SOC 2 / ISMS の監査者独立性要件に反する
  - 外部監査・顧客向け証跡として提示不可
- 推奨修正:
  1. 報告書冒頭に T16 実装関与者による代理監査であり独立性の制約があると明記
  2. AUD-C-1〜3 の是正確認監査 (T22 前) を独立レビュアーが実施することを本番昇格条件に追加
---

## Major 指摘

### M-1: HTMX swap 後に axe.run() を再実行するテストが存在しない

- 対象: `tests/a11y/test_search_a11y.py` / `tests/a11y/test_ask_a11y.py`
- 観点: A-3
- 問題:
  /search と /ask は HTMX hx-get/hx-post + hx-swap で動的 DOM 更新する。
  現在のテストは page.goto() + wait_for_load_state("networkidle") で静的 DOM のみスキャン。
  HTMX swap 完了後の DOM (検索結果カード・LLM 回答パネル・aria-live 更新後) が対象外。
  swap 後の aria-label 欠落・duplicate-id・heading-order 崩れが検出範囲外になる。
- 推奨修正:
  page.wait_for_function で HTMX swap 完了を待機した後に run_axe() を再実行するステップを追加。

### M-2: focus trap / キーボードナビゲーション / aria-live 専用テストがゼロ

- 対象: `tests/a11y/` 全体
- 観点: A-4
- 問題:
  9 テストすべてが静的 DOM axe.run() のみ。axe-core は DOM 解析ベースのため
  実際のキーボード操作合否を検出できない。以下が未テスト:
  - step-up MFA モーダル (role=dialog) の focus trap
  - Skip link の動作 (#main-content へのフォーカス移動)
  - aria-live="polite" アナウンスの HTMX swap 後内容変化
- 推奨修正:
  Playwright keyboard API で最低限モーダルの focus trap をテストする。

### M-3: テスト失敗時の診断 artifact が実質生成されない

- 対象: `tests/a11y/conftest.py` / `tests/a11y/helpers.py` / `.github/workflows/ci.yml:179-181`
- 観点: A-5
- 問題:
  CI upload-artifact は test-results/ と tests/a11y/_artifacts/ を対象とするが
  これらを作成・violations JSON を書き出すコードが a11y テスト内に存在しない。
  失敗時は pretty(max_items=10) で切り詰めた pytest stdout のみ。
- 推奨修正:
  assert_no_blocking_violations 失敗時に _artifacts/<test_name>_violations.json を書き出す。

### M-4: a11y_server fixture が function スコープのため 9 回 DB+Uvicorn を起動する

- 対象: `tests/a11y/conftest.py:145-192`
- 観点: A-6
- 問題:
  scope 未指定 = function スコープ。9 テスト x (Alembic migrate + seed + Uvicorn 起動 + /health ポーリング)。
  playwright_browser は session スコープなのに a11y_server が function スコープで起動コストが 9 倍。
- 推奨修正:
  a11y_server を scope="session" に変更し tmp_path を tmp_path_factory.mktemp("a11y") で代替。
---

## Minor 指摘

### Mi-1: conftest.py の login_as に JS injection リスク (テストコードのみ)

- 対象: `tests/a11y/conftest.py:216-218`
- 問題: next_path を JS 文字列リテラルに f-string で直接埋め込み。二重引用符で JS エラーが発生する。本番影響なし。
- 推奨修正: page.locator('input[name="next"]').fill(next_path) を使用。

### Mi-2: pages/folder.html.j2 / pages/impact.html.j2 が a11y テスト対象外

- 対象: `tests/a11y/` (未カバーページ)
- 問題: 28_a11y_compliance_report.md で PASS と記載されているが対応する axe テストが存在しない。
  impact.html.j2 は details/summary を使用しており axe による button-name 検証が必要。
- 推奨修正: test_folder_impact_a11y.py を追加する。

### Mi-3: axe_js fixture の FileNotFoundError pytest.skip() が session scope で不安定

- 対象: `tests/a11y/conftest.py:57-61`
- 問題: scope=session fixture 内の pytest.skip() が pytest バージョンによって ERROR in setup と記録される場合あり。C-1 修正後に自動解消する。

### Mi-4 (T20): Hold すべきか Pass with conditions かの判定根拠が未明示

- 対象: `doc/output/29_audit_review_t20.md` エグゼクティブ・サマリ
- 問題: AUD-C-1 は本番で admin TOTP クローンが即座に可能。Critical 未是正 = Hold が監査標準だが
  PoC 期で本番 AD 非接続という前提が報告書に明記されておらず Pass with conditions の根拠が不明確。
- 推奨修正: 本 PoC 環境は本番 AD 非接続・限定ユーザと明示し本番 AD 接続後は AUD-C-1 未是正での運用禁止を追記。

---

## Round 2 までに必ず対応すべき項目

| 優先 | ID  | 内容 | 種別 |
|:----:|-----|------|------|
| 1 | C-1 | npm install 実行 + package-lock.json 更新コミット | BLOCKER |
| 2 | C-2 | resultTypes と AxeReport フィールドの整合修正 | BLOCKER |
| 3 | C-3 | 監査報告書の利益相反開示 + T22 前の独立再監査を本番昇格条件追加 | BLOCKER |
| 4 | M-1 | HTMX swap 後の axe.run() 追加 (/search, /ask) | HIGH |
| 5 | M-2 | focus trap / skip-link / aria-live 専用テスト追加 | HIGH |
| 6 | M-3 | 失敗時 violations JSON artifact 保存実装 | HIGH |
| 7 | M-4 | a11y_server を session スコープに変更 | MEDIUM |
---

## Pass している良い実装 / 報告

- CSP 制約下の axe 注入: page.add_script_tag(content=axe_js) で inline 注入し script-src self を維持。CDN 依存ゼロを担保。
- WCAG_AA_TAGS 定数: WCAG 2.1 AA の 4 タグを網羅し list() 変換で axe.run に正しく渡している。
- playwright_browser の session スコープ: Chromium 起動を 1 回に集約し効率的。
- _UvicornThread の daemon=True: pytest 異常終了時もポートを解放できる設計。
- axe_script_path の FileNotFoundError: npm ci 未実行を明確なエラーで伝え skip 戦略と連携。
- T20 AUD-C-1 to C-3 の事実確認: UserAdminService.add_user が TotpSecretStorage を呼ばないことをコードから正確に確認。是正要求の具体性が高い。
- T20 AUD-MA-2 Traceback masking 指摘: record.exc_info 経路への masking 漏れは T20 新規発見として妥当。
- T20 後続監査の 3 段階チェックポイント: T21 / T22 / T22+30日 構造は現実的なマイルストーン設計。

---

## 追加検出した本番昇格ブロッカー (T20 が見落とした項目)

### BLK-1: feature_acls テーブルへの積集合派生 populate バッチ (FR-17) が未実装

- 根拠:
  `src/feature_locator/db/raw/acl_repo.py` に feature_acls への INSERT 関数が存在しない (grep 確認)。
  `src/feature_locator/scanner/` にも feature_acls populate 処理がない。
  `application/acl_service.py::get_visible_feature_ids` の第 1 経路 (feature_acls 直接参照) は
  空テーブルのため常にフォールバック (visible_file_ids -> feature_mentions JOIN) が動作する。
- 影響: 本番 AD 接続・大規模ファイルセットでフォールバック O(N) JOIN が NFR-P-01 (600ms SLA) を超過するリスク。
  T20 は T21 ロードテストを本番昇格条件に含めているが feature_acls 未 populate を明示的にブロッカーとしていない。
- 推奨: T21 着手前に populate バッチの実装有無を明確にし、空テーブルのまま本番昇格しない条件を追加する。

### BLK-2: DPAPI 鍵失効リハーサル (ADR-012) が本番昇格条件から漏れている

- 根拠:
  T20 後続監査に DPAPI 鍵失効シナリオの restore リハーサルが記載されているが
  本番昇格条件 (1〜6) に含まれていない。
  AUD-C-1 是正後は DPAPI 暗号化 TOTP secret が DB に格納されるため
  鍵失効時に admin 全員の TOTP secret が読み出し不能になるシナリオが追加で発生する。
- 推奨: 本番昇格条件 #4 に AUD-C-1 修正後の DPAPI 鍵失効 + TOTP 再登録フロー机上演習 1 回完了を追記。

### BLK-3: package-lock.json に axe-core 未記録 = NFR-Q-03 CI ゲートが一度も green になっていない

- 根拠: C-1 と同一。
  T20 は NFR-Q-03 を Pass と判定したが axe テストが CI で一度も実行されていないため根拠がない。
- 推奨: T20 の NFR-Q-03 判定を Hold (CI 未稼働) に修正し、C-1 修正後の CI green を本番昇格条件に追加する。
---

## 評点根拠

### T19 評点: 58 / 100

| 観点 | 評価 | 理由 |
|------|:----:|------|
| A-1 CSP inline 注入設計 | +良 | script-src self を維持する正しい設計 |
| A-1/A-7 lock ファイル未更新 (C-1) | -20 | CI gate 完全不機能、NFR-Q-03 実質未稼働 |
| A-2 WCAG 網羅性 (Mi-2) | -5 | folder/impact ページ未カバー |
| A-3 HTMX 後 axe 未実装 (M-1) | -8 | 動的 DOM の a11y 品質が未保証 |
| A-4 focus trap 未テスト (M-2) | -5 | キーボードナビの合否保証なし |
| A-5 artifact 未生成 (M-3) | -3 | CI 失敗時デバッグ情報欠落 |
| A-6 function scope 非効率 (M-4) | -2 | CI 実行時間肥大化 |
| A-7 passes フィールド矛盾 (C-2) | -4 | 型定義と実挙動の乖離 |
| 残余 (基本構造・session scope 等) | +良 | 概ね適切な設計 |

### T20 評点: 72 / 100

| 観点 | 評価 | 理由 |
|------|:----:|------|
| B-1 AUD-C 事実確認の正確性 | +良 | コード実態と要件乖離を正確に記述 |
| B-2/3 トレーサビリティ | +良 | FR/NFR/AC マトリックスは概ね網羅的 |
| B-6 Major/Minor の妥当性 | +良 | AUD-MA-2, AUD-MI-5 は適切な新規発見 |
| B-7 引き継ぎ事項構造 | +良 | 3 段階チェックポイントは現実的 |
| B-5 独立性未開示 (C-3) | -10 | 利益相反の非開示は監査信頼性を損なう |
| B-4 Hold 根拠未明示 (Mi-4) | -5 | PoC 前提が暗黙的すぎる |
| BLK-3 NFR-Q-03 CI 未稼働で PASS 判定 | -7 | 実行根拠のない PASS 判定 |
| BLK-1 feature_acls 見落とし | -5 | FR-17 本番ブロッカーの見落とし |
| BLK-2 DPAPI リハーサル条件漏れ | -4 | 本番昇格条件から欠落 |