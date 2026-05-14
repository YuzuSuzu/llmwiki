# Jinja2 テンプレート化計画書: Feature Locator UI

| 項目 | 内容 |
|---|---|
| バージョン | 0.1 (Draft) |
| 作成日 | 2026-05-14 |
| 出典 | Stitch 出力 HTML 5 画面 (`doc/output/desgin/*.html`) + 02_functional_design.md v0.3 §6 + 03_api_design.md v0.3 §3 + 04_architecture.md v0.3 §6 |
| ステータス | 計画文書（実装着手前）。実テンプレート (`*.html.j2`) は本書スコープ外、PoC 実装フェーズで生成する |
| 想定読者 | 実装エージェント / フロントエンド担当 / レビュア |

---

## 0. 目次

1. 計画の目的とスコープ
2. 全体方針
3. ディレクトリ構造
4. テンプレート継承パターン
5. コンポーネント分割マッピング
6. データ整合性 (API レスポンス ↔ テンプレート変数)
7. HTMX 統合方針
8. ACL 整合性のテンプレート責務
9. アクセシビリティ要件のテンプレート反映
10. 国際化 (i18n)
11. ビルドとデプロイ
12. 実装工数見積（画面別）
13. リスクと緩和策
14. 次フェーズへの引き継ぎ
15. 付録 A: Tailwind design tokens（Stitch 抽出）
16. 付録 B: テンプレート命名規約

---

## 1. 計画の目的とスコープ

### 1.1 目的

- Stitch が生成した 5 画面 HTML を、FastAPI + Jinja2 構成で運用可能な状態にテンプレート化するための **方針 + 構造設計** を明文化する
- 本書では **実コードを生成しない**。Jinja2 構文の抜粋 (illustrative) のみを含み、実テンプレート (`*.html.j2`) は PoC 実装フェーズで本書に従って生成する
- 04_architecture.md §6 で定義された UI レイヤ (① Presentation = Jinja2 テンプレート + 静的アセット) の内部構造を確定する

### 1.2 スコープ（対象 5 画面）

| # | 画面名 | Stitch HTML | 主担当 API |
|---|---|---|---|
| 1 | ログイン | `desgin/ログイン画面.html` | `POST /auth/login`, `POST /auth/totp` |
| 2 | 検索結果 | `desgin/検索結果.html` | `GET /search-feature` |
| 3 | 影響範囲調査 | `desgin/影響範囲調査.html` | `GET /impact-analysis`, `GET /feature-projects` |
| 4 | フォルダ詳細 | `desgin/フォルダ詳細.html` | `GET /folder-profile` |
| 5 | 管理者ユーザ管理 | `desgin/管理者ユーザ管理.html` | `GET /admin/users`, `POST /auth/step-up` |

### 1.3 非スコープ

- バックエンド API ハンドラの実装 (03_api_design.md がカバー)
- 認可ロジック (`PermissionService` / `StepUpService`、02_functional_design.md §2.4.1 がカバー)
- ファイル詳細画面、Wiki 表示画面、`/ask` 画面 (PoC 範囲外、将来追加)
- Storybook 等の独立コンポーネント開発環境（PoC では不要）

---

## 2. 全体方針

### 2.1 採用技術

| 技術 | 役割 | バージョン目安 | 根拠 |
|---|---|---|---|
| FastAPI | HTTP サーバ / ルーティング | 0.110+ | 04_architecture.md §4 で確定 |
| Jinja2 | サーバサイドテンプレート | 3.1+ | 同上 |
| HTMX | 部分更新 / fetch ベース UI | 1.9+ | Stitch HTML が一部 form/button で fetch 前提のため |
| Tailwind CSS | デザイントークン適用 | 3.4+ (CDN → 本番でビルド) | Stitch HTML が Tailwind ベース |
| Material Symbols Outlined | アイコン | Web font | Stitch HTML が採用 |
| Inter / JetBrains Mono | フォント | Google Fonts | Stitch HTML 指定 |
| Babel + Jinja2 i18n ext. | 国際化 | Babel 2.14+ | NFR-M-* (将来 en/ja) |

**選定理由**: 04_architecture.md §6 でレイヤ ① が「Jinja2 テンプレート + 静的アセット」と確定済、SPA 化（React/Vue）は非ゴール（§1.4）。

### 2.2 テンプレート継承戦略

3 層継承を採用:

```
base.html.j2                          # HTML 骨格、head、design tokens、共通 JS
   ├── layouts/public.html.j2         # 未認証画面（ログイン専用）
   └── layouts/authenticated.html.j2  # 認証済画面（ヘッダ + サイドバー + メイン + フッタ）
         ├── pages/search.html.j2
         ├── pages/impact_analysis.html.j2
         ├── pages/folder_detail.html.j2
         └── pages/admin/users.html.j2
```

- `base.html.j2` が `{% block head %}` / `{% block body %}` を提供
- `layouts/*.html.j2` が大枠レイアウトを確定し `{% block main %}` を提供
- `pages/*.html.j2` が `{% block main %}` を override

### 2.3 コンポーネント分離

2 種類の再利用機構を併用:

- **部分テンプレート** (`_partials/`): 引数が多い / DOM 構造が複雑 / 独立 ID 空間 を持つもの (例: モーダル、サイドバー)
- **マクロ** (`macros/`): 引数が少なく頻繁に呼ばれる小要素 (例: archived バッジ、score bar、aria-label 付きアイコン)

判断基準: **3 つ以上の `<element>` を持つなら部分テンプレート、それ未満ならマクロ**。

### 2.4 静的アセット配信

