# Stitch UI 生成プロンプト: Feature Locator

| 項目 | 内容 |
|---|---|
| ドキュメント ID | UIPROMPT-001 |
| バージョン | 0.3 |
| 作成日 | 2026-05-14 |
| 対象ツール | Google Stitch (https://stitch.withgoogle.com) |
| 出典 | `01_requirements.md` v0.7 / `04_architecture.md` v0.3 |
| 対象画面 | PoC 主要 5 画面 + 共通コンポーネント |

---

## 0. このドキュメントの使い方

このファイルは Google Stitch（AI UI 設計ツール）に貼り付ける **ユーザプロンプト集** です。

**SSOT 方針 (v0.2 〜)**: 本ドキュメントの単一の正は **§3 画面別プロンプト** です。§1（英語一括）と §2（日本語一括）は §3 を連結して生成する **案内のみ** を提供し、独立した実体は持ちません。これにより画面別との乖離リスクをゼロにします。

**ACL スコープ原則 (v0.3 〜・全画面共通)**: 本 UI が表示する一切の件数・一覧・スニペット・facet 値は **要求ユーザの可視範囲に限定** される（NTFS ACL によりサーバ側でフィルタ済み）。システム全体の総数や、ユーザが閲覧できないリソースを含む数値・抜粋を表示してはならない。

利用パターンは 3 通り:

1. **画面単位で逐次投入（推奨）**: §3.0 共通プリアンブルに続けて §3.6 共通コンポーネント → §3.1〜§3.5 を順に投入。各画面の品質を個別に追い込める。
2. **一括投入（速度優先）**: §1 / §2 の手順に従い §3 を連結して 1 本にして投入する。
3. **既存 UI のリファイン**: §5.2 の反復改善プロンプトを当てて密度・コントラスト・a11y を調整。

**全体方針**:
- 機密性の高い社内システムなので、派手な色・大きなグラデーション・装飾的アニメーション・カートゥーン的イラストは禁止。
- データサンプルは全てダミー。機密データ風だが固有名詞は架空、内部スキーマ名は露出させない。
- 機能名そのものが機密 (NFR-S-20) のため、サイト名・ロゴ文字には機能名を出さず、内部呼称 `Feature Locator` または `Internal Doc Search` で統一。

---

## 1. 一括プロンプト・英語版（自動生成プレースホルダ）

> v0.2 より、英語一括プロンプトは独立した本文を持ちません。SSOT は §3 にあります。

**Stitch に英語版を一括投入したい場合の手順**:

1. §3.0 共通プリアンブル（英語）をコピー
2. §3.6 共通コンポーネントプロンプト（英語）をコピーして 1 の末尾に連結
3. §3.1 → §3.2 → §3.3 → §3.4 → §3.5 の順で各画面プロンプト（英語）を連結
4. 連結後の本文を Stitch の入力欄に貼る

連結時の見出しは英語のまま `## Screen 1: Login` 等で残してよい。Stitch は英語入力時の方が一貫した出力を返す傾向があるため、原則こちらを主とする。

---

## 2. 一括プロンプト・日本語版（自動生成プレースホルダ）

> v0.2 より、日本語一括プロンプトも独立した本文を持ちません。SSOT は §3 にあります。

**日本語版を一括投入したい場合の手順**:

1. §3.0 共通プリアンブル後半の日本語ブロックをコピー
2. §3.6 共通コンポーネントの日本語コメントを参照しつつ連結
3. §3.1〜§3.5 の各画面プロンプト本文（英語）を投入し、ラベルだけ日本語に置換する運用とする

日本語ラベルが必要な場合は §3 各節の「日本語ラベル対応表」を参照。Score バッジは日本語版でも `score 0.87` の英数字表記で統一する（i18n コスト最小化）。環境バッジは `INTERNAL - LAN ONLY` と並列に「社内限定 - LAN のみ」を併記する。

---

## 3. 画面別プロンプト（SSOT・唯一の正）

> 本節が本ドキュメントの単一の正です。各プロンプトの先頭に §3.0 共通プリアンブルを必ず付与してから画面プロンプトを続けます。Stitch への投入順序は §5.1 を参照（**§3.6 共通コンポーネントを最初に投入** → token table を保存 → §3.1〜§3.5 を順次投入）。

### 3.0 共通プリアンブル（毎回先頭に付与）

```
Project: Feature Locator (internal document search platform,
confidential). Style: minimalist enterprise, Atlassian / Linear
inspired. Neutral palette + indigo #3B5BDB accent + amber
#B45309 for warnings only. Inter / system-ui typography,
monospace for file paths. 8px spacing grid, max-width 1280px,
sidebar 280px. WCAG 2.1 AA, full keyboard nav, visible focus
ring (2px indigo + 2px offset). Desktop-first responsive.
No marketing imagery, no gradients, no decorative animation.

AUTHENTICATION CONTEXT (Critical):
- Authentication is via a local users table in the application's
  SQLite database. NO external IdP integration.
- Never generate Sign-up, "Forgot password", AD/SSO, OAuth,
  OIDC, "Sign in with Google", "Sign in with Microsoft" or any
  social login buttons.
- The login form authenticates against credentials stored in
  the application's own database with Argon2id hashing.

UNIFIED 403 WORDING (do not paraphrase):
- EN: "Access denied. You don't have permission to view this
  page or resource, if it exists."
- JA: 「アクセスが許可されていません。このページまたは
  リソースを閲覧する権限がありません（存在する場合）。」
- Apply this exact wording to every 403 surface (full page and
  inline panels). Never indicate whether the resource exists;
  403 and 404 are intentionally indistinguishable (NFR-S-07,
  AC-01.3).

ACL SCOPE (Critical, applies to every screen):
- EN: All counts (facets, totals, has_more, variants_total),
  lists, and snippet excerpts MUST reflect ONLY the
  requesting user's accessible scope; never show system-wide
  totals or counts including resources the user cannot
  access. Server-side NTFS ACL filters apply.
- JA: 全ての件数・一覧・スニペット抜粋は要求ユーザの可視
  範囲に限定。サーバ側 NTFS ACL でフィルタ済み。

認証コンテキスト（重要）:
- 認証はアプリ内 SQLite データベースの users テーブルで実施。
  外部 IdP 連携は無い。
- 新規登録 / パスワードリセット / AD/SSO / OAuth / OIDC /
  Google サインイン / Microsoft サインイン / SNS ログイン
  等のボタンは絶対に生成しないこと。
```

### 3.1 ログイン画面プロンプト

```
Generate the Sign-in screen for Feature Locator.

Layout: a single 420px-wide white card centered on a near-
white background. No header, no footer. Card has 1px border
#E4E7EB, 8px radius, 48px padding.

Inside the card top-to-bottom:
1. Small lock icon (24px gray).
2. H1 "Feature Locator" (24px, weight 600).
3. Subtitle "Sign in with your internal account" (14px gray).
4. Note callout (very subtle gray): "Authentication uses the
   local users table. Credentials are managed by your
   administrator."
5. Form fields with labels above each input:
   - User ID (text)
   - Password (with show/hide eye icon)
   - TOTP 6-digit code (only visible for admin accounts or
     when server requires MFA)
6. Primary button "Sign in", full width, indigo.
7. Error region (red, 13px) under the button. States:
   - "Invalid credentials"
   - "Account locked. Try again in approximately 15 minutes."
     (JA: 「アカウントがロックされています。約 15 分後に
     再試行してください。」 - always round to the nearest
     5 minutes to avoid leaking precise lockout timer state)
   - "TOTP required for this account."
8. Small gray helper text at the bottom: "Need access?
   Contact your Feature Locator administrator."

DO NOT add: Sign-up link, Forgot-password link, AD / SSO /
OAuth / OIDC buttons, Google or Microsoft sign-in buttons,
any social login.

Dummy account references for placeholders: alice, bob,
admin-eve.

Produce variants for default, error, locked, admin-with-TOTP,
and submitting (spinner) states. Include a hidden CSRF token
field (note this in code comments).

Accessibility:
- Explicit label-for relationships, autocomplete attrs
  (username / current-password / one-time-code).
- aria-live="polite" on the error region.
- Visible focus ring (2px indigo + 2px offset) on every
  input and the submit button.
- Keyboard shortcut: pressing Enter inside any field submits
  the form.
```

**日本語ラベル対応**: User ID → 「ユーザ ID」 / Password → 「パスワード」 / TOTP code → 「TOTP コード」 / Sign in → 「サインイン」 / Need access? → 「アクセスを希望する場合は管理者へ連絡してください」

### 3.2 検索ホーム + 結果一覧プロンプト

```
Generate the Search home and result list screen for
Feature Locator.

Layout: standard app shell (top header 64px, left sidebar
280px, footer 40px). Global search bar 640px centered in
the header. Below header a thin filter chip bar.

Left sidebar = facet filters titled "Filters":
- Project checkboxes [team-A (18), team-B (12),
  archive-2025 (7), local-dev (3)]
- Period radio [All, Last 7 days, Last 30 days, Last year,
  Custom range]
- File type checkboxes [Excel, Word, PowerPoint, PDF,
  Markdown, Text]
- Category checkboxes [Requirements, Design,
  Implementation, Test, Other]
- "Include archived" toggle (off)
- "Reset filters" link

Facet accessibility:
- Each facet group uses aria-controls pointing to the
  result list region id, so screen readers announce that
  toggling a facet updates results.
- Counts (e.g. "team-A (18)") are inside the same
  <label> so they are read together with the option name.

Facet count ACL scope (Critical, M1):
- EN: All counts (facets, total, has_more, variants_total)
  reflect ONLY the requesting user's accessible scope.
  NEVER display system-wide totals or counts including
  resources the user cannot access. Server-side NTFS ACL
  filters all counts before the UI receives them.
- JA: すべての件数（facet / 総数 / has_more /
  variants_total）は要求ユーザの可視範囲に限定。システム
  全体の件数やアクセス不可リソースを含む件数を表示しない。
  サーバ側 NTFS ACL でフィルタ済み。

Main column: result list region (id="result-list").
- Header: "23 results in your accessible scope - sorted by
  relevance" + sort dropdown [Relevance, Last modified, Path].
  (JA: 「アクセス可能な範囲内で 23 件 - 関連度順」)
- Result card design (white, 1px border, 24px padding,
  16px between cards):
  - Card itself is NOT a single clickable surface. Only
    the feature name is the primary link. Path copy icon
    and "Variants" link are independent interactive
    elements with their own focus stops.
  - Top: feature name link + project pill on the right.
  - Path row: monospace 13px gray + trailing copy icon
    (aria-label "Copy file path").
  - Snippet up to 300 chars; matched terms wrapped in
    <mark> with a light indigo background (no yellow).
    Each <mark> carries aria-label="search match" so
    screen readers can announce the highlight without
    relying on color.
  - Bottom row: score badge ("score 0.87"), last-modified
    date, optional "archived" amber pill.
  - "Variants (N more)" link if a representative file;
    clicking expands a nested list of sibling files.
- "Load more" outline button at the end.

Populate with these 4 sample results (use as-is so screens
3 and 4 reference the same items; snippets MUST NOT expose
internal implementation table names):

1. A kinou / team-A / score 0.92 / 2026-04-22 / 3 variants
   path: \\10.100.100.100\work\ProjectA\docs\design\A_kinou_kihon_sekkei.xlsx
   snippet: A機能は顧客マスタの登録・更新・参照を行う
   中核機能であり、権限管理仕様と連動して操作履歴を
   業務監査台帳へ記録する...
2. B touroku kinou / team-A / 0.81 / 2026-03-10
   path: ...\docs\requirements\B_touroku_youken.docx
   snippet: B登録機能は外部システムからのバッチ取り込みを
   受け付け、重複チェック後に主データへ反映する...
3. C gamen / team-B / 0.74 / 2024-11-02 / archived
   path: \\10.100.100.101\work2\ProjectB\design\C_gamen_layout.pptx
   snippet: C画面は検索条件入力と結果一覧表示を兼ねる
   単一画面...
4. Kengen kanri shiyou / team-A / 0.69 / 2026-05-01 / 2 variants
   path: \\10.100.100.100\work\ProjectA\docs\design\kengen_kanri_shiyou.docx
   snippet: 権限管理仕様はユーザの SID とロール定義から
   実効権限を算出し、403 統一形式でレスポンスする...

Keyboard shortcut: pressing "/" anywhere on the page moves
focus into the global search bar. Pressing Esc inside the
search bar clears focus.

Include these states:
- default (results shown), loading (5 skeleton cards),
  empty ("No matching documents in your accessible scope."
  - never imply nothing exists globally), 500 inline banner,
  suggest dropdown (8 items max, keyboard navigable),
  variant-expanded card.

Clicking the path copy icon opens the Path Copy modal
(see §3.6) with three radio options (raw UNC / Markdown /
ticket quote) and a preview area.
```

**日本語ラベル対応**: Filters → 「絞り込み」 / Include archived → 「archived を含める」 / Reset filters → 「絞り込みをリセット」 / 23 results - sorted by relevance → 「23 件 - 関連度順」 / Load more → 「もっと見る」 / archived ピル文言 → 「archived」（英語のまま統一） / score バッジは日本語版でも `score 0.87` 表記。

### 3.3 影響範囲調査プロンプト

```
Generate the Impact analysis screen for Feature Locator.

Same app shell as the search screen. Sidebar item "Impact
analysis" active.

Top of main: "Feature to analyze" input pre-filled "A kinou".
Subtitle line: "Analyzing impact for feature: A kinou
(team-A)".

KPI tile row (3 tiles, 120px tall, 1px border each):
- "Co-occurring features: 7"
- "Related files: 23"
- "Last referenced: 2026-04-22"

Main content: accordion. Default-expanded sections 1-6,
section 7 collapsed:
1. Co-occurring features - list with columns:
   feature name | co-occurrence score (2-decimal) |
   reason chips | "Open" action.
   Rows:
   - B touroku kinou - 0.78 - [shared-folder, co-change]
   - Kengen kanri shiyou - 0.71 - [referenced-in-snippet]
   - C gamen - 0.42 - [shared-folder] (archived)
2. Related files - Requirements (yoken)
   - A_kinou_youken.docx
   - B_touroku_youken.docx
3. Related files - Design (sekkei)
   - A_kinou_kihon_sekkei.xlsx
   - A_kinou_shousai_sekkei.xlsx
4. Related files - Implementation (jissou)
   - paths under src/ (use neutral dummy paths, do NOT
     expose real internal module names)
5. Related files - Test
   - A_kinou_test_kekka.xlsx
6. Related files - Other
7. Archived (collapsed by default, amber section header
   with warning icon):
   - C_gamen_layout.pptx (archive-2025)

Right rail 320px "Feature metadata":
- Feature ID: feat-00042
- Appears in projects: team-A, team-B (chips)
- First seen: 2024-09-12
- Last updated: 2026-04-22
- File count by category bar (req 4 / design 7 / impl 8 /
  test 3 / other 1)
- Confidence: 0.86 progress bar

States:
- Loading: skeleton accordion.
- Empty: "No impact data available for this feature."
- 403: render inline 403 panel inside the main content
  area while the sidebar and header stay visible. Use the
  unified 403 wording from §3.0.

Each file row uses monospace path + copy icon (aria-label
"Copy file path") + last-modified date.
```

**日本語ラベル対応**: Feature to analyze → 「分析対象機能」 / Co-occurring features → 「共起機能」 / Related files → 「関連ファイル」 / Feature metadata → 「機能メタデータ」 / Confidence → 「信頼度」。

### 3.4 フォルダ詳細プロンプト

```
Generate the Folder detail screen for Feature Locator.

Same app shell. Sidebar "Folders" active.

Top of main:
- Breadcrumb: \\10.100.100.100\work > ProjectA > docs > design
  (each segment clickable except last, last is plain text).
  After breadcrumb, a copy-full-path icon (opens the Path
  Copy modal from §3.6).
- H1 "design" (folder leaf).
- Subtitle: "Design documents folder - ProjectA -
  18 files in your accessible scope, 6 features represented".
  (JA: 「設計ドキュメントフォルダ - ProjectA - アクセス
  可能な範囲内 18 ファイル / 6 機能」)
  (The "18 files" count must match the same scenario used
  on Screen 2 - keep the dataset internally consistent.)

Folder count ACL scope (Critical, M1):
- EN: All counts on this screen (Total files, feature chip
  counts, table rows, pagination total) reflect ONLY the
  requesting user's accessible scope. Server-side NTFS ACL
  filtered. NEVER expose system-wide totals.
- JA: 本画面の全件数（Total files / 機能チップ件数 / 表行数
  / ページネーション総数）は要求ユーザの可視範囲に限定。
  サーバ側 NTFS ACL でフィルタ済み。

If folder path matches archive keywords (e.g. contains
"/old/" or "archive-"), show full-width amber warning
banner above main content: "This folder is under an
archived path. Contents may be outdated."

Main 3-column row (stack on mobile):
- Col 1 "Folder profile":
  Type: Design (badge)
  Primary subject: ProjectA core features
  Owner team: team-A
  Last activity: 2026-04-22
  Total files: 18
  Size class: Medium (10-50 files)
- Col 2 "Representative files" (up to 5):
  - A_kinou_kihon_sekkei.xlsx (Design) - 2026-04-22
  - A_kinou_shousai_sekkei.xlsx (Design) - 2026-04-18
  - B_touroku_design_overview.docx (Design) - 2026-03-10
  Each row has category badge + copy icon.
- Col 3 "Features represented" (chips with counts):
  - A kinou (5)
  - Kengen kanri shiyou (3)
  - B touroku kinou (4)
  - C gamen (2 - archived)

Below the 3-column row, full-width table "All files in
this folder":
- Columns: Name | Category | Size | Last modified | Actions
- 20 rows per page
- Each row's Actions = three-dot menu [Open, Analyze
  impact, View evidence] + a copy-path icon.

"View evidence" behavior (define explicitly, used by the
three-dot menu): opens the EvidenceModal (see §3.6) showing
the evidence snippets that justify this file's inclusion
in the folder index. Each snippet row shows:
- The source file path (monospace, clickable to open in
  context), with a copy icon next to it.
- A 200-char snippet excerpt with matched terms <mark>ed.
- A "Copy snippet" button (clipboard icon).
The modal supports keyboard navigation (Tab between rows,
Esc to close) and restores focus to the originating
three-dot menu item on close.

EvidenceModal ACL scope (Critical, M4):
- EN: All snippets shown MUST belong to the requesting
  user's accessible scope; 200-char excerpts are
  pre-filtered by NTFS ACL server-side.
- JA: 表示スニペットは要求ユーザの可視範囲に限定。200 字
  抜粋はサーバ側で NTFS ACL によりフィルタ済み。

States: loading skeleton, empty ("This folder has no
indexed files in your accessible scope."), inline 403
panel using the unified 403 wording from §3.0.
```

**日本語ラベル対応**: Folder profile → 「フォルダプロファイル」 / Representative files → 「代表ファイル」 / Features represented → 「含まれる機能」 / All files in this folder → 「フォルダ内全ファイル」 / View evidence → 「根拠を表示」。

### 3.5 管理者ユーザ管理プロンプト

```
Generate the Admin user management screen for Feature
Locator.

Same app shell. Sidebar "Admin" visible only to admin.
Non-admins see the standard 403 page (unified wording
from §3.0).

Main area top:
- H1 "Users"
- Subtitle: "Manage Feature Locator user accounts. NTFS
  ACL is the source of truth for file access; this screen
  only manages application-level identity and SID binding."

Toolbar row:
- Search input (filters by user ID or display name)
- Status filter dropdown [All, Active, Disabled, Locked]
- Primary button "Add user" (indigo, right)

Table (sticky header, 56px rows, 1px row dividers):
- Columns: checkbox | User ID | Display name | SID |
  Status | TOTP | Last login | Actions
- Status: small colored dot + label
  (green Active / gray Disabled / amber Locked)
- SID: truncated monospace + copy icon
  (e.g. S-1-5-21-...-1104)
- TOTP: icon-only display - small lock icon if enabled,
  neutral em-dash if not. Do NOT add text labels like
  "Enabled / Disabled" inline; aggregate counts (e.g.
  "TOTP enabled: N / N") live ONLY on a separate
  "Security overview" tab to minimize attack-surface
  signal exposure on the main list.
- Actions: three-dot menu [Edit, Disable / Enable,
  Reset TOTP, View audit]

Sample 5 rows:
1. alice / Alice Tanaka / S-1-5-21-...-1104 / Active /
   off / 2026-05-13 18:22 JST
2. bob / Bob Sato / S-1-5-21-...-1105 / Active /
   off / 2026-05-12 09:14 JST
3. admin-eve / Eve Yamada / S-1-5-21-...-1100 / Active /
   on / 2026-05-14 07:01 JST
4. carol / Carol Kim / S-1-5-21-...-1107 / Locked /
   off / 2026-05-10 13:45 JST
5. dave / Dave Suzuki / S-1-5-21-...-1108 / Disabled /
   off / 2025-12-02 11:30 JST

Footer: "Showing 1-5 of 47" + pagination controls.

STEP-UP MFA (Critical for all destructive operations):
Before executing ANY destructive admin action - including
Add user, Disable / Enable, Reset TOTP, and edits to the
business-domain dictionary - the UI MUST present a
step-up TOTP re-authentication modal:

  Title (EN): "Step-up authentication required"
  Title (JA): 「再認証が必要です」
  Body: "Confirm this sensitive action by entering your
  current TOTP code."
  Field: 6-digit TOTP input (autocomplete=one-time-code).
  Buttons: [Confirm, Cancel]
  Behavior:
  - If the admin entered a valid TOTP within the last
    5 minutes, the modal is auto-skipped (silent grant).
  - Wrong code: inline error "Invalid TOTP code."
  - 3 failed attempts in a row -> lock the admin account
    and write an audit log entry "step_up_locked";
    show full-screen banner "Account locked due to repeated
    step-up failures. Contact another administrator."
  - Cancel state transitions (Critical, M2 - EN/JA):
    (a) Closes BOTH the step-up modal AND the originating
        confirmation dialog (Add user / Disable / Reset
        TOTP / dictionary edit) simultaneously; the
        destructive action is fully aborted.
        (Cancel は step-up と元の確認ダイアログを同時に
        閉じ、破壊操作を完全に中止)
    (b) Does NOT refresh the 5-minute grace timer; repeat
        Cancel cannot extend silent-grant TTL.
        (5 分グレースタイマーは更新せず、Cancel 連打で
        TTL を延長不可)
    (c) Does NOT increment the failure counter; Cancel is
        not a failed attempt and never contributes to the
        3-strike lockout.
        (失敗カウントは増えず、3 回失敗ロックアウトにも
        加算されない)
    (d) Focus returns to the original triggering control
        (the row's three-dot menu item or the "Add user"
        toolbar button).
        (フォーカスは元の triggering control に復帰)
  - Focus trap (Tab cannot escape). The Esc key behaves
    IDENTICALLY to Cancel - rules (a)-(d) apply.
    (ESC は Cancel と同等)

Render the step-up modal as a separate wireframe sample
on this screen so reviewers can see it.

Audit log notice (M3): every destructive admin modal
(Add user / Disable / Enable / Reset TOTP / dictionary
edit) MUST render a small gray footnote line directly
above the button row, in both EN and JA when localized:
- EN: "This action will be recorded in the audit log
  (hash-chained, append-only)."
- JA: 「この操作は監査ログ（hash chain、追記専用）に
  記録されます。」
The visible notice serves as a non-repudiation reminder
and deterrent.

Add user dialog (modal, 520px wide), shown ONLY after the
step-up modal is satisfied:
- Fields: User ID, Display name, SID (with a disabled
  "Resolve from AD" helper - tooltip "Manual entry only
  in PoC"), Initial password (auto-generated, copy icon),
  Require TOTP on first login (checkbox)
- Audit footnote (see Audit log notice above)
- Buttons: [Create user, Cancel]

Disable confirmation dialog (post step-up):
- Title: "Disable user alice?"
- Body: "The user will be unable to sign in. Their audit
  history and SID binding will be preserved. This action
  can be reverted."
- Audit footnote (see Audit log notice above)
- Buttons: [Disable (amber, NOT red), Cancel]

Reset TOTP dialog (post step-up):
- Title: "Reset TOTP for admin-eve?"
- Body: "A new TOTP secret QR will be displayed once. The
  user must re-enroll on next sign-in."
- Audit footnote (see Audit log notice above)
- Buttons: [Reset, Cancel]

Business-domain dictionary edit dialog (post step-up):
- Same footnote requirement: render the audit log notice
  above the button row in the same gray 12px style.

States: loading skeleton table, empty (filtered no
results), success toast bottom-right (3s), step-up locked
banner.
```

**日本語ラベル対応**: Users → 「ユーザ」 / Add user → 「ユーザ追加」 / Disable → 「無効化」 / Enable → 「有効化」 / Reset TOTP → 「TOTP リセット」 / View audit → 「監査表示」 / Step-up authentication required → 「再認証が必要です」。

### 3.6 共通コンポーネントプロンプト（最初に投入）

> §5.1 の通り、Stitch には本節を最も先に投入してトークンを確定させてから §3.1〜§3.5 に進む。

```
Generate the shared components for Feature Locator that
apply across all 5 screens. Output these FIRST so that
later screens can reuse the produced design tokens.

1. Top header (64px, white, 1px bottom border #E4E7EB):
   - Left: small lock icon + "Feature Locator" wordmark.
   - Center: global search bar (only on the search
     screen, hidden on others).
   - Right: environment pill "INTERNAL - LAN ONLY"
     (dotted border, gray; render Japanese
     "社内限定 - LAN のみ" as a secondary line in
     localized builds), notification bell with optional
     red 6px dot, user avatar + dropdown menu
     [Account, Search history, Sign out].

2. Left sidebar (280px, gray #F7F8FA, collapsible):
   - Nav items [Search, Impact analysis, Folders,
     Admin (admin only)].
   - Active item: 3px indigo left border + slightly
     darker background.
   - Bottom of sidebar: small gray text with logged-in
     user ID + role badge.

3. Footer (40px, gray text, full width):
   "Feature Locator v0.7.0-poc - Health: OK -
    Last scan: 2026-05-14 03:12 JST"

4. PathCopyModal (480px):
   - Title: "Copy path"
   - Three radio options stacked:
     (a) Raw UNC path
     (b) Markdown link
     (c) Ticket-quote format
   - Below: live preview area in monospace showing
     the actual string that will be copied for the
     selected option.
   - Buttons: [Copy, Close].
   - Toast "Copied to clipboard" appears on Copy.
   - Focus trap: Tab cycles within the modal only.
   - Esc closes; focus returns to the trigger element.

5. EvidenceModal (640px, used by Folder detail and any
   other "View evidence" affordance):
   - Title: "Evidence for {file name}"
   - Scrollable list of evidence rows. Each row:
     * Source path (monospace, clickable link, plus a
       copy-path icon).
     * 200-char snippet with matched terms wrapped in
       <mark> (aria-label="search match").
     * "Copy snippet" button.
   - Buttons: [Close]
   - Focus trap + Esc-to-close + focus restore on the
     originating trigger.
   - ACL scope (Critical, M4):
     EN: All snippets MUST belong to the requesting user's
     accessible scope; 200-char excerpts are pre-filtered
     by NTFS ACL server-side.
     JA: 全スニペットは要求ユーザの可視範囲に限定。200 字
     抜粋はサーバ側で NTFS ACL によりフィルタ済み。

6. Step-up MFA modal (used by Admin screen, see §3.5
   for trigger rules). Same focus trap / Esc behavior
   as other modals.

7. Error pages (403, 404, 500) and inline error panels:
   - Centered. Huge gray number (96px, weight 300) for
     full-page variants.
   - Title in Japanese and English (one line each).
   - 403 wording is FIXED. Use exactly:
     EN: "Access denied. You don't have permission to
     view this resource."
     JA: 「アクセスが許可されていません。このリソースを
     閲覧する権限がありません。」
     Do NOT vary or paraphrase. The same wording is used
     by inline 403 panels on Screens 3 and 4. 403 and 404
     remain visually indistinguishable in copy: never
     reveal whether the resource exists.
   - One link "Back to search" (indigo).
   - No imagery.

8. Skeleton loader: gray pulse rectangles matching the
   shape of the final layout. Pulse 1.2s ease-in-out.
   Min display time 200ms.

9. Empty state pattern: 48px gray icon + 1 line of gray
   text + optional outline secondary button.

Global accessibility rules to apply to every component:
- Visible focus ring: 2px indigo outline + 2px offset.
- All icon-only buttons carry aria-label.
- Modals trap focus (Tab cycles within), close on Esc,
  and restore focus to the trigger on dismiss.
- Keyboard shortcuts: "/" focuses the global search bar
  from anywhere; "Esc" closes the topmost modal.
- WCAG 2.1 AA verification steps to follow:
  1) Run an axe-core or Lighthouse a11y audit on the
     generated HTML and report violations.
  2) Manually check that body text on white scores
     >= 4.5:1 contrast and large text >= 3:1 (use the
     token table below as ground truth).
  3) Tab through every interactive element once and
     confirm the focus order is logical.

Provide a token table at the end:
- Colors: surface, surface-muted, border, text-primary,
  text-muted, accent, accent-hover, warning, danger,
  success.
- Spacing: 4 / 8 / 12 / 16 / 24 / 32 / 48 / 64.
- Radius: 4 (inputs, chips) / 8 (cards, modals) /
  12 (large feature cards on the impact-analysis right
  rail and any oversized hero card).
- Shadow: none (flat surfaces); focus-ring only.
- Type scale: 12 / 13 / 14 / 16 / 20 / 24 / 32.

Tips for token derivation:
- Dark-mode variants MUST keep the focus-ring at 2px
  outline + 2px outline-offset; only the outline color
  remaps (light: indigo on white; dark: high-contrast
  indigo-tint). Never collapse the offset to 0 - the gap
  is what makes WCAG 2.1 AA focus visibility verifiable
  on either background.
```

### 3.7 全画面共通の整合性

- 機能名・ファイルパス・プロジェクトラベルは 5 画面で同じものを使う（A kinou / B touroku kinou / C gamen / Kengen kanri shiyou; ProjectA / ProjectB; team-A / team-B / archive-2025 / local-dev）。
- フォルダ詳細の「18 files」と検索 facet の `team-A (18)` は同一シナリオを表す（数値整合）。
- ファイルパスは常にモノスペース + コピーアイコン。
- archived 表現は常に同じくすみアンバーのピル + 同じ文言 `archived`。
- 403 メッセージは §3.0 / §3.6 の固定文言のみ。inline / full-page どちらも完全に同一の文字列。
- 1 ビューポート内のプライマリアクションは最大 1 つ。
- 内部実装テーブル名・ファイル名（例: 旧 v0.1 で露出していた `audit_log` や `permissions.md` 等の生のスキーマ参照）はスニペット・データ例から排除する。代替表現は「業務監査台帳」「権限管理仕様」等の自然な日本語要約。

---

## 4. プロンプト作成にあたっての設計判断メモ

### 4.1 なぜミニマル・エンタープライズなのか

- Feature Locator は機密性が高い社内ツール（NFR-S-20 で機能名そのものが機密）。コンシューマ SaaS 的な派手な配色やイラストは、ユーザに「機密情報を扱うシステム」という心理的境界を弱める。
- 主要ユーザ（ベテラン開発者・アーキテクト・QA）が長時間滞在して情報を読む。視覚的ノイズが少ない方が読み疲れない。
- 余白の多さは「密度を抑えてミスを減らす」アクセシビリティ効果がある。

### 4.2 カラー選定の根拠

- **インディゴ #3B5BDB**: 主要アクション / 現在地 / リンクの 1 色集中。
- **アンバー #B45309 (warning 専用)**: archived 警告（NFR-Q + AC-01.5）に予約。破壊操作（無効化など）は可逆なため画面 5 でもアンバーで統一し、赤は本当に取り返しのつかない操作にだけ温存。
- **緑禁止**: Avoid green as it implies positive change; this UI is for navigation, not status changes. 「権限 OK」「アクセス可」をポジティブカラーで強調すると、403 統一エラー（AC-01.3）の効果が弱まる（コントラストで「拒否された」状態が浮く）。

### 4.3 タイポグラフィ重視の理由

- 検索結果カードに **機能名 / パス / スニペット / メタデータ** の 4 層の階層が必要。色を使わずにサイズと weight だけで階層を作る方が、後でダークモード化や印刷時に崩れない。
- ファイルパスはモノスペース固定。AC-01.5 / US-01 でパスが「真実情報」として扱われるため、視覚的にも「コピペ可能なテキスト」として明確に区別する。

### 4.4 アクセシビリティ方針

- WCAG 2.1 AA をベースライン。コントラスト比 4.5:1 を全テキストで満たし、フォーカスリングは 2px インディゴ + 2px オフセットを全インタラクティブ要素に。
- アイコンのみのボタン（コピー、三点メニュー）には必ず `aria-label`。
- 検索フォームは `autocomplete=off`（機密性）だが、ログインフォームはパスワードマネージャ連携のため `username` / `current-password` / `one-time-code` を明示。
- エラー領域は `aria-live="polite"` でスクリーンリーダーに通知。
- キーボード操作: facet チェックボックスは `aria-controls` で結果一覧と紐付け。結果カードは Tab で機能名 → コピー → 「もっと見る」の順。`/` で検索バーフォーカス、`Esc` でモーダル閉じ + フォーカス復帰。全モーダルは focus trap。
- スニペット内の `<mark>` には `aria-label="search match"` を付与し、色に依存せず強調が伝わるようにする。
- 検証手順: axe-core / Lighthouse 自動監査 → コントラスト比 4.5:1 (本文) / 3:1 (大型テキスト) の手動チェック → Tab 順の手動踏破。

### 4.5 機密性に関わるコピーライティング決定

- ゼロ件メッセージは **「アクセス可能な範囲内に該当なし」** で統一。「存在しない」と書くと、AC-02.3「機密追加の不変性」の精神に反する（存在の有無を推測させる）ため。
- **403 統一文言** は §3.0 / §3.6 で完全に固定（EN: "Access denied. You don't have permission to view this resource." / JA: 「アクセスが許可されていません。このリソースを閲覧する権限がありません。」）。404 と区別しない（NFR-S-07）。
- スニペット・データ例から内部実装名（テーブル名 / 実ファイル名のうち機密に該当するもの）を排除し、業務的な自然文に置換する。

### 4.6 画面間データ整合性

- 全 5 画面で同じ機能セット（A kinou / B touroku kinou / C gamen / Kengen kanri shiyou）と同じ UNC パスを使い回す。検索結果 → 影響範囲調査 → フォルダ詳細 へ自然に遷移できることをデモで示すため。
- archived 表現は C gamen（archive-2025）に集約。
- facet の `team-A (18)` とフォルダ詳細「18 files」はシナリオ上同一の集合を指し、数値が一致するように維持する。

### 4.7 Stitch 公開ギャラリー対策（重要）

- Stitch の生成物は、設定によっては **公開ギャラリー / シェア機能** から第三者に閲覧される可能性がある。よって本プロンプトおよび投入後のスクリーンショット類は、機密データを含まないダミーのみで構成している。
- 生成された UI も「社内 IP / 内部スキーマ / 実機能名」を出さない構造になっているか、投入前に必ず再確認する。詳細は §5.3 の「重要警告」を参照。

---

## 5. Stitch 利用時の Tips

### 5.1 推奨ワークフロー（投入順序は強制）

1. **共通コンポーネントを最初に投入する**: §3.0 共通プリアンブル + §3.6 共通コンポーネントプロンプトを Stitch に投入し、Header / Footer / Sidebar / PathCopyModal / EvidenceModal / Step-up MFA modal / ErrorPage / Skeleton / EmptyState とトークン表を生成させる。
2. **トークン表を保存する**: Stitch 出力から色・スペース・タイポグラフィのトークン表をテキストファイルに保存。
3. **画面プロンプトを順次投入する**: §3.1 → §3.2 → §3.3 → §3.4 → §3.5 の順に、**毎回プロンプト先頭に「保存したトークン表」を貼り付けてから** 投入する。これにより画面間レイアウト不一致を防ぐ。
4. **状態の網羅**: 各画面の states（loading / empty / error / 403）を順番に「画面 X の Y 状態を生成」と Stitch に追加指示。
5. **a11y チェック**: 生成されたコードに対し「Add ARIA labels, focus order annotations, focus traps for modals」と再指示し、§4.4 検証手順を実施。

### 5.2 反復改善プロンプト（追加投入用スニペット）

- **密度調整 (EN)**: `Reduce visual density: increase card padding to 24px, increase gap between cards to 16px, increase line-height of snippet to 1.6.`
- **密度調整 (JA)**: 「密度を下げてください: カードの内側余白を 24px、カード間を 16px、スニペット行間を 1.6 に調整してください。」
- **コントラスト引き上げ (EN)**: `Increase contrast: all body text minimum #1F2937 on white, all secondary text minimum #4B5563.`
- **コントラスト引き上げ (JA)**: 「コントラストを上げてください: 本文は白背景上で最低 #1F2937、補助文字は最低 #4B5563 とする。」
- **モノスペース固定 (EN)**: `Ensure all file paths render in JetBrains Mono or Consolas at 13px, with a copy icon at the end.`
- **モノスペース固定 (JA)**: 「全ファイルパスは JetBrains Mono / Consolas 13px で表示し、末尾にコピーアイコンを置く。」
- **403 統一 (EN)**: `Replace any 403 error wording with the unified text from the preamble. Apply globally to full pages and inline panels.`
- **403 統一 (JA)**: 「全 403 文言を §3.0 の固定文言に置換してください。フルページ・インラインの両方に適用。」
- **archived 統一**: `All archived markers must use the same muted amber pill with text "archived" and a small warning icon.`

### 5.3 やってはいけないこと（アンチパターン）

- 「Make it more modern / vibrant / engaging」と指示しない。エンタープライズ品が壊れる。
- カラーパレットを増やすよう求めない（アクセント 1 色 + 警告 1 色を超えない）。
- 機能名・パスをランダム生成させない。提示したサンプルデータを使い回させる。
- ログイン画面に SSO ボタン・「Sign up」リンク・「Forgot password」リンク・SNS ログインを追加させない（IdP 非連携、自己登録なし、パスワード忘れ機能は管理者リセットで代替）。
- **共通コンポーネントを後回しにしない**: §5.1 の投入順序を必ず守る。画面プロンプトを先に投入するとトークンが画面ごとにばらつき、レイアウト不一致が発生する。
- 内部実装名（実テーブル名、機密に該当する実ファイル名等）をスニペットに含めない。

### 5.4 重要警告: Stitch 公開ギャラリー / シェアからの漏洩防止

Stitch は生成結果を公開ギャラリーやシェア機能経由で第三者に共有できる仕組みがあります。本プロジェクトは機密性の高い社内システムであるため、以下を厳守してください。

- **機密データを含むスクリーンショットを Stitch にアップロードしない**（実 UNC パス・実機能名・実ユーザ名・実 SID を含む画像は一切投入禁止）。
- **生成後のアセット（HTML / 画像 / プロンプト履歴）は社内限定で保管**する。GitHub Public、Gist、SNS、公開ブログ、公開リポジトリへの commit は禁止。
- **スクリーンキャプチャ・コピーは社内ドキュメント管理ポリシーに従う**（保管場所・共有相手・保持期間を所属チームのルールに合わせる）。
- 公開設定の確認: Stitch の "Make public" / "Share link" 系のオプションは常に OFF。共有 URL を発行した場合は必ず無効化する。
- 本プロンプト集自体は機密データを含まないダミー前提で作られているが、運用中に機密情報が混入していないか PR レビュー時に必ず確認する。
- **ネットワーク境界条件 (Minor 8)**: Stitch アカウントの運用は **業務 SSO（社内 IdP）配下** の専用ワークアカウントに限定し、私用 Google アカウントでのログインを禁止する。Stitch へのアクセスは **社内 VPN 経由のみ**（社外 Wi-Fi・モバイル回線からの直接アクセス禁止）。これにより、アカウント乗っ取り・残存セッション悪用・社外ネットワーク経由の意図せぬ公開を二重に抑止する。なお Feature Locator 本体は LAN 限定だが、Stitch（外部 SaaS）への入出力には VPN + SSO のネットワーク境界を必須とする。

---

## 6. 変更履歴

| Ver | 日付 | 変更 |
|---|---|---|
| 0.1 | 2026-05-14 | 初版（要件 v0.7 / アーキ v0.3 から PoC 主要 5 画面分のプロンプト作成）。 |
| 0.2 | 2026-05-14 | DR Iter1 指摘対応。**SSOT 化**で §1 / §2 を §3 連結案内のプレースホルダ化（実体 §3 のみ）。Critical: 公開ギャラリー漏洩警告 §5.4 を新設 / 認証コンテキスト（IdP 非連携・SNS ログイン禁止）を §3.0 に英日併記で明示 / 出典 v0.7 を維持。Major: §3.5 に step-up TOTP 再認証モーダル仕様を追加（5 分グレース・3 回失敗ロックアウト・focus trap）/ スニペットから `audit_log` `permissions.md` 等の内部スキーマ名を除去し自然な日本語に置換（"Kengen kanri API" → "Kengen kanri shiyou"）/ §3.4 「View evidence」を EvidenceModal として §3.6 に定義 / 403 統一文言を英日固定で §3.0・§3.6 に明記し inline / full-page で同一適用 / §5.1 で共通コンポーネント先行投入順序を強制、§5.3 にアンチパターン追加 / a11y 詳細（モーダル focus trap / `aria-controls` / `<mark>` aria-label / "/" Esc ショートカット / WCAG 検証手順）を §3.6・§4.4 に追加。Minor: 環境バッジ「社内限定 - LAN のみ」併記 / score バッジ表記方針 / facet 件数とフォルダファイル数を 18 で整合 / 反復改善プロンプトに日本語版併記 / token radius `12` の使用場面明記 / 緑禁止理由を一文で説明。SSOT 化により行数約 1195 → 約 555 行（行ベース約 -54%）。 |
| 0.3 | 2026-05-14 | DR Iter2 指摘対応（Critical 0 / Major 4 / Minor 5）。Major: (M1) §3.2 検索結果 facet と §3.4 フォルダ詳細「Total files: 18」付近・§3.0 共通プリアンブルに、件数（facet / 総数 / has_more / variants_total）がすべて要求ユーザの可視範囲に限定される旨を英日併記で明示（NTFS ACL によるサーバ側フィルタ前提）/ (M2) §3.5 step-up MFA Cancel 後の状態遷移を 4 条件で定義: (a) 元の確認ダイアログも同時に閉じる, (b) 5 分グレースタイマーは更新しない, (c) 失敗カウントは増加しない, (d) フォーカスは triggering control に復帰。ESC は Cancel と同等 / (M3) §3.5 確認モーダル（Add user / Disable / Reset TOTP / 業務固有辞書編集）本文に「監査ログ（hash chain, 追記専用）に記録される」旨の英日注記を追加（抑止効果兼用）/ (M4) §3.4 「View evidence」と §3.6 EvidenceModal に、表示スニペットが要求ユーザの可視範囲に限定され 200 字抜粋がサーバ側で NTFS ACL によりフィルタ済みである旨を英日併記で明示。Minor: (5) §3.5 TOTP 列をアイコンのみ表示に変更し、件数集計は「Security overview」別タブに分離（攻撃面隠蔽）/ (6) §3.1 ロックアウト時間文言を「14 minutes」から「approximately 15 minutes」（5 分丸め）に変更し正確なタイマー状態の漏洩を抑止 / (7) §3.0 403 統一文言を "view this resource" → "view this page or resource, if it exists" に変更（存在断定回避、AC-01.3 整合、英日同期）/ (8) §5.4 公開ギャラリー警告に「業務 SSO 配下の専用 Stitch アカウント」「社内 VPN 経由のみアクセス」のネットワーク境界条件を追加 / (9) §3.6 token table の Tips に、focus-ring の outline-offset を dark mode 派生時にも 2px に維持する旨を追記。出典 v0.7 維持・SSOT 構造維持。 |
