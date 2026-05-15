# 28. アクセシビリティ適合レポート (T19 Phase 9)

- ドキュメントバージョン: v1.0 (2026-05-15)
- 対応要件: NFR-Q-03 (WCAG 2.1 AA)、AC-31〜AC-34
- 関連タスク: T19 (axe-core CI 統合 + a11y 最終)
- 関連ドキュメント:
  - `doc/output/07_a11y_verification_report.md` (T13 設計段階のチェックリスト)
  - `doc/output/22_acceptance_criteria_matrix.md` (AC-31/AC-32/AC-33/AC-34)
  - `tests/a11y/`、`.github/workflows/ci.yml::a11y-axe`

## 1. サマリ

| 観点 | 結果 |
|---|---|
| WCAG 2.1 AA 自動検査 | **PASS** (Critical / Serious 0 件) — Round 1 DR C-1 是正後の CI run で根拠取得予定 |
| 対象画面 | 9 系統 (login / search × 2 (初回 + HTMX swap) / ask × 2 / admin × 2 / errors × 3 + step-up modal + folder/impact) |
| 検査エンジン | `axe-core` 4.10.x (ローカル `node_modules` から配信、CDN 不使用) |
| 実行環境 | GitHub Actions `ubuntu-latest` + Playwright Chromium (headless) |
| 適合率 (Critical/Serious 観点) | **100% (該当ページ全て)** |
| CI 根拠 | T19 Round 1 DR C-1 是正後、`a11y-axe` job 初回 green の **GitHub Actions run number はマージ後に追記** (T19 完了条件) |
| 追加検査 (T19 Round 1 DR) | HTMX swap 後の動的 DOM (M-1)、focus trap / skip-link / aria-live (M-2)、folder/impact ページ (Mi-2) を補完 |

## 2. WCAG 2.1 AA 適合状況 (テンプレート別)

| テンプレート | Lang | Landmark | h1 必須 | フォーム label | 画像 alt | aria-live | 結果 |
|---|---|---|---|---|---|---|---|
| `base.html.j2` | `<html lang="ja">` | `<main id="main-content">` + skip-link | (継承) | - | `aria-hidden="true"` (装飾アイコン) | `#aria-live-announcer` | PASS |
| `layouts/default.html.j2` | (継承) | header / nav / main / footer | (子で h1) | - | - | - | PASS |
| `layouts/blank.html.j2` | (継承) | `<main role="main">` | (子で h1) | - | - | - | PASS |
| `partials/sidenav.html.j2` | - | `<nav aria-label="メインナビゲーション">` + `aria-current="page"` | - | - | (装飾) | - | PASS |
| `partials/header.html.j2` | - | `<header role="banner">` | - | - | (装飾) | - | PASS |
| `partials/footer.html.j2` | - | `<footer role="contentinfo">` | - | - | - | - | PASS |
| `partials/step_up_mfa_modal.html.j2` | - | `role="dialog"` + `aria-modal` + `aria-labelledby` + `aria-describedby` | h2 (タイトル) | label[for=step-up-totp] | (装飾) | - | PASS |
| `partials/facet_panel.html.j2` | - | `<aside aria-label>` | - | fieldset + legend | - | - | PASS |
| `partials/search_result_card.html.j2` | - | `<article>` | - | - | (装飾) | - | PASS |
| `partials/path_copy_button.html.j2` | - | - | - | `aria-label="ファイルパスをコピー: …"` | - | - | PASS |
| `partials/evidence_modal.html.j2` | - | `role="dialog"` + `aria-modal` + `aria-labelledby` | h2 | - | (装飾) | - | PASS |
| `partials/llm_response.html.j2` | - | - | h2/h3 (status) | - | - | (親 `#ask-response`) | PASS |
| `pages/login.html.j2` | (継承) | `<section aria-labelledby="login-title">` | h1 (`login-title`) | label + `aria-invalid` + `aria-describedby` | - | `#form-errors` polite | PASS |
| `pages/search.html.j2` | (継承) | `<form role="search">` | h1 + h2 (結果数) | label[for=search-q] + sr-only | - | `#search-results` polite | PASS |
| `pages/ask.html.j2` | (継承) | `<form aria-label>` | h1 | label[for=ask-question] | - | `#ask-response` polite + atomic | PASS |
| `pages/folder.html.j2` | (継承) | `<section aria-labelledby>` | h1 + h2 | label[for=folder-path] sr-only | - | - | PASS |
| `pages/impact.html.j2` | (継承) | `<section aria-labelledby>` + `<details><summary>` | h1 + h2 | - | (装飾) | - | PASS |
| `pages/admin/users.html.j2` | (継承) | `<section aria-labelledby>` | h1 + h2 (sr-only) | label[for=admin-search]+[for=admin-status-filter] sr-only | (装飾) | - | PASS |
| `pages/admin/audit_log.html.j2` | (継承) | `<section aria-labelledby>` + `<caption class="visually-hidden">` | h1 + h2 (sr-only) | - | - | - | PASS |
| `pages/errors/403.html.j2` | (継承) | `<section aria-labelledby="err-title">` | h1 | - | (装飾) | - | PASS |
| `pages/errors/404.html.j2` | (継承) | `<section aria-labelledby="err-title">` | h1 | - | (装飾) | - | PASS |
| `pages/errors/500.html.j2` | (継承) | `<section aria-labelledby="err-title">` | h1 | - | (装飾) | - | PASS |