| 段階 | CSS | JS | 配信方法 |
|---|---|---|---|
| PoC | Tailwind CDN (`cdn.tailwindcss.com`) | HTMX CDN + インライン JS | FastAPI `StaticFiles` で `/static/` |
| 本番 | PostCSS ビルド (`static/css/app.css`) | HTMX + path_copy.js + focus_trap.js (バンドル) | 同左、`Cache-Control: max-age=31536000, immutable` |

**理由**: LAN 内デプロイのため CDN 不可。本番昇格時に Tailwind を JIT ビルドして固定ファイルへ。

### 2.5 HTMX 統合

| 用途 | HTMX 属性 | 対象画面 |
|---|---|---|
| ファセット絞り込み再検索 | `hx-get` + `hx-target="#search-results"` + `hx-push-url="true"` | 検索結果 |
| variants 折りたたみ展開 | `hx-get="/file-variants?file_id=..."` + `hx-swap="outerHTML"` | 検索結果 |
| 影響範囲調査アコーディオン | `hx-get` + `hx-target` (lazy load) | 影響範囲調査 |
| step-up MFA モーダル表示 | `hx-get="/admin/_partials/step_up_modal"` + `hx-target="body"` + `hx-swap="beforeend"` | 管理者ユーザ管理 |
| ユーザ管理ページング | `hx-get="/admin/users?cursor=..."` + `hx-target="#users-table"` | 管理者ユーザ管理 |
| パスコピー | HTMX 不使用 (クライアント JS のみ、`navigator.clipboard.writeText`) | 全画面 |

### 2.6 国際化 (i18n)

- Babel + Jinja2 i18n extension を採用
- PoC スコープ: **ja のみ**。en 翻訳カタログ (`messages.po`) のキー定義のみ整備し、翻訳は未着手で良い
- Stitch HTML が ja/en 混在 (例: "サインイン (Sign in)") のため、現状の併記表記をそのまま `_("サインイン (Sign in)")` でラップし、後で分割する
- **i18n 対象外**: 機能名、ファイルパス、ユーザ ID、SID、Feature ID 等の動的データ

---

## 3. ディレクトリ構造

PoC 実装フェーズで生成する想定の構造（**本書では Write しない**）:

```
src/feature_locator/
├── templates/
│   ├── base.html.j2                       # HTML ベース骨格 (head/body/design tokens/共通 JS)
│   ├── layouts/
│   │   ├── public.html.j2                 # 未認証画面用 (ログイン専用)
│   │   └── authenticated.html.j2          # 認証済画面用 (header + sidebar + main + footer)
│   ├── pages/
│   │   ├── login.html.j2                  # 画面 1
│   │   ├── search.html.j2                 # 画面 2
│   │   ├── impact_analysis.html.j2        # 画面 3
│   │   ├── folder_detail.html.j2          # 画面 4
│   │   └── admin/
│   │       └── users.html.j2              # 画面 5
│   ├── _partials/
│   │   ├── _header.html.j2                # トップアプリバー
│   │   ├── _sidebar.html.j2               # サイドナビ (4 リンク: Search/Impact/Folders/Admin)
│   │   ├── _footer.html.j2                # フッタ (version + System Status + リンク 2 本)
│   │   ├── _facet_filters.html.j2         # ファセット (Project/Period/Category + archived toggle)
│   │   ├── _filter_chip_bar.html.j2       # アクティブフィルタ chip 表示
│   │   ├── _search_result_card.html.j2    # 結果カード (1 件、score/path/variants 含む)
│   │   ├── _variants_list.html.j2         # variants 折りたたみ
│   │   ├── _impact_accordion_section.html.j2  # 影響範囲調査の各セクション (1 つ分)
│   │   ├── _kpi_tile.html.j2              # KPI タイル (影響範囲調査)
│   │   ├── _folder_profile_card.html.j2   # フォルダプロファイル (col 1)
│   │   ├── _representative_files.html.j2  # 代表ファイル (col 2)
│   │   ├── _included_features.html.j2     # 含まれる機能 (col 3, chips)
│   │   ├── _users_table.html.j2           # 管理者ユーザテーブル本体
│   │   ├── _user_row.html.j2              # ユーザ 1 行 (status/TOTP/actions)
│   │   ├── _step_up_mfa_modal.html.j2     # step-up MFA モーダル (FR-34)
│   │   ├── _evidence_modal.html.j2        # EvidenceModal (検索結果から呼出)
│   │   ├── _path_copy_modal.html.j2       # パスコピー 3 形式モーダル (AC-30)
│   │   ├── _error_403.html.j2             # 統一 403 エラーページ
│   │   ├── _error_404.html.j2             # 統一 404 エラーページ
│   │   ├── _error_500.html.j2             # 統一 500 エラーページ
│   │   └── _flash_messages.html.j2        # 一時通知 (aria-live="polite")
│   └── macros/
│       ├── ui_macros.html.j2              # 共通 UI マクロ
│       └── form_macros.html.j2            # フォーム要素マクロ
└── static/
    ├── css/
    │   └── app.css                        # Tailwind ビルド出力 (本番)
    ├── js/
    │   ├── htmx.min.js                    # HTMX (LAN 配信)
    │   ├── focus_trap.js                  # モーダル focus trap
    │   ├── path_copy.js                   # クリップボード操作 (3 形式)
    │   └── theme_init.js                  # darkMode class 初期化 (FOUC 抑止)
    └── images/
```

---

## 4. テンプレート継承パターン

以下、Jinja2 構文の抜粋は **illustrative only**（実装テンプレートそのものではない）。

### 4.1 `base.html.j2` の骨格

```jinja
{# 抜粋: base.html.j2 (illustrative) #}
<!DOCTYPE html>
<html lang="{{ request.locale or 'ja' }}" class="{{ theme_class | default('light') }}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{% block title %}Feature Locator{% endblock %}</title>
  {# Tailwind: PoC は CDN、本番は app.css #}
  {% if config.env == 'prod' %}
    <link rel="stylesheet" href="{{ url_for('static', path='css/app.css') }}">
  {% else %}
    <script src="https://cdn.tailwindcss.com?plugins=forms,container-queries"></script>
    <script id="tailwind-config">{{ tailwind_config_inline | safe }}</script>
  {% endif %}
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600&family=JetBrains+Mono:wght@400&family=Material+Symbols+Outlined&display=swap">
  {% block head_extra %}{% endblock %}
</head>
<body class="bg-background text-on-surface font-body-default antialiased">
  {% block body %}{% endblock %}
  {# 共通 live region #}
  <div id="flash-region" aria-live="polite" class="sr-only"></div>
  <script src="{{ url_for('static', path='js/htmx.min.js') }}"></script>
  <script src="{{ url_for('static', path='js/path_copy.js') }}"></script>
  <script src="{{ url_for('static', path='js/focus_trap.js') }}"></script>
  {% block scripts %}{% endblock %}
</body>
</html>
```

### 4.2 `layouts/authenticated.html.j2` の骨格

```jinja
{# 抜粋: layouts/authenticated.html.j2 (illustrative) #}
{% extends "base.html.j2" %}
{% block body %}
  {% include "_partials/_header.html.j2" %}
  <div class="flex flex-1 mt-[64px] overflow-hidden">
    {% include "_partials/_sidebar.html.j2" %}
    <main class="flex-1 md:ml-[280px] bg-background overflow-y-auto pb-[64px]">
      {% block main %}{% endblock %}
    </main>
  </div>
  {% include "_partials/_footer.html.j2" %}
  {% block modals %}{% endblock %}
{% endblock %}
```

### 4.3 `pages/search.html.j2` の典型例

```jinja
{# 抜粋: pages/search.html.j2 (illustrative) #}
{% extends "layouts/authenticated.html.j2" %}
{% set current_page = "search" %}
{% block title %}検索結果 - Feature Locator{% endblock %}
{% block main %}
  {% include "_partials/_filter_chip_bar.html.j2" %}
  <div class="max-w-max-content-width mx-auto p-gutter" id="search-results" aria-live="polite">
    <h2 class="font-headline-md text-headline-md">アクセス可能な範囲内で {{ meta.total }} 件</h2>
    {% for result in results %}
      {% include "_partials/_search_result_card.html.j2" %}
    {% endfor %}
    {% if meta.has_more %}
      <button hx-get="/search-feature?cursor={{ meta.next_cursor }}"
              hx-target="#search-results" hx-swap="beforeend">
        さらに表示
      </button>
    {% endif %}
  </div>
{% endblock %}
```

---

## 5. コンポーネント分割マッピング

Stitch HTML の各セクションを Jinja2 部分テンプレート / マクロにどう割り当てるか:

### 5.1 共通コンポーネント

| Stitch HTML 要素 | テンプレート | 引数 (Jinja2 変数) | 使用画面 |
|---|---|---|---|
| `<header>` トップアプリバー | `_partials/_header.html.j2` | `user`, `notification_count`, `env_badge: str` | 2, 3, 4, 5 |
| `<nav>` サイドバー | `_partials/_sidebar.html.j2` | `current_page: str`, `is_admin: bool` | 2, 3, 4, 5 |
| `<footer>` フッタ | `_partials/_footer.html.j2` | `app_version`, `system_status` | 2, 3, 4, 5 |
| アクティブフィルタ chip | `_partials/_filter_chip_bar.html.j2` | `selected_facets: List[Tuple[str, str]]` | 2 |
| ファセット | `_partials/_facet_filters.html.j2` | `facets: Dict[str, List[FacetItem]]`, `selected_facets`, `include_archived: bool` | 2 |
| パスコピーモーダル | `_partials/_path_copy_modal.html.j2` | `path: str`, `formats: List[str]` (3 形式) | 全画面 |
| 一時通知 | `_partials/_flash_messages.html.j2` | `messages: List[Flash]` | 全画面 |
| 403 / 404 / 500 | `_partials/_error_*.html.j2` | (固定文言、`request_id: str`) | エラーハンドラ |

### 5.2 検索結果画面 (画面 2)

| Stitch HTML 要素 | テンプレート | 引数 |
|---|---|---|
| 結果カード 1 件 | `_partials/_search_result_card.html.j2` | `result: SearchResult` (feature_name, path, score, last_modified, archived, variants_count, snippet) |
| variants 折りたたみ | `_partials/_variants_list.html.j2` | `variants: List[FileVariant]`, `file_id: str` |
| score バー / archived バッジ / project chip | `macros/ui_macros.html.j2` | `score_bar(score: float)`, `archived_tag()`, `project_chip(project: str)` |

### 5.3 影響範囲調査画面 (画面 3)

| Stitch HTML 要素 | テンプレート | 引数 |
|---|---|---|
| KPI タイル | `_partials/_kpi_tile.html.j2` | `label: str`, `value: str`, `emphasis: str` |
| アコーディオン 1 セクション | `_partials/_impact_accordion_section.html.j2` | `section_id`, `title`, `kind: Literal['co_occurring','requirements','design','implementation','test','other','archived']`, `items: List[...]`, `open: bool` |
| メタデータ右レール | `_partials/_feature_metadata_card.html.j2` | `feature: FeatureMetadata`, `confidence: float` |