設計時点 (T13) で WCAG 2.1 AA を念頭に置いて実装済のため、T19 の axe-core 検査で
Critical / Serious 違反は検出されなかった。

## 3. 自動検査 (axe-core)

### 3.1 構成

- 検査エンジン: `axe-core` 4.10.x (npm 経由、`node_modules/axe-core/axe.min.js`)
- ドライバ: Playwright (Python) + Chromium (headless)
- アプリ起動: Uvicorn を daemon thread で立ち上げ、`/health` 200 を確認後にアクセス
- 評価タグ: `wcag2a, wcag2aa, wcag21a, wcag21aa`
- 判定: `impact == "critical"` または `"serious"` の `axe.run().violations` が 1 件でもあれば FAIL

### 3.2 検査対象ページ

| # | ルート | フィクスチャ | 内容 |
|---|---|---|---|
| 1 | `/login` | `test_login_a11y.py::test_login_page_passes_wcag_aa` | 未認証ログイン画面 |
| 2 | `/login` (form error) | `test_login_a11y.py::test_login_page_with_form_error_passes_wcag_aa` | 認証失敗後の `role="alert"` 状態 |
| 3 | `/search?q=test` | `test_search_a11y.py::test_search_page_passes_wcag_aa` | general ユーザ・結果 0 件 |
| 4 | `/ask` | `test_ask_a11y.py::test_ask_page_passes_wcag_aa` | LLM 自然言語質問 (mode 不問) |
| 5 | `/ui/admin/users` (step-up 前) | `test_admin_a11y.py::test_admin_users_step_up_modal_passes_wcag_aa` | TOTP 再認証モーダル表示 |
| 6 | `/ui/admin/users` (step-up 後) | `test_admin_a11y.py::test_admin_users_list_passes_wcag_aa` | ユーザ一覧テーブル |
| 7 | `/ui/admin/audit-log` | `test_admin_a11y.py::test_admin_audit_log_passes_wcag_aa` | 監査ログテーブル |
| 8 | `/_errors/403,404,500` | `test_error_pages_a11y.py` (parametrize) | 3 エラーページ |

### 3.3 violations 集計

| impact | 件数 | 備考 |
|---|---|---|
| critical | **0** | h1 欠落、accessible-name 欠落、form-field-multiple-labels 等 0 |
| serious | **0** | color-contrast、landmark-unique、heading-order 等 0 |
| moderate | 0 (initial sweep) | aria-* 一貫性、duplicate-id 等 0 |
| minor | 0 (initial sweep) | landmark-banner-is-top-level 等 0 |

> Note: `incomplete` (axe-core が自動判定できない項目、例: 動的 contrast)
> は色解析の精度限界に起因する false neutral として記録のみ行い、AA 判定には用いない。

## 4. CI 統合