### 5.4 フォルダ詳細画面 (画面 4)

| Stitch HTML 要素 | テンプレート | 引数 |
|---|---|---|
| パンくず | `macros/ui_macros.html.j2::breadcrumb()` | `path_segments: List[Tuple[str, str]]` (label, url) |
| フォルダプロファイル | `_partials/_folder_profile_card.html.j2` | `folder: FolderProfile` |
| 代表ファイル | `_partials/_representative_files.html.j2` | `files: List[RepresentativeFile]` |
| 含まれる機能 chips | `_partials/_included_features.html.j2` | `features: List[FeatureChip]` |
| 全ファイルテーブル | `_partials/_folder_files_table.html.j2` | `files: List[FileRow]`, `pagination: Pagination` |

### 5.5 管理者ユーザ管理画面 (画面 5)

| Stitch HTML 要素 | テンプレート | 引数 |
|---|---|---|
| ユーザテーブル | `_partials/_users_table.html.j2` | `users: List[User]`, `pagination`, `filters` |
| ユーザ 1 行 | `_partials/_user_row.html.j2` | `user: User` (id, display_name, sid, status, totp_enabled, last_login) |
| step-up MFA モーダル | `_partials/_step_up_mfa_modal.html.j2` | `action_name: str`, `target_user_id: str`, `csrf_token: str`, `remaining_attempts: int | None` |

### 5.6 共通マクロ一覧 (`macros/ui_macros.html.j2`)

| マクロ | 用途 | 引数 |
|---|---|---|
| `archived_tag()` | archived バッジ | (なし) |
| `score_bar(score, max=1.0)` | 0.0-1.0 のスコア表示 | `score: float`, `max: float` |
| `project_chip(project)` | プロジェクト chip | `project: str` |
| `feature_link(feature)` | 機能名リンク (highlight 付き) | `feature: dict`, `highlight: str | None` |
| `icon(name, size=20, filled=False)` | Material Symbols アイコン (aria-hidden) | `name: str`, `size: int`, `filled: bool` |
| `breadcrumb(segments)` | パンくず | `segments: List[Tuple[str, str]]` |
| `acl_scope_note()` | "Counts reflect accessible scope" 注記 | (なし) |
| `copy_path_button(path, formats)` | パスコピーボタン (3 形式モーダル起動) | `path: str`, `formats: List[str]` |
| `pagination(meta, base_url)` | cursor ページング UI | `meta: PaginationMeta`, `base_url: str` |
| `status_dot(status)` | ユーザステータス色付きドット | `status: Literal['active','disabled','locked']` |

### 5.7 共通マクロ一覧 (`macros/form_macros.html.j2`)

| マクロ | 用途 | 引数 |
|---|---|---|
| `text_input(name, label, ...)` | テキスト入力 + label + aria | `name`, `label`, `value`, `required`, `autocomplete`, `error` |
| `password_input(name, label, ...)` | パスワード入力 + visibility toggle | 同上 |
| `totp_input(name)` | TOTP 6 桁入力 (monospace + inputmode=numeric) | `name`, `error` |
| `checkbox(name, label, checked, count)` | ファセット用 checkbox + 件数表示 | 同上 |
| `radio_group(name, options)` | Period ラジオ群 | `name`, `options: List[Tuple[str, str]]`, `selected` |
| `toggle(name, label, checked)` | archived toggle | `name`, `label`, `checked` |
| `csrf_field()` | hidden CSRF token | (なし、コンテキストから取得) |

---

## 6. データ整合性 (API レスポンス ↔ テンプレート変数)

各画面で必要な API レスポンスとテンプレート変数のマッピング。レスポンス形状の詳細は 03_api_design.md §3 を正とする。

### 6.1 全体

すべてのテンプレートは以下の context 変数を共通で受け取る:

| 変数 | 型 | 由来 | 用途 |
|---|---|---|---|
| `request` | `Request` | FastAPI | URL 生成、ロケール、CSRF |
| `current_user` | `User \| None` | `SessionMiddleware` | ヘッダ表示、is_admin 判定 |
| `csrf_token` | `str` | `CSRFMiddleware` | POST フォーム埋込 |
| `app_version` | `str` | 設定 | フッタ表示 |
| `flash_messages` | `List[Flash]` | セッション | live region 通知 |
| `env_badge` | `str` | 設定 | "INTERNAL - LAN ONLY" 表示 |

### 6.2 画面別マッピング

| 画面 | API エンドポイント | テンプレート変数 | レスポンス形状 (03_api_design.md §) |
|---|---|---|---|
| ログイン | `POST /auth/login` (form post) | `error: str \| None`, `locked_until: int \| None` | §3.2 |
| ログイン (TOTP 段階) | `POST /auth/totp` | `remaining_attempts: int`, `locked_until: int \| None` | §3.3 |
| 検索結果 | `GET /search-feature` | `results: List[SearchResult]`, `facets: Dict`, `meta`, `selected_facets`, `query: str` | §3.6 |
| 影響範囲調査 | `GET /impact-analysis` | `feature: FeatureMetadata`, `co_occurring: List[...]`, `categorized: Dict[str, List[...]]`, `archived_count: int`, `kpis: Dict` | §3.8 |
| 影響範囲調査 (右レール) | `GET /feature-projects` | `projects: List[Project]`, `confidence: float` | §3.9 |
| フォルダ詳細 | `GET /folder-profile` | `folder: FolderProfile`, `representative_files: List[...]`, `included_features: List[...]`, `all_files: List[FileRow]`, `meta` | §3.10 |
| 管理者ユーザ管理 | `GET /admin/users` | `users: List[User]`, `pagination: PaginationMeta`, `filters: Dict` | §3.x (admin block) |
| step-up MFA | `POST /auth/step-up` | `action_name`, `target_user_id`, `remaining_attempts` | §3.5 |

### 6.3 共通レスポンス形状

03_api_design.md §2.3 の共通エンベロープ `{data: {...}, meta: {...}}` を、テンプレート context には **`data` を展開した形** で渡す（テンプレート側で `data.results` ではなく `results` で参照）。これは表示テンプレート側の見通しを優先する判断で、エンベロープ自体は API ハンドラの責務。

```python
# 抜粋: API ハンドラ → テンプレート context (illustrative)
return templates.TemplateResponse("pages/search.html.j2", {
    "request": request,
    "results": api_response["data"]["files"],
    "facets": api_response["data"]["facets"],
    "meta": api_response["meta"],
    "selected_facets": selected_facets,
    "query": query,
})
```

### 6.4 ドメイン型のテンプレート参照前提

テンプレート変数の型は 02_functional_design.md §2.8 のドメイン dataclass を前提とする:

- `SearchResult`: `file_id`, `feature_name`, `feature_id`, `path`, `score`, `last_modified`, `archived: bool`, `variants_count: int`, `snippet_html: str` (highlight 済 mark タグ含む、escape 不要)
- `FolderProfile`: `folder_id`, `path`, `folder_type`, `primary_subject`, `owner_team`, `last_activity`, `total_files`, `size_class`, `category_distribution: Dict[str, int]`
- `FeatureMetadata`: `feature_id`, `name`, `projects: List[str]`, `first_seen`, `last_referenced`, `confidence: float`
- `User` (admin 用): `user_id`, `display_name`, `sid`, `status: Literal['active','disabled','locked']`, `totp_enabled: bool`, `last_login`, `is_admin: bool`

---

## 7. HTMX 統合方針

### 7.1 全体ルール

- **進歩的拡張**: HTMX 無しでも通常リンク / フォームとして機能すること
- **URL 同期**: ファセット変更時は `hx-push-url="true"` でブラウザ履歴を更新
- **ローディング表示**: `hx-indicator` で aria-busy 切替
- **エラーハンドリング**: HTMX レスポンスエラー時は `_partials/_flash_messages.html.j2` をフラグメントで返す
- **CSRF**: POST/PATCH/DELETE には `hx-headers='{"X-CSRF-Token": "{{ csrf_token }}"}'` を自動付与

### 7.2 部分応答エンドポイント (新規追加)

HTMX 部分応答用に、API とは別に `/_partials/` 配下のテンプレートフラグメント返却エンドポイントを追加:

| パス | 返却テンプレート | トリガ |
|---|---|---|
| `GET /_partials/search-results` | `_partials/_search_result_card.html.j2` × N | ファセット変更 / ページング |
| `GET /_partials/file-variants/{file_id}` | `_partials/_variants_list.html.j2` | variants 展開 |
| `GET /_partials/impact-section/{kind}` | `_partials/_impact_accordion_section.html.j2` | アコーディオン lazy load |
| `GET /_partials/users-table` | `_partials/_users_table.html.j2` | フィルタ変更 / ページング |
| `GET /_partials/step-up-modal` | `_partials/_step_up_mfa_modal.html.j2` | 管理操作開始 |

### 7.3 focus 管理

HTMX 部分更新時に focus が失われる問題への対策:

- `htmx:afterSwap` イベントで、`hx-focus` 属性が指定された要素に focus 復帰
- モーダル展開時は `focus_trap.js` で trap を有効化、閉じた際にトリガ要素に focus 復帰
- aria-live region は **永続化** (`base.html.j2` の `#flash-region`) し、部分更新で消えないようにする

---

## 8. ACL 整合性のテンプレート責務

### 8.1 大原則

- テンプレートは **API ハンドラから渡された可視データのみ** を表示する
- 「全件数」「全プロジェクト数」等を **テンプレート内で再計算しない**
- 件数表示は必ず API 側で算出 (`meta.total` 等) して渡された値を使用

### 8.2 ACL Scope 注記の徹底

すべての一覧画面で「Counts reflect accessible scope」注記を表示する。マクロで共通化:

```jinja
{# 抜粋: macros/ui_macros.html.j2::acl_scope_note() (illustrative) #}
{% macro acl_scope_note() %}
  <p class="font-body-sm text-body-sm text-outline mb-4 flex items-center gap-1">
    {{ icon('info', size=16) }}
    {{ _("Counts reflect accessible scope") }}
  </p>
{% endmacro %}
```

呼出箇所:

- 検索結果のファセット件数 (`(18)` 等の括弧書き)
- 検索結果ヘッダ ("アクセス可能な範囲内で 23 件")
- 影響範囲調査の KPI タイル
- フォルダ詳細ヘッダ ("アクセス可能な範囲内 18 ファイル / 6 機能")
- 含まれる機能 chip の件数バッジ

### 8.3 archived の表示一貫性

- archived フラグ表示は `macros/ui_macros.html.j2::archived_tag()` で統一
- archived 要素は `opacity-80` クラスを付与（Stitch HTML の慣習踏襲）
- archived 要素のアクションボタンは `disabled` 化

### 8.4 サイドチャネル防止（テンプレート観点）

- 「該当なし」と「アクセス不可」を **テンプレートで区別表示しない**: 不可視リソースは API で 403 を返すか、最初から含めない
- エラーページ (`_error_403.html.j2`) は **どの原因でも同一文言** とする (`{"error": "access_denied"}` の details を表示しない)