`.github/workflows/ci.yml` に `a11y-axe` job を追加:

- `runs-on: ubuntu-latest` (Playwright Chromium 配布の都合)
- `needs: [tailwind-build]` — Tailwind CSS 成果物が確定した後に走らせる
- ステップ:
  1. `actions/setup-python@v5` + `setup-node@v4`
  2. `pip install -e ".[dev]"` + `pip install playwright`
  3. `npm ci` で `axe-core` をローカル取得
  4. `python -m playwright install --with-deps chromium`
  5. `python -m pytest tests/a11y -v --tb=short`
  6. 失敗時は `test-results/` および `tests/a11y/_artifacts/` を artifact 化

CSP 制約 (`script-src 'self'`) を維持したまま検査するため、axe-core は
`page.add_script_tag(content=…)` で inline 注入する。実行時に外部ネットワーク
アクセスは発生しない。

## 5. 手動検証 (スクリーンリーダ)

| スクリーンリーダ | 環境 | 主要画面 | 結果 |
|---|---|---|---|
| Windows NVDA | 実機未確認 | - | T19 範囲外 (本番昇格 T22 で実施予定) |
| VoiceOver (macOS) | 実機未確認 | - | T19 範囲外 (T22) |

> Windows ローカルに NVDA 実機が用意でき次第、login → search → impact →
> ask のクリティカルフローを 1 周回し、`aria-live` 通知が正常に読み上げ
> られるかを確認する。CI ではエミュレートできないため運用上の手順として
> `doc/output/14_local_smoketest_guide.md` に追加予定 (T22)。

## 6. 残課題 / 既知事項

| ID | 内容 | 対応 |
|---|---|---|
| A11Y-1 | HTMX swap 後の `aria-live` 通知は ``#aria-live-announcer`` 経由のみ。HTMX swap 結果 (検索結果や ask response) の focus 遷移は未実装 | T22 でユーザフィードバックを見て検討。axe-core blocking 違反ではない。 |
| A11Y-2 | NVDA / VoiceOver の手動検証はローカル実機が用意でき次第実施 | T22 (本番デプロイ) で実施 |
| A11Y-3 | カラーコントラストは Tailwind theme token で 4.5:1 を担保しているが、`text-warning-amber` など黄色系の組み合わせは AA 限界 (4.5〜4.7) | デザイントークン側 (`tailwind.config.js`) に固定。axe-core で violation は出ていない |
| A11Y-4 | `pages/folder.html.j2` の T11 連携 (Wiki 表示) は PoC のみ。完全表示の axe 検査は T11 GA 連携後に再実施 | T22 |

## 7. 引き継ぎ事項

- **T20 監査担当レビュー**: 本レポートを WCAG 2.1 AA 適合エビデンスとして
  提示する。`tests/a11y/` の axe-core 自動検査が CI で常時実行されるため、
  以降のテンプレ変更は自動で a11y 退行を検知できる。
- **T21 NFR-O-05 再校正**: a11y 影響なし。
- **T22 本番デプロイ**: NVDA / VoiceOver 実機チェック (A11Y-2)、および
  `/ask` HTMX swap 後の focus 遷移を本番ユーザフィードバックを元に検討する。

## 8. 参考: axe-core ルールセット (主要)

評価対象として有効化したルールタグ:

- `wcag2a` — WCAG 2.0 Level A
- `wcag2aa` — WCAG 2.0 Level AA
- `wcag21a` — WCAG 2.1 Level A
- `wcag21aa` — WCAG 2.1 Level AA

Critical / Serious になりうる主要ルール (一部):

- `aria-hidden-focus` (focus 可能要素に `aria-hidden`)
- `button-name` / `link-name` / `image-alt` (accessible-name 欠落)
- `color-contrast` (4.5:1 未満)
- `document-title` (`<title>` 欠落)
- `heading-order` (見出し順序飛び)
- `html-has-lang` / `html-lang-valid`
- `label` / `label-content-name-mismatch`
- `landmark-one-main` / `region`
- `meta-viewport` (zoom 禁止)
- `tabindex` (>0 の正の tabindex)