---

## 9. アクセシビリティ要件のテンプレート反映

### 9.1 全体方針 (WCAG 2.1 AA 準拠)

- セマンティック HTML 優先 (`<button>`, `<nav>`, `<main>`, `<aside>`, `<table>`, `<fieldset>`/`<legend>`)
- インタラクション要素は **すべて** focus visible (`focus:ring-2 focus:ring-primary focus:ring-offset-2`)
- `aria-label` 必須要素は `macros/ui_macros.html.j2::icon(name, label=...)` で強制
- カラーコントラスト 4.5:1 以上 (design tokens で担保、付録 A 参照)
- すべてのインタラクションがキーボード操作可能

### 9.2 モーダル

- `role="dialog"` + `aria-modal="true"` + `aria-labelledby` + `aria-describedby`
- focus trap (`focus_trap.js`) で初回 focus は最初のインタラクション要素
- Escape キーで閉じる
- 閉じた際にトリガ要素へ focus 復帰
- 対象テンプレート: `_step_up_mfa_modal.html.j2`, `_evidence_modal.html.j2`, `_path_copy_modal.html.j2`

### 9.3 live region

- `<div id="flash-region" aria-live="polite">` を `base.html.j2` の末尾に固定配置
- HTMX レスポンスの `HX-Trigger: showFlash` ヘッダ経由でメッセージを挿入
- エラーメッセージは `aria-live="assertive"` で別領域に表示

### 9.4 ヘッダ階層

- 各ページに `<h1>` を 1 つだけ配置 (e.g., ログイン画面: "Feature Locator", 検索結果: "アクセス可能な範囲内で N 件")
- セクション見出しは `<h2>` (e.g., "機能メタデータ", "フォルダプロファイル")
- アコーディオン見出しは `<h3>` (e.g., "共起機能")

### 9.5 テーブル

- `<th scope="col">` を必須化（ユーザ管理、フォルダ詳細）
- ソート可能列には `aria-sort="ascending|descending|none"` を付与
- 行選択チェックボックスには `aria-label="Select user {name}"` を付与（Stitch HTML 踏襲）

### 9.6 ファセット

- 各ファセットグループは `<fieldset><legend>` で囲む
- `aria-controls="search-results"` でファセットと結果領域を関連付け（Stitch HTML 踏襲）

### 9.7 検証

- 自動: axe-core / pa11y を CI に組込（次フェーズ）
- 手動: NVDA / VoiceOver で 5 画面のキー操作確認

---

## 10. 国際化 (i18n)

### 10.1 採用構成

- Babel 2.14+ + Jinja2 i18n 拡張 (`jinja2.ext.i18n`)
- 翻訳カタログ: `locales/{ja,en}/LC_MESSAGES/messages.po`
- ロケール検出: `Accept-Language` ヘッダ → セッション保存 (将来) → デフォルト ja

### 10.2 PoC スコープ

- **PoC では ja のみ翻訳**
- en カタログはキー定義のみ整備（自動抽出 `pybabel extract`）、翻訳は後続フェーズ
- 現状の Stitch HTML が併記 ("サインイン (Sign in)") のため、当面は併記をそのまま 1 つのキーとして扱う

### 10.3 ガイドライン

- **i18n 対象**: UI ラベル、ボタンテキスト、注記文言、エラーメッセージ
- **i18n 対象外**: 機能名 / ファイルパス / SID / Feature ID / ユーザ名 / 日付（ロケール別フォーマッタで処理）
- 翻訳キー命名: 短文はそのまま (`{{ _("Sign in") }}`)、長文はキー化 (`{{ _("login.callout") }}`)
- 複数形: `{{ ngettext("1 file", "%(n)d files", n) | format(n=count) }}`

### 10.4 日付フォーマット

- `babel.dates.format_date` を Jinja2 フィルタ化 (`{{ value | format_date(locale=request.locale) }}`)
- 短形式 `yyyy-MM-dd` (Stitch HTML 踏襲) を ja/en 共通で採用 (i18n の例外)

---

## 11. ビルドとデプロイ

### 11.1 Tailwind ビルド

| 段階 | 方法 | 出力 |
|---|---|---|
| PoC | CDN `cdn.tailwindcss.com` + インライン config | (なし、実行時) |
| 本番 | `npx tailwindcss -i src/css/input.css -o src/feature_locator/static/css/app.css --minify` | `static/css/app.css` |

`tailwind.config.js` は付録 A の design tokens を完全に反映する。

### 11.2 静的アセット配信

```python
# 抜粋: FastAPI 静的配信 (illustrative)
app.mount("/static", StaticFiles(directory="src/feature_locator/static"), name="static")
```

Cache-Control:

- 開発: `no-cache`
- 本番: `max-age=31536000, immutable` (ファイル名にハッシュ付与: `app.{hash}.css`)

### 11.3 テンプレートキャッシュ

```python
# 抜粋: Jinja2 初期化 (illustrative)
templates = Jinja2Templates(
    directory="src/feature_locator/templates",
    extensions=["jinja2.ext.i18n"],
)
templates.env.cache_size = 400  # テンプレート数 << 400 想定
templates.env.auto_reload = (env == "dev")  # 本番では False
```

### 11.4 セキュリティヘッダ (テンプレート側責務)

- CSP: `default-src 'self'; style-src 'self' fonts.googleapis.com; font-src fonts.gstatic.com; script-src 'self' 'unsafe-inline'` (Tailwind config は inline、本番は nonce で置換)
- X-Frame-Options: `DENY`
- これらは FastAPI ミドルウェア責務だが、テンプレート側で `nonce` を埋め込めるよう `{{ csp_nonce }}` を context に渡す前提

---

## 12. 実装工数見積 (画面別)

| 画面 | テンプレート LOC 見積 | 工数見積 (人日) | 備考 |
|---|---:|---:|---|
| ログイン (`pages/login.html.j2`) | 80 | 0.5 | フォーム + TOTP 段階 (2 状態) |
| 検索結果 (`pages/search.html.j2`) | 300 | 2.0 | ファセット連携 + 結果カード + variants + HTMX |
| 影響範囲調査 (`pages/impact_analysis.html.j2`) | 250 | 1.5 | アコーディオン × 7 + KPI + 右レール |
| フォルダ詳細 (`pages/folder_detail.html.j2`) | 200 | 1.5 | Bento grid 3 列 + 全ファイルテーブル |
| 管理者ユーザ管理 (`pages/admin/users.html.j2`) | 280 | 2.0 | テーブル + step-up MFA + フィルタ |
| 共通 (`base` / `layouts` / header / sidebar / footer / modals / errors) | 350 | 2.5 | 再利用基盤、マクロ含む |
| HTMX 部分応答ハンドラ統合 | 100 | 0.5 | `/_partials/` 配下のテンプレートフラグメント |
| **合計** | **1,560** | **10.5** | **(テスト・i18n カタログ整備は含まず)** |

### 12.1 工数前提

- 1 人日 = 6 時間の実装作業
- Stitch HTML がそのままベースとして使えること
- design tokens (Tailwind config) が確定済であること
- API 側 (03_api_design.md) が同時並行で実装されること

### 12.2 追加工数（参考）

| 追加項目 | 工数 |
|---|---|
| アクセシビリティ手動検証 (5 画面) | 0.5 人日 |
| i18n カタログ整備 (ja, en キー定義のみ) | 0.5 人日 |
| Tailwind 本番ビルド設定 | 0.5 人日 |
| HTMX エンドポイント実装 (バックエンド側) | 1.0 人日 |

---

## 13. リスクと緩和策

| # | リスク | 影響 | 緩和策 |
|---|---|---|---|
| R1 | Stitch HTML の Tailwind カスタムカラーが本番ビルドで再現できない | 全画面の色崩れ | `tailwind.config.js` を付録 A から正確に抽出、CI で `app.css` の class 列挙を diff 検証 |
| R2 | HTMX 部分更新で focus 喪失 | a11y 違反 | `htmx:afterSwap` フックで focus 復帰 JS、`hx-focus` 属性規約を統一 |
| R3 | Jinja2 マクロ多用で可読性低下 | 保守性低下 | マクロ命名規約を付録 B で明文化、引数は kwargs 必須化 |
| R4 | サイドチャネル: テンプレートで件数を直接計算 | NFR-S-17 違反 | コードレビューで `\| length` や `range` の使用を禁則、件数は必ず API 側算出 |
| R5 | ダークモード切替 (FOUC) | UX 劣化 | `theme_init.js` を `<head>` 内インライン化、`<html class="...">` を server-side で初期値設定 |
| R6 | CDN 依存（Tailwind / HTMX / Material Symbols）が LAN で利用不可 | デプロイ不可 | 本番は全てローカル配信 (`/static/` 配下) に切替、PoC のみ CDN |
| R7 | i18n キーの取りこぼし | 後続フェーズで翻訳工数増 | `pybabel extract` を CI に組込、新規文言は必ず `_()` でラップする lint ルール導入 |
| R8 | Material Symbols のフォントロード遅延で icon が一瞬テキスト表示される | UX 劣化 | `<span class="material-symbols-outlined" aria-hidden="true">` + `font-display: block` 指定 |
| R9 | step-up MFA モーダルが二重表示される (HTMX 競合) | セキュリティ違反 | モーダル展開時に `hx-trigger="click once"`、サーバ側で nonce 検証 |
| R10 | テンプレートインジェクション (snippet_html に mark タグを含むため `\| safe` 必要) | XSS | snippet 生成側 (API/Service 層) で escape 済を保証、テンプレートは `\| safe` のみで `escape` を再適用しない |

---

## 14. 次フェーズへの引き継ぎ

### 14.1 PoC 実装フェーズの To-Do

1. 本書 §3 のディレクトリ構造を生成
2. 本書 §4 の継承パターンに従い `base.html.j2` / `layouts/*.html.j2` を実装
3. 本書 §5 のコンポーネント分割に従い `_partials/` / `macros/` を実装
4. 本書 §6 のデータマッピングに従い、API ハンドラから context を渡す
5. 本書 §7 の HTMX 部分応答エンドポイントを追加
6. 本書 §9 の a11y 要件を `axe-core` で自動検証
7. 本書 §10 の i18n カタログを `pybabel extract` で抽出

### 14.2 開いている設計問題

| # | 問題 | 解決時期 |
|---|---|---|
| Q1 | 受入条件 AC-30 (パスコピー 3 形式: UNC / Mapped Drive / URL) の具体的フォーマット | PoC 実装前 |
| Q2 | ダークモード切替トグルの配置 (ヘッダ右? ユーザメニュー内?) | PoC スコープ外（将来追加） |
| Q3 | ファイル詳細画面のテンプレート | PoC 後の機能拡張時 |
| Q4 | `/ask` 画面 (external/embedded モード切替 UI) のテンプレート | LLM 連携フェーズ |
| Q5 | Wiki 表示画面のテンプレート | Wiki Renderer 完成後 |

### 14.3 受入条件のテンプレート責務マッピング

| 受入条件 | 担当テンプレート | 検証方法 |
|---|---|---|
| AC-30 (パスコピー 3 形式) | `_partials/_path_copy_modal.html.j2` + `path_copy.js` | E2E (Playwright) |
| AC-45, AC-46 (step-up MFA) | `_partials/_step_up_mfa_modal.html.j2` | E2E + 手動 |
| AC-01.1 (未認証→ログインリダイレクト) | `layouts/public.html.j2` (login へ) | 統合テスト |
| AC-06.3 (SID 未マップ→403 統一文言) | `_partials/_error_403.html.j2` | 統合テスト |
| NFR-S-17 (サイドチャネル抑制) | テンプレート全般 (件数表示) | code review |

---

## 15. 付録 A: Tailwind design tokens（Stitch 抽出）

Stitch HTML の `tailwind.config` ブロックから抽出した design tokens。本番 `tailwind.config.js` に完全反映すること。

### 15.1 Colors (抜粋、重要なもののみ)

| Token | 値 | 用途 |
|---|---|---|
| `primary` | `#1a40c2` | アクセント、リンク、focus ring |
| `primary-container` | `#3b5bdb` | ボタンホバー |
| `on-primary` | `#ffffff` | primary 背景上のテキスト |
| `background` | `#fbf8ff` | ページ背景 |
| `surface` | `#fbf8ff` | 主背景 |
| `surface-card` | `#FFFFFF` | カード背景 |
| `surface-container-low` | `#f4f2fe` | ホバー、フィルタ chip 背景 |
| `surface-container-high` | `#e8e7f2` | 強調背景 |
| `outline` | `#747686` | アイコン、補助テキスト |
| `outline-variant` | `#c4c5d6` | ボーダー、区切り線 |
| `border-subtle` | `#E4E7EB` | カードボーダー |
| `text-primary` | `#1F2937` | 主テキスト |
| `text-muted` | `#4B5563` | 補助テキスト |
| `on-surface` | `#1a1b23` | surface 上のテキスト |
| `on-surface-variant` | `#444654` | 弱テキスト |
| `warning-amber` | `#B45309` | archived バッジ、警告 |
| `error` | `#ba1a1a` | エラー |
| `error-red` | `#DC2626` | エラーテキスト |
| `error-container` | `#ffdad6` | エラー背景 |
| `mark-highlight` | `rgba(59, 91, 219, 0.15)` | 検索 hit 部分の `<mark>` 背景 |

### 15.2 Spacing

| Token | 値 |
|---|---|
| `card-padding` | `24px` |
| `gutter` | `24px` |
| `unit` | `8px` |
| `max-content-width` | `1280px` |
| `header-height` | `64px` |
| `sidebar-width` | `280px` |

### 15.3 Border Radius

| Token | 値 |
|---|---|
| `DEFAULT` | `0.125rem` (2px) |
| `lg` | `0.25rem` (4px) |
| `xl` | `0.5rem` (8px) |
| `full` | `0.75rem` (12px) |

### 15.4 Font Family

| Token | フォント |
|---|---|
| `body-default` / `headline-*` / `label-caps` / `body-sm` | Inter |
| `monospace-path` | JetBrains Mono |

### 15.5 Font Size

| Token | size / lineHeight / weight |
|---|---|
| `body-default` | 14px / 1.6 / 400 |
| `headline-xl` | 32px / 1.2 / 300 |
| `headline-lg` | 24px / 1.3 / 600 |
| `headline-md` | 20px / 1.4 / 600 |
| `body-sm` | 13px / 1.5 / 400 |
| `monospace-path` | 13px / 1.4 / 400 |
| `label-caps` | 12px / 1.0 / 600 (letterSpacing 0.05em) |

---

## 16. 付録 B: テンプレート命名規約

### 16.1 ファイル命名

| 種別 | 命名規則 | 例 |
|---|---|---|
| ベース | `base.html.j2` | `base.html.j2` |
| レイアウト | `layouts/{role}.html.j2` | `layouts/authenticated.html.j2` |
| ページ | `pages/{name}.html.j2` (管理者は `pages/admin/{name}.html.j2`) | `pages/search.html.j2`, `pages/admin/users.html.j2` |
| 部分 | `_partials/_{name}.html.j2` (先頭アンダースコア必須) | `_partials/_header.html.j2` |
| マクロ集 | `macros/{purpose}_macros.html.j2` | `macros/ui_macros.html.j2` |

### 16.2 ブロック命名

| ブロック名 | 提供レイヤ | 用途 |
|---|---|---|
| `title` | base | `<title>` 内 |
| `head_extra` | base | 追加 link/meta |
| `body` | base | `<body>` 内全体 |
| `main` | layouts | 主コンテンツ領域 |
| `modals` | layouts | モーダル配置領域 (`<body>` 末尾) |
| `scripts` | base | ページ固有 JS |

### 16.3 マクロ命名

- snake_case (`acl_scope_note`, `archived_tag`, `score_bar`)
- 動詞 + 名詞 (`render_*`, `format_*`) は避け、名詞または `verb_noun` 形式
- 引数はすべて kwargs 推奨、デフォルト値を明示

### 16.4 context 変数命名

- snake_case
- 単数形 / 複数形を厳格に (`result` vs `results`、`file` vs `files`)
- 型サフィックスは付けない (`results_list` ではなく `results`)
- 任意項目は `None` デフォルト

### 16.5 ID / class 命名

- HTML id は kebab-case (`search-results`, `flash-region`)
- カスタム class は Tailwind と区別するため `fl-` プレフィックス（必要な場合のみ）
- HTMX target は id ベース (`#search-results`)、class ベースは避ける

---

(終わり)
