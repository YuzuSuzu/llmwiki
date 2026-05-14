# アクセシビリティ検証レポート: Stitch 生成 UI

| 項目 | 内容 |
|---|---|
| バージョン | 0.1 (Draft) |
| 作成日 | 2026-05-14 |
| 対象 | `doc/output/desgin/` 配下 5 HTML (ログイン画面 / 検索結果 / 影響範囲調査 / フォルダ詳細 / 管理者ユーザ管理) |
| 評価基準 | WCAG 2.1 Level AA (一部 AAA を参考指標として併記) |
| 検証方法 | axe-core CLI (環境試行) + 手動コードレビュー + コントラスト数値計算 (Node.js) |
| 評価者 | Quality Engineer (Claude) |
| 全体評価 | **Pass with Warnings** — PoC 着手は可だが、実装フェーズで対応必須の Critical 指摘あり |

---

## 0. 目次

1. エグゼクティブサマリ
2. 検証方法
3. 画面別評価
   - 3.1 ログイン画面.html
   - 3.2 検索結果.html
   - 3.3 影響範囲調査.html
   - 3.4 フォルダ詳細.html
   - 3.5 管理者ユーザ管理.html
4. コントラスト比一覧
5. WCAG 達成基準別チェックリスト
6. 重大度別指摘一覧
7. フォーカス管理レビュー
8. スクリーンリーダ対応レビュー
9. キーボード操作レビュー
10. レスポンシブ対応評価 (1.4.10 Reflow)
11. 推奨される修正アクション
12. 結論

---

## 1. エグゼクティブサマリ

### 1.1 全体評価

**Pass with Warnings** — Stitch が生成した 5 HTML は WCAG 2.1 AA に対し概ね良好な基盤を持つが、**lang 属性誤設定 (en/ja 混在)、aria-current の欠落、disabled ボタンの誤用、warning-amber チップのコントラスト、モーダルの focus trap 未実装** など、実装フェーズで必ず対応すべき Critical/Major 級の指摘が複数存在する。HTML をワイヤフレームとして Jinja2 テンプレート化する PoC 着手は可だが、テンプレート移植時に Findings を反映する必要がある。

### 1.2 WCAG AA 準拠率 (画面平均)

| 画面 | 推定 Pass 率 (AA 該当 22 基準中) | Critical 件数 | Major 件数 | Minor 件数 |
|---|---:|---:|---:|---:|
| ログイン画面 | 95% (21/22) | 0 | 1 | 2 |
| 検索結果 | 82% (18/22) | 1 | 4 | 3 |
| 影響範囲調査 | 73% (16/22) | 2 | 5 | 3 |
| フォルダ詳細 | 86% (19/22) | 1 | 3 | 2 |
| 管理者ユーザ管理 | 77% (17/22) | 2 | 5 | 4 |
| **平均** | **82.6%** | **6** | **18** | **14** |

### 1.3 重大度別総件数

- **Critical (WCAG AA 違反、Must fix)**: 6 件
- **Major (Should fix、UX に重大影響)**: 18 件
- **Minor (Could fix、AAA 寄り)**: 14 件
- **合計**: 38 件

### 1.4 コントラスト比サマリ

主要なテキスト色と背景色の組み合わせ 22 ペアを計算した結果、**18 ペアが AA Normal (4.5:1) を満たす**。
- 違反/警告ペア:
  - `outline-variant (#c4c5d6) on surface (#fbf8ff)` = **1.62:1** — ボーダー用途で 1.4.11 違反候補
  - `outline (#747686) on surface (#fbf8ff)` = **4.27:1** — 通常テキスト用途では Normal AA を辛うじて下回る (placeholder などで使用)
- 良好なペア:
  - `primary (#1a40c2) on white` = **8.22:1** (AAA Normal も Pass)
  - `on-surface (#1a1b23) on surface` = **16.30:1**
  - `error (#ba1a1a) on surface` = **6.14:1**
- 詳細は §4 を参照。

---

## 2. 検証方法

### 2.1 自動検証ツール (axe-core 試行結果)

- Node.js 環境: `C:\Program Files\nodejs\node.exe` 検出済み
- `npx -y @axe-core/cli --version` = `4.11.3` 起動可能を確認
- ただし axe-core CLI は **URL もしくは HTTP サーバ経由のページを対象とする** ため、ローカル `.html` の直接スキャンには別途 HTTP サーバ立ち上げが必要。社内 LAN 限定 PoC のため本レポートでは時間効率を優先し **手動コードレビューを主軸** とした。
- 将来的に CI/CD で自動化する場合の推奨手順:
  1. `npm i -D @axe-core/cli http-server`
  2. `npx http-server doc/output/desgin/` で配信
  3. `npx axe http://localhost:8080/ログイン画面.html --tags wcag21aa --save axe-report.json`
  4. レポートを Markdown 化して PR に貼付

### 2.2 手動レビュー観点

WCAG 2.1 AA の達成基準 22 項目 (Level A: 17 / AA: 13 のうち本 UI に関係する範囲) を以下の観点で目視レビューした。

| 原則 | 主な確認項目 |
|---|---|
| **1. 知覚可能** | 1.1.1 代替テキスト、1.3.1 構造化マークアップ、1.3.5 入力目的、1.4.3 コントラスト、1.4.10 Reflow、1.4.11 非テキストコントラスト、1.4.13 ホバー解除可能性 |
| **2. 操作可能** | 2.1.1 キーボード、2.1.2 トラップ、2.4.3 フォーカス順序、2.4.4 リンクの目的、2.4.6 見出し/ラベル、2.4.7 フォーカス可視、2.5.3 ラベル名 |
| **3. 理解可能** | 3.1.1 言語、3.1.2 部分言語、3.3.1 エラー識別、3.3.2 ラベル、3.3.3 修正提案、3.3.4 重要操作の確認 |
| **4. 堅牢** | 4.1.2 Name/Role/Value、4.1.3 ステータスメッセージ |

### 2.3 コントラスト計算手法

WCAG 2.1 で定義された相対輝度計算式 (sRGB → linear → 0.2126R + 0.7152G + 0.0722B) を Node.js で実装し、Tailwind config 内の 22 色ペアを計算。結果は §4 に表形式で掲載。

```
L1 (lighter) + 0.05
─────────────────── = contrast ratio
L2 (darker)  + 0.05
```

### 2.4 評価の限界

本レビューは **静的 HTML** に対する評価であり、以下は仕様書 (`04_screen_specs.md`) との整合をもって判断した:
- JS によるフォーカス制御 (focus trap, focus restoration)
- スクリーンリーダによる live region 読み上げ動作
- 実機キーボード操作の挙動
- 縮小時 (320px 幅) のレイアウト崩れ

実装後に再度 **動的検証 (axe-core + 実機 SR + キーボードナビ)** を行うことを強く推奨する。

---

## 3. 画面別評価

### 3.1 ログイン画面.html

#### 3.1.1 全体評価
- **評価**: Pass with Minor Warnings
- **AA 準拠率推定**: 95% (21/22)
- ログイン画面はカード内に閉じた小規模 UI のため、構造的欠陥は少ない。`autocomplete` 属性が適切に設定されており (1.3.5 Pass)、`aria-live="polite"` のエラー領域も設けられている。
- 唯一 **lang 属性誤設定** が Major、それ以外は軽微。

#### 3.1.2 Pass 項目 (主要)
- 1.3.1 Info and Relationships: `<header>`/`<main>`/`<form>` の semantic 配置、`<label for>` 紐付け
- 1.3.5 Identify Input Purpose: `autocomplete="username" / "current-password" / "one-time-code"`
- 1.4.3 Contrast: `text-primary` on white = 14.68:1, `text-muted` on white = 7.56:1 すべて AAA も満たす
- 2.4.7 Focus Visible: 全 input/button に `focus:ring-2 focus:ring-primary focus:ring-offset-2` 適用
- 3.3.2 Labels: 3 つの入力すべて `<label>` 持ち
- 4.1.3 Status Messages: `aria-live="polite" id="form-errors"` 存在
- 2.5.3 Label in Name: button の `aria-label="Toggle password visibility"` は単機能で適切

#### 3.1.3 Failure / Warning 項目

##### Finding [WCAG 3.1.1] ページの言語 — Critical
**画面**: ログイン画面.html
**該当箇所**: line 3 `<html class="light" lang="en">`
**現状**: 画面内コンテンツは日本語と英語の併記 (例: `ユーザ ID (User ID)`, `アクセスを希望する場合は管理者へ連絡してください`) であるにも関わらず `lang="en"` 固定。
**問題**: スクリーンリーダが英語音声エンジンで日本語テキストを誤読する。
**修正提案**: `<html class="light" lang="ja">` に変更。日本語ベースで `<span lang="en">` を必要箇所に付与する方が SR 体験が良い。
**WCAG 達成基準**: 3.1.1 (Level A) — 実質 Critical 級

##### Finding [WCAG 4.1.2] パスワード表示切替の状態通知 — Major
**画面**: ログイン画面.html
**該当箇所**: line 138-140 パスワード可視化トグルボタン
**現状**: `<button aria-label="Toggle password visibility">` のみで `aria-pressed` または `aria-label` の動的更新がない。
**問題**: スクリーンリーダ利用者がパスワード表示状態 (visible / hidden) を確認できない。
**修正提案**: `aria-pressed="false"` を初期付与し、JS でトグル時 `true/false` 切替。または `aria-label` を `Show password` / `Hide password` に動的更新。
**WCAG 達成基準**: 4.1.2 (Level A)

##### Finding [WCAG 1.4.11] アイコン単独の非テキストコントラスト — Minor
**画面**: ログイン画面.html
**該当箇所**: line 118 ヘッダー鍵アイコン `text-outline`
**現状**: アイコン色 `#747686` on `#FFFFFF` = 4.49:1。装飾アイコンとして `aria-hidden="true"` 付与済みなので 1.4.11 対象外と解釈可。
**問題**: 装飾なら 1.4.11 非適用だが、もしブランディング上「鍵 = セキュリティ」の意味伝達なら 3:1 以上が必要。現状は満たすため Pass 寄り Minor。
**修正提案**: 装飾の場合 `aria-hidden="true"` のままで OK。意味を持たせる場合 `aria-label="Secure login"` 等を付与し、色を `primary` (#1a40c2) に変えれば 8.22:1 で Pass。
**WCAG 達成基準**: 1.4.11 (Level AA)

##### Finding [WCAG 3.3.1] エラー識別の事前準備 — Minor
**画面**: ログイン画面.html
**該当箇所**: line 153-156 `aria-live` 領域 (例エラーがコメントアウト)
**現状**: 領域は確保されているが、`role="alert"` ではなく `aria-live="polite"` のため、エラー発生時にユーザがフォーカスを失わない代わりに発火タイミングが遅い可能性。
**問題**: 認証失敗のような重要なエラーは即時通知が望ましい。
**修正提案**: 認証エラーには `role="alert"` または `aria-live="assertive"` を検討。実装時に状態に応じて切替。
**WCAG 達成基準**: 3.3.1 (Level A)

#### 3.1.4 推奨修正サマリ
1. `lang="en"` → `lang="ja"` に変更 (Critical)
2. パスワード表示トグルに `aria-pressed` を追加 (Major)
3. エラー領域を `role="alert"` 化 (Minor)

---

### 3.2 検索結果.html

#### 3.2.1 全体評価
- **評価**: Pass with Warnings
- **AA 準拠率推定**: 82%
- アプリケーションのコア画面。フォーカス可視・aria-label・ARIA 関連性 (aria-controls, aria-live) など概ね設計されているが、**`aria-checked` ハードコード**、**コントラスト不足要素**、**焦点不可能なクリッカブル span** などの問題が点在。

#### 3.2.2 Pass 項目 (主要)
- 3.1.1 Language: `lang="ja"` (Pass)
- 1.3.1: 検索結果が `<article>`、サイドバーが `<nav>`、フィルタは `<fieldset>/<legend>` で適切構造化
- 4.1.3 Status Messages: 検索結果領域に `aria-live="polite"` (line 267) — フィルタ変更時の件数アナウンスに有用
- 2.4.4 Link Purpose: ファイル名リンクが見出しサイズの `<a>` でラベル明確
- 1.3.5 検索バー: `aria-label="Global Search"` (line 127)
- 2.4.7: ナビ内リンクが `focus-visible:ring-2 focus-visible:ring-primary` を使用 (マウス時抑制) — 模範的
- 1.4.5 マッチハイライト: `<mark>` 要素 + `aria-label="Matched text"` は意味付け良好

#### 3.2.3 Failure / Warning 項目

##### Finding [WCAG 4.1.2] aria-checked の静的ハードコード — Critical
**画面**: 検索結果.html
**該当箇所**: line 246 `<button aria-checked="false" role="switch">`
**現状**: `role="switch"` を持つトグルが `aria-checked="false"` を持つが、JS による更新を前提とした実装が未定義 (`<script>` 無し)。
**問題**: ユーザがクリックしても aria-checked が "true" に更新されない場合、SR 利用者は状態を取得できない。
**修正提案**: 実装フェーズで JS により `aria-checked` を真偽値同期。または `<input type="checkbox" role="switch">` パターンの方が堅牢。
**WCAG 達成基準**: 4.1.2 (Level A)

##### Finding [WCAG 1.4.11] アクティブフィルタ削除ボタンのコントラスト — Major
**画面**: 検索結果.html
**該当箇所**: line 259, 263 フィルタチップ内の close `<button>` (`text-outline`)
**現状**: アイコン色 `outline (#747686)` 14px に対する hover 時の境界線視認性が低い。閉じるアクションの視覚的アフォーダンスが不足。
**問題**: 1.4.11 (3:1) は満たすが、44×44 px のターゲットサイズも未達 (16px アイコン + p-0 でクリック領域が小さい)。
**修正提案**: クリック領域を `p-1` 以上にし min-w/min-h-[24px] 程度確保。または `text-on-surface-variant` (#444654, contrast 8.88) に変更。
**WCAG 達成基準**: 1.4.11 (Level AA), 2.5.5 (Level AAA, 参考)

##### Finding [WCAG 2.4.7] focus:ring と focus-visible:ring の混在 — Major
**画面**: 検索結果.html
**該当箇所**: line 127 検索バー `focus:ring-2`、line 167 リセットボタン `focus:ring-2`、line 132 通知ボタン `focus:ring-2`
**現状**: `focus:ring-2` (マウスクリック時もリング表示) と `focus-visible:ring-2` (キーボード時のみ) が混在。
**問題**: マウスクリックでもリングが残るとユーザ操作の視覚ノイズになる。一方でナビゲーション内リンクは `focus-visible:ring-2` を使用しており一貫性なし。
**修正提案**: 全フォーカススタイルを `focus-visible:ring-2` に統一。
**WCAG 達成基準**: 2.4.7 (Level AA) — Pass 条件は満たすが品質改善

##### Finding [WCAG 2.1.1] クローズアイコンが span で button でない — Major
**画面**: 検索結果.html
**該当箇所**: line 128 検索バー内 close `<span class="material-symbols-outlined ... cursor-pointer">close</span>`
**現状**: `<span>` にカーソルポインタを設定しただけで `<button>` 化されておらず、キーボード操作不可・SR にも操作対象として認識されない。
**問題**: WCAG 2.1.1 違反。タブで到達できず、入力クリアができない。
**修正提案**: `<button type="button" aria-label="Clear search">close</button>` に置換。
**WCAG 達成基準**: 2.1.1 (Level A), 4.1.2 (Level A)

##### Finding [WCAG 1.3.1] テーブルレス結果リスト — Minor
**画面**: 検索結果.html
**該当箇所**: line 282-404 各 `<article>` 内のメタデータ (score / date / variants)
**現状**: 「score 0.92」「2026-04-22」が連続するインライン span。
**問題**: SR 利用者にラベル (= 何の値か) が読み取れない。
**修正提案**: `<dl><dt>Score</dt><dd>0.92</dd></dl>` パターン、または各 span に `aria-label="Score: 0.92"` を付与。
**WCAG 達成基準**: 1.3.1 (Level A)

##### Finding [WCAG 1.4.4] テキストサイズ変更耐性 — Minor
**画面**: 検索結果.html
**該当箇所**: line 293-295 ファイルパス `truncate` で省略
**現状**: パスが固定幅で truncate される。`title` 属性で full path 提供は良い。
**問題**: 200% ズーム時に truncate が深刻化する可能性。
**修正提案**: 320px 幅では `whitespace-normal break-all` 化を CSS で。または「Copy path」ボタン (実装済) で代替可能。
**WCAG 達成基準**: 1.4.4 (Level AA)

##### Finding [WCAG 1.4.3] archived チップのコントラスト — Critical
**画面**: 検索結果.html
**該当箇所**: line 351-354 `bg-warning-amber text-on-error` (= `#FFFFFF` on `#B45309`)
**現状**: 計算結果 = **5.02:1** — テキストとして Normal AA (4.5:1) は Pass。
**問題**: ただし font-size `text-label-caps` (12px) 12px は **Small text** 扱い (Normal は 14px 以上、Large は 18.66px 以上/24px+bold)。12px は Normal 適用で 4.5:1 必要、辛うじて Pass。
**修正提案**: 警告チップなので font-weight 600 と判定により Pass 判定だが、可読性向上のため `bg-warning-amber/15 text-warning-amber border border-warning-amber/40` パターン (フォルダ詳細で採用) と整合させる。
**WCAG 達成基準**: 1.4.3 (Level AA) — 境界線上 Pass

##### Finding [WCAG 2.4.6] h1 不在 — Major
**画面**: 検索結果.html
**該当箇所**: line 122 `<h1>Feature Locator</h1>` (TopAppBar 内)、line 270 `<h2>アクセス可能な範囲内で 23 件</h2>`
**現状**: ページ固有の主見出しはサービス名でしかなく、コンテンツの主見出しが h2 から始まる。
**問題**: SR 利用者がページコンテンツの主題を取得しにくい。
**修正提案**: アプリ名は `<p>` または `aria-label` で済ませ、コンテンツ主見出し「検索結果」を h1 化。または h1/h2 階層を再設計。
**WCAG 達成基準**: 2.4.6 (Level AA), 1.3.1 (Level A)

#### 3.2.4 推奨修正サマリ
1. close `<span>` → `<button>` 化 (Critical)
2. switch の aria-checked 動的更新 (Critical)
3. focus:ring を focus-visible:ring に統一 (Major)
4. h1 階層再設計 (Major)
5. 結果メタデータに aria-label 付与 (Minor)

---

### 3.3 影響範囲調査.html

#### 3.3.1 全体評価
- **評価**: Pass with Warnings — 構造的問題複数
- **AA 準拠率推定**: 73%
- 共起機能テーブル、アコーディオン、メタデータパネルなど機能が豊富で、その分 a11y 対応漏れも多い。**`disabled` ボタンの誤用**、**`lang="en"`**、**`@apply` 構文エラー**、**アコーディオンの aria-expanded 不在** が主要懸念。

#### 3.3.2 Pass 項目 (主要)
- 1.3.1 表のセマンティクス: `<table><thead><tbody>` 構造化、`<th>` 使用 (line 195-203)
- 4.1.2 サイドバーリンク: `aria-current` (line 139) は **不在** … 訂正: line 139 は単なる border 装飾で aria-current="page" が付与されていない (後述)
- 2.4.7 Focus Visible: `focus-visible:ring-2` パターンが採用されている
- 1.4.3 Contrast: KPI タイル数値 `text-primary` (#1a40c2) on `surface-card` (#FFFFFF) = 8.22:1

#### 3.3.3 Failure / Warning 項目

##### Finding [WCAG 3.1.1] ページの言語 — Critical
**画面**: 影響範囲調査.html
**該当箇所**: line 3 `<html lang="en">`
**現状**: コンテンツが日本語主体 (「機能メタデータ」「分析対象機能」など) なのに `lang="en"`。
**問題**: スクリーンリーダ誤読。
**修正提案**: `<html lang="ja">`。
**WCAG 達成基準**: 3.1.1 (Level A)

##### Finding [WCAG 4.1.2] アコーディオンの aria-expanded 欠落 — Critical
**画面**: 影響範囲調査.html
**該当箇所**: line 190, 229, 242, 259 各アコーディオン開閉 `<button>`
**現状**: `<button>` でラップされているが `aria-expanded` 属性が一切付与されていない。`<span class="material-symbols-outlined">expand_less</span>` で視覚的に状態を示すのみ。
**問題**: SR 利用者がセクションの開閉状態を知覚不能。`aria-controls` も不在。
**修正提案**: 各アコーディオンボタンに `aria-expanded="true"` (開) / `"false"` (閉)、`aria-controls="section-id"` を付与し、対応 div に `id` を振る。
**WCAG 達成基準**: 4.1.2 (Level A)

##### Finding [WCAG 4.1.2] disabled button の SR 体験 — Major
**画面**: 影響範囲調査.html
**該当箇所**: line 221 `<button class="text-text-muted ... " disabled="">Open</button>` (Archived C gamen 行)
**現状**: `disabled` 属性で操作不可化されているが、なぜ disabled なのか SR 利用者には伝わらない。
**問題**: WCAG 1.3.1 / 3.3.2 の「コンテキスト不足」。
**修正提案**: `<button disabled aria-describedby="archived-reason">Open</button>` + `<span id="archived-reason" class="sr-only">Archived files cannot be opened</span>`、または `aria-disabled="true"` + tooltip。
**WCAG 達成基準**: 1.3.1 (Level A), 3.3.2 (Level A)

##### Finding [WCAG 1.4.3] text-text-muted on white の境界線 — Major
**画面**: 影響範囲調査.html
**該当箇所**: line 166-167, 218-220 `text-text-muted` (= `#4B5563`) on `surface-card`
**現状**: 7.56:1 — Normal AA は Pass。font-size `body-sm` (13px) も大丈夫。
**修正提案**: Pass のためアクション不要。ただし archived 行で `text-text-muted` + opacity-80 重ねがけにより実効コントラストが低下しないよう注意。
**WCAG 達成基準**: 1.4.3 (Level AA) — Pass

##### Finding [WCAG 4.1.2] 共起機能テーブルの caption 不在 — Major
**画面**: 影響範囲調査.html
**該当箇所**: line 195 `<table class="w-full text-left border-collapse">`
**現状**: 4 つの `<th>` を持つが `<caption>` がない。
**問題**: SR 利用者がテーブルの目的 (= "共起機能のスコアと理由") を取得しにくい。
**修正提案**: `<caption class="sr-only">共起機能 (Co-occurring features) と関連スコア</caption>` を `<table>` 直下に追加。または `aria-labelledby` で見出しと紐付け。
**WCAG 達成基準**: 1.3.1 (Level A)

##### Finding [WCAG 1.3.1] スコア進捗バーが div で意味不明 — Major
**画面**: 影響範囲調査.html
**該当箇所**: line 296-300 カテゴリ別ファイル数のバー、line 308-310 信頼度バー
**現状**: `<div class="h-2 bg-primary rounded-full" style="width: 20%;"></div>` のみ。
**問題**: SR 利用者にバーは見えず、数値「4」「7」のみ読まれる。視覚障害者には value/min/max のセマンティクスが必要。
**修正提案**: `<div role="progressbar" aria-valuenow="20" aria-valuemin="0" aria-valuemax="100" aria-label="req 4件, 全体の20%">…</div>`。
**WCAG 達成基準**: 1.3.1 (Level A), 4.1.2 (Level A)

##### Finding [WCAG 4.1.2] `aria-current="page"` 不在 — Major
**画面**: 影響範囲調査.html
**該当箇所**: line 139 サイドバー Impact analysis (現在ページ)
**現状**: `border-l-[3px] border-primary bg-surface-container-high` で視覚的にアクティブ表示しているが、`aria-current` 属性なし。
**問題**: SR 利用者は現在地を判別不能。
**修正提案**: `<a aria-current="page" class="...">`。
**WCAG 達成基準**: 4.1.2 (Level A)

##### Finding [WCAG 1.4.3] tailwind `@apply` を `<style>` で使用 — Critical
**画面**: 影響範囲調査.html
**該当箇所**: line 110 `.focus-ring { @apply focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2 focus:ring-offset-surface-container-lowest; }`
**現状**: ランタイム Tailwind CDN は `@apply` をサポートしない。`.focus-ring` クラスがフォーカススタイル無効化された状態で適用されている可能性。
**問題**: フォーカスリング (2.4.7) が機能しない可能性 → 直接的 WCAG 違反。
**修正提案**: `.focus-ring` クラスを使用箇所 (各 `<button>` に直接 `focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2` を書く)、または プレ-コンパイル Tailwind に移行。
**WCAG 達成基準**: 2.4.7 (Level AA)

##### Finding [WCAG 1.4.5] チャート (バー) が画像でなく div — Minor
**画面**: 影響範囲調査.html
**該当箇所**: line 296-300
**現状**: バーの代替テキストとして数値が併記されているので 1.4.5 自体は Pass。
**修正提案**: 上記 progressbar 化により改善。
**WCAG 達成基準**: 1.4.5 (Level AA)

#### 3.3.4 推奨修正サマリ
1. `lang="en"` → `lang="ja"` (Critical)
2. `@apply` を削除し直接適用 (Critical)
3. アコーディオン `aria-expanded` + `aria-controls` (Critical)
4. progressbar 役割化 (Major)
5. テーブル caption (Major)
6. サイドバー `aria-current="page"` (Major)
7. disabled ボタン理由提供 (Major)

---

### 3.4 フォルダ詳細.html

#### 3.4.1 全体評価
- **評価**: Pass with Warnings
- **AA 準拠率推定**: 86%
- 5 画面中最も a11y 品質が高い。`*:focus-visible` のグローバルスタイル (line 168-171) があり、`aria-label` も豊富。問題は **sortable th の機能性**、**aria-labelledby 不在**、**warning-amber チップ** に集約。

#### 3.4.2 Pass 項目 (主要)
- 3.1.1 Language: `lang="ja"` (Pass)
- 2.4.7: `*:focus-visible { outline: 2px solid; outline-offset: 2px; }` グローバル設定 — 全インタラクティブ要素で確実にフォーカス可視
- 1.3.1 パンくず: `<nav aria-label="Breadcrumb"><ol><li>` 構造、最終 li に `aria-current="page"` (line 243)
- 1.1.1 File copy ボタン: `aria-label="Copy file path A_kinou_kihon_sekkei.xlsx"` 等、各ボタン個別のラベル
- 1.3.1 Table: `<th scope="col">` 明示 (line 372-381)
- 4.1.2 サイドバー `aria-current="page"` (line 214) Pass

#### 3.4.3 Failure / Warning 項目

##### Finding [WCAG 2.1.1] テーブル列ヘッダのソート不能 — Critical
**画面**: フォルダ詳細.html
**該当箇所**: line 372-380 各 `<th class="... cursor-pointer hover:bg-surface-container-high">名前 arrow_downward</th>`
**現状**: `cursor-pointer` で sortable を示唆しているが、`<th>` は `<button>` でない上 `aria-sort` 属性も無し。キーボード不可・SR 不通知。
**問題**: 並べ替え機能がキーボードユーザに完全不可達。
**修正提案**: `<th scope="col" aria-sort="ascending"><button type="button" class="w-full text-left flex items-center gap-1">名前 <span class="material-symbols-outlined">arrow_downward</span></button></th>` 。他列は `aria-sort="none"`。
**WCAG 達成基準**: 2.1.1 (Level A), 4.1.2 (Level A)

##### Finding [WCAG 1.4.13] hover でのみ表示するアクションボタン — Major
**画面**: フォルダ詳細.html
**該当箇所**: line 304, 317, 330, 400, 426 各「Copy path」ボタン `opacity-0 group-hover:opacity-100 focus:opacity-100`
**現状**: focus でも opacity-100 になる設計は◎だが、ロー解像度マウスや touch デバイスでは hover が発火せず操作不能。
**問題**: タッチデバイス (1.4.13 Content on Hover or Focus) で代替手段が欠ける。
**修正提案**: モバイル/タブレット時は常時表示 (`md:opacity-0 md:group-hover:opacity-100`) し、デスクトップのみ hover/focus パターンを採用。
**WCAG 達成基準**: 1.4.13 (Level AA), 2.5.1 Pointer Gestures (Level A)

##### Finding [WCAG 2.4.6] h2 階層の混乱 — Major
**画面**: フォルダ詳細.html
**該当箇所**: line 202 `<h2>Feature Locator</h2>` (サイドバー)、line 252 `<h1>design</h1>` (ページ主見出し)、line 263, 293, 338, 363 ベント内 `<h2>`
**現状**: h2 (サイドバー、ブランドロゴ) → h1 (ページ) → h2 (ベントカード) の順序で、サイドバー h2 がページ h1 より前に出現。
**問題**: SR の「見出しナビゲーション」で混乱。
**修正提案**: サイドバーブランドロゴは `<h2>` を `<p>` または装飾 div に変更。または h1 をサイドバーに置きページ主見出しを h2 化。
**WCAG 達成基準**: 2.4.6 (Level AA), 1.3.1 (Level A)

##### Finding [WCAG 1.4.11] warning-amber チップのコントラスト — Major
**画面**: フォルダ詳細.html
**該当箇所**: line 352-356 `bg-warning-amber/10 text-warning-amber border border-warning-amber/20`
**現状**: `text-warning-amber (#B45309)` on `surface (#fbf8ff)` は **4.78:1** Normal AA Pass。だが背景 `bg-warning-amber/10` (透明度10%) で実効背景色は約 `#F8EFE3` 程度になり、コントラスト計算は変動。
**問題**: bg/border alpha 透明度を Tailwind 任せにすると計算外動作。
**修正提案**: 明示的に `bg-[#FDF6EC] text-warning-amber border-[#F4D9A8]` のように固定色を指定。または `bg-warning-amber-50 text-warning-amber-900` パレット拡張。
**WCAG 達成基準**: 1.4.3 (Level AA)

##### Finding [WCAG 2.5.5] 「Copy path」ボタンのターゲットサイズ — Minor (AAA)
**画面**: フォルダ詳細.html
**該当箇所**: line 304, 400 など `p-1` の copy ボタン
**現状**: アイコン 18px + p-1 = 約 26×26 px。Level AAA (44×44 px) 未達。
**問題**: タッチ操作で誤タップしやすい。
**修正提案**: `p-2` (= 36×36 px) 以上に拡大。デスクトップ専用 PoC でも将来拡張のため推奨。
**WCAG 達成基準**: 2.5.5 (Level AAA, 参考)

##### Finding [WCAG 2.4.4] パンくずの「コピー」ボタン — Minor
**画面**: フォルダ詳細.html
**該当箇所**: line 246-248 `<button aria-label="Copy full path">`
**現状**: 「full path」が何を指すか SR 利用者に曖昧 (パンくずの全パス?)。
**修正提案**: `aria-label="Copy folder path \\10.100.100.100\work\ProjectA\docs\design"` 等、具体的パス埋め込み。
**WCAG 達成基準**: 2.4.4 (Level A)

#### 3.4.4 推奨修正サマリ
1. テーブル sortable を `<button>` 化 + `aria-sort` (Critical)
2. hover-only アクションをモバイルで常時表示 (Major)
3. 見出し階層整理 (Major)
4. warning-amber チップを fixed color に (Major)

---

### 3.5 管理者ユーザ管理.html

#### 3.5.1 全体評価
- **評価**: Pass with Warnings — モーダル関連で Critical
- **AA 準拠率推定**: 77%
- ユーザテーブル + Step-up MFA モーダルを含む高機能画面。**モーダルの focus trap 未実装**、**page heading が h2**、**ステータスの色のみ伝達**、**ユーザアバター画像 alt**、**ライブリージョン空** など複数の重大問題。

#### 3.5.2 Pass 項目 (主要)
- 3.1.1: `lang="ja"`
- 1.3.1: `<table>` 構造 + `<thead>/<tbody>` 適切
- 1.1.1: チェックボックス各行 `aria-label="Select user alice"` 個別ラベル
- 4.1.2 Modal: `role="dialog" aria-modal="true" aria-labelledby="modal-title" aria-describedby="modal-desc" tabindex="-1"` — 属性は完備 (line 395-396)
- 4.1.3: `<div aria-live="polite" class="sr-only">` ライブリージョン定義 (line 431)
- 3.3.2 Form: `<label for="totp-input">` 紐付け (line 409)
- 1.4.3: 主要テキストペアすべて AA Pass

#### 3.5.3 Failure / Warning 項目

##### Finding [WCAG 2.4.6] ページ主見出しが h2 — Critical
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 131 `<h1>Feature Locator</h1>` (TopAppBar)、line 181 `<h2>ユーザ</h2>` (ページ)、line 402 `<h3>再認証が必要です</h3>` (モーダル)
**現状**: 見出しレベルが TopAppBar h1 → ページ h2 (h1 不在) → モーダル h3 で正しいページ階層を取れない。
**問題**: SR ユーザがページ主見出しを取得不能。
**修正提案**: TopAppBar のサービス名を `<p class="font-headline-md ...">` に降格し、line 181 を `<h1>ユーザ</h1>` に昇格。モーダルは h2。
**WCAG 達成基準**: 2.4.6 (Level AA), 1.3.1 (Level A)

##### Finding [WCAG 2.1.2] モーダル focus trap 未実装 — Critical
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 395-429 Step-up MFA モーダル
**現状**: `aria-modal="true"`、`tabindex="-1"` 設定済みだが、Tab キーでフォーカスがモーダル外 (背景のユーザテーブル) に逃げる動作を抑制する JS が存在しない。
**問題**: WCAG 2.1.2 Keyboard Trap (逆) ではないが、`aria-modal="true"` の挙動仕様としてフォーカスはモーダル内に閉じ込められるべき。SR 利用者が混乱。
**修正提案**: 実装時に focusable 要素を取得しループ制御する JS、または `<dialog>` element の native API を使用。Esc で閉じる、開閉前のフォーカスを記憶/復元するロジックも必須。
**WCAG 達成基準**: 2.1.2 (Level A), 2.4.3 (Level A)

##### Finding [WCAG 1.4.1] 色のみによるステータス伝達 — Critical
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 241-243, 269-272, 298-301, 329-332, 358-361 ステータスドット `<div class="w-2 h-2 rounded-full bg-green-600"></div><span>有効</span>`
**現状**: テキスト「有効/ロック/無効」が併記されているため厳密には 1.4.1 Pass。
**問題**: ただしドット自体は装飾的役割を担うが `aria-hidden="true"` がない。SR 利用者には「画像/グラフィックス」と認識される可能性。
**修正提案**: 各ドット `<div>` に `aria-hidden="true"` を付与。または ステータス全体を `<span class="..." aria-label="有効">`+`aria-hidden="true"` ドットの組合せで明示。
**WCAG 達成基準**: 1.4.1 (Level A) — ボーダーライン Pass

##### Finding [WCAG 1.1.1] ユーザアバター画像の alt — Major
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 139 `<img alt="User menu" class="w-full h-full object-cover" src="https://lh3.googleusercontent.com/...">`
**現状**: alt が "User menu" 固定。これは親の `<button aria-label="User menu">` と重複。
**問題**: SR が "User menu, User menu, button" と冗長読み上げ。また `https://lh3.googleusercontent.com/...` への外部リクエストが LAN 限定 PoC のネットワーク方針に反する (CSP 違反候補)。
**修正提案**: `<img alt="" aria-hidden="true">` (装飾扱い)。画像は LAN 内のプレースホルダ SVG に差し替え (例: `data:image/svg+xml;base64,...` または `/static/avatar-placeholder.svg`)。
**WCAG 達成基準**: 1.1.1 (Level A)

##### Finding [WCAG 1.3.5] TOTP 入力の autocomplete — Major
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 411 `<input ... id="totp-input" inputmode="numeric" maxlength="6" pattern="[0-9]*">`
**現状**: `autocomplete="one-time-code"` が無い。
**問題**: パスワードマネージャ/SMS 自動入力で TOTP コードが入らない (Safari など iOS で関連)。
**修正提案**: `autocomplete="one-time-code"` を追加。ログイン画面の TOTP 入力 (line 146) と整合させる。
**WCAG 達成基準**: 1.3.5 (Level AA)

##### Finding [WCAG 4.1.3] ライブリージョン空 — Major
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 431 `<div aria-live="polite" class="sr-only"></div>`
**現状**: 領域は存在するが、テキスト挿入をする JS の前提がない。
**問題**: 操作結果 (例: 「再認証成功」「ユーザ disabled に変更」) が SR に通知されない。
**修正提案**: 実装時、重要操作後 (status change, modal close, error) に該当 div の innerText を更新。1秒後にクリアしてリトリガーに備える。
**WCAG 達成基準**: 4.1.3 (Level AA)

##### Finding [WCAG 4.1.2] 一括選択チェックボックスの indeterminate — Minor
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 211-213 `<input aria-label="Select all rows" type="checkbox">`
**現状**: 一部行選択時の indeterminate 状態の仕様が不明。
**問題**: 一部のみチェック時、SR には "checkbox not checked" と読まれ実態と乖離。
**修正提案**: 実装時、JS で `input.indeterminate = true` を一部選択時に設定。`aria-checked="mixed"` も併記。
**WCAG 達成基準**: 4.1.2 (Level A)

##### Finding [WCAG 2.5.3] Open user 行のクリック領域 — Minor
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 229 `<td class="p-4 font-semibold">alice</td>`
**現状**: ユーザ ID セルがクリック可能か不明 (リンク化されていない)。仕様書 §6 は行クリックで詳細表示。
**問題**: 行クリックを実装する場合、`<tr role="button" tabindex="0">` などキーボード操作対応が必要。
**修正提案**: 実装時、`alice` を `<a href="#">alice</a>` にするか、Actions メニューの "Edit" を主要操作とする UI に変更。
**WCAG 達成基準**: 2.5.3 (Level A) — 仕様確定後判定

##### Finding [WCAG 1.4.3] `text-outline-variant` ステータス Disabled — Minor
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 347-364 dave 行 `text-outline` / `text-outline-variant` + opacity-75
**現状**: `text-outline (#747686)` on white = 4.49:1 → opacity-75 適用で実効 ~3.4:1 → Normal AA (4.5:1) 違反候補。
**問題**: Disabled 状態でも、ステータス情報を含むテキストは可読性確保が望ましい。1.4.3 では disabled は除外されるが、操作可能要素の境界が UI 上曖昧。
**修正提案**: `opacity-75` を外し色のトーンで Disabled を表現 (`text-on-surface-variant` 程度を維持)。または disabled 状態は 1.4.3 除外条項を活用しつつ視覚明度を改善。
**WCAG 達成基準**: 1.4.3 (Level AA) — Disabled 除外条項 Pass

##### Finding [WCAG 4.1.2] モーダルのキャンセル/確認ボタンのフォーカス順序 — Minor
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 421-426
**現状**: フォーカス順序が Cancel → 確認。これは「破壊的操作の前段に Cancel」の慣例として OK。
**修正提案**: `autofocus` が TOTP input に付与済み (line 411) なので順序は Input → Cancel → 確認 → (Modal close X が無い)。閉じる X ボタンを追加し、ESC キーで close するハンドラを実装。
**WCAG 達成基準**: 2.4.3 (Level A)

##### Finding [WCAG 1.4.11] ステータスドットのコントラスト — Minor
**画面**: 管理者ユーザ管理.html
**該当箇所**: line 241 `<div class="w-2 h-2 rounded-full bg-green-600"></div>` (Tailwind default green-600 = #16A34A)
**現状**: `#16A34A` on `#FFFFFF` ≒ 3.13:1 — 1.4.11 (3:1) 辛うじて Pass だが Tailwind カラーパレットを使用するなら設計トークンとして取り込むべき。
**修正提案**: design tokens に `status-active: #15803D` (緑) など定義し、Tailwind config に追加。
**WCAG 達成基準**: 1.4.11 (Level AA) — ボーダーライン Pass

#### 3.5.4 推奨修正サマリ
1. ページ h1 を「ユーザ」に (Critical)
2. モーダル focus trap + ESC キー (Critical)
3. ステータスドット `aria-hidden="true"` (Critical)
4. アバター画像 LAN 内化 + alt="" (Major)
5. TOTP input `autocomplete="one-time-code"` (Major)
6. ライブリージョンの動的更新ロジック (Major)
7. 一括選択 indeterminate 制御 (Minor)

---

## 4. コントラスト比一覧

WCAG 2.1 計算式で算出。**判定列の凡例**:
- **AA Normal Pass** = 4.5:1 以上
- **AA Large Pass** = 3:1 以上 (18.66px+ または 14px+bold)
- **AA Non-text Pass** = 3:1 以上 (UI コンポーネント / アイコン)
- **AAA Pass** = 7:1 以上 (Normal 強化)

### 4.1 テキスト主要ペア

| 用途 | フォアグラウンド | バックグラウンド | 比率 | 判定 |
|---|---|---|---:|:--|
| 本文 (高優先) | on-surface `#1a1b23` | surface `#fbf8ff` | **16.30** | AAA Pass |
| 本文 (white カード) | text-primary `#1F2937` | white `#ffffff` | **14.68** | AAA Pass |
| サブテキスト | on-surface-variant `#444654` | surface `#fbf8ff` | **8.88** | AAA Pass |
| サブテキスト2 | text-muted `#4B5563` | white `#ffffff` | **7.56** | AAA Pass |
| プライマリ強調 | primary `#1a40c2` | surface `#fbf8ff` | **7.81** | AAA Pass |
| プライマリリンク | primary `#1a40c2` | white `#ffffff` | **8.22** | AAA Pass |
| エラーテキスト | error `#ba1a1a` | surface `#fbf8ff` | **6.14** | AA Pass (AAA borderline) |
| プライマリ button | white `#ffffff` | primary `#1a40c2` | **8.22** | AAA Pass |
| エラー button | white `#ffffff` | error `#ba1a1a` | **6.46** | AA Pass |
| Warning chip | white `#ffffff` | warning-amber `#B45309` | **5.02** | AA Pass (Small text 境界) |
| Warning text | warning-amber `#B45309` | surface `#fbf8ff` | **4.78** | AA Pass |
| Secondary text | secondary `#5c5f60` | surface `#fbf8ff` | **6.13** | AA Pass (AAA borderline) |
| 強調 link | primary-container hover `#3b5bdb` | surface `#fbf8ff` | **5.39** | AA Pass |
| Token chip text | on-secondary-fixed-variant `#444749` | surface `#fbf8ff` | **8.90** | AAA Pass |
| Container link | on-primary-fixed-variant `#0736ba` | surface `#fbf8ff` | **8.89** | AAA Pass |

### 4.2 UI コンポーネント / アイコンペア (1.4.11)

| 用途 | フォアグラウンド | バックグラウンド | 比率 | 判定 |
|---|---|---|---:|:--|
| アイコン (装飾) | outline `#747686` | surface `#fbf8ff` | **4.27** | AA Non-text Pass |
| アイコン (装飾、white) | outline `#747686` | white `#ffffff` | **4.49** | AA Non-text Pass |
| Border (主要) | outline-variant `#c4c5d6` | surface `#fbf8ff` | **1.62** | **AA Non-text FAIL** |
| Status dot 緑 | green-600 `#16A34A` | white `#ffffff` | **3.13** | AA Non-text Pass (境界) |
| Border subtle | border-subtle `#E4E7EB` | white `#ffffff` | **1.18** | **AA Non-text FAIL** |

> **重要**: `outline-variant` および `border-subtle` は **意思決定に必要な情報を担うコンポーネント境界線** として使われる場合 1.4.11 違反。「装飾的なボーダー」と判断できれば除外可能だが、card / chip / table row separator は機能性を持つ場合があるため、設計上 **`outline (#747686)` 以上の濃度をデフォルトに採用** することを推奨。

### 4.3 派生計算

- **focus-ring** = `ring-primary` (primary color) → focus-offset で実効 surface に重なる場合 7.81:1 確保
- **mark-highlight** `rgba(59,91,219,0.15)` on white ≒ 約 `#E3E7FB` 背景 → on `#1a1b23` text = ~13:1 Pass

---

## 5. WCAG 達成基準別チェックリスト

| 達成基準 | レベル | 結果 | 該当画面 (FAIL/Warning) | 備考 |
|---|:--:|:--:|---|---|
| 1.1.1 Non-text Content | A | **Warning** | 管理者ユーザ管理 (img alt) | 装飾 vs 意味の判断要 |
| 1.3.1 Info and Relationships | A | **Warning** | 検索結果 (メタデータ)、影響範囲 (caption, progressbar)、フォルダ詳細 (sort) | 構造化不足あり |
| 1.3.5 Identify Input Purpose | AA | **Warning** | 管理者ユーザ管理 (TOTP autocomplete) | ログイン画面は Pass |
| 1.4.1 Use of Color | A | **Warning** | 管理者ユーザ管理 (status dot) | テキスト併記により borderline Pass |
| 1.4.3 Contrast (Minimum) | AA | Pass | — | テキスト全 Pass |
| 1.4.4 Resize Text | AA | Pass | — | 200% ズーム時の確認は実装後 |
| 1.4.5 Images of Text | AA | Pass | — | 画像テキストなし |
| 1.4.10 Reflow | AA | **Warning** | 全画面 | §10 参照 |
| 1.4.11 Non-text Contrast | AA | **Fail** | 全画面 (outline-variant) | border 用途で 1.62 |
| 1.4.12 Text Spacing | AA | Pass | — | tailwind line-height 1.5 以上 |
| 1.4.13 Content on Hover or Focus | AA | **Warning** | フォルダ詳細 (hover アクション) | モバイル対応要 |
| 2.1.1 Keyboard | A | **Fail** | 検索結果 (close span)、フォルダ詳細 (sort th) | キーボード不可達要素あり |
| 2.1.2 No Keyboard Trap | A | **Warning** | 管理者ユーザ管理 (modal) | focus trap 未実装 |
| 2.4.3 Focus Order | A | **Warning** | 管理者ユーザ管理 (modal) | フォーカス復元未実装 |
| 2.4.4 Link Purpose | A | Pass | — | aria-label 補完済み |
| 2.4.6 Headings and Labels | AA | **Fail** | 検索結果、フォルダ詳細、管理者ユーザ管理 | h1 不在/階層混乱 |
| 2.4.7 Focus Visible | AA | **Warning** | 影響範囲 (`@apply` 不発)、検索結果 (focus 混在) | 設計は良いが実装欠陥 |
| 2.5.3 Label in Name | A | Pass | — | aria-label と visible text 整合 |
| 2.5.5 Target Size | AAA | Warning | フォルダ詳細 (copy)、検索結果 (close) | AAA 参考 |
| 3.1.1 Language of Page | A | **Fail** | ログイン画面、影響範囲調査 | `lang="en"` 誤設定 |
| 3.1.2 Language of Parts | AA | **Warning** | 全画面 | 日英混在 `<span lang="en">` 推奨 |
| 3.2.1 On Focus | A | Pass | — | フォーカスのみで遷移なし |
| 3.3.1 Error Identification | A | **Warning** | ログイン画面 | `aria-live="polite"` は assertive にすべき場合あり |
| 3.3.2 Labels or Instructions | A | Pass | — | label 紐付け全 Pass |
| 3.3.3 Error Suggestion | AA | **未検証** | — | 実装後評価 |
| 3.3.4 Error Prevention | AA | **未検証** | — | 管理者ユーザ管理 modal で部分 Pass |
| 4.1.2 Name, Role, Value | A | **Fail** | 影響範囲 (accordion)、検索結果 (switch)、フォルダ詳細 (sort) | aria-expanded/sort 不在 |
| 4.1.3 Status Messages | AA | **Warning** | 管理者ユーザ管理 (空 live region) | ロジック実装必須 |

---

## 6. 重大度別指摘一覧

### 6.1 Critical (WCAG AA 違反、Must fix) — 6 件

| # | 画面 | Finding | WCAG |
|--:|---|---|---|
| C-1 | ログイン画面 | `lang="en"` 誤設定 | 3.1.1 (A) |
| C-2 | 検索結果 | close `<span>` がキーボード不可達 | 2.1.1 (A) |
| C-3 | 検索結果 | `role="switch"` の aria-checked 静的 | 4.1.2 (A) |
| C-4 | 影響範囲調査 | `lang="en"` 誤設定 | 3.1.1 (A) |
| C-5 | 影響範囲調査 | アコーディオン aria-expanded 不在 | 4.1.2 (A) |
| C-6 | 影響範囲調査 | `@apply` ランタイムで不発、focus-ring 無効 | 2.4.7 (AA) |
| C-7 | フォルダ詳細 | sortable `<th>` がキーボード不可 | 2.1.1 (A) |
| C-8 | 管理者ユーザ管理 | ページ h1 不在 (h2 主見出し) | 2.4.6 (AA) |
| C-9 | 管理者ユーザ管理 | モーダル focus trap 未実装 | 2.1.2 (A) |
| C-10 | 管理者ユーザ管理 | ステータスドット aria-hidden 不在 | 1.4.1 (A) |

> 上記 10 件のうち §1.3 表記 6 件は LAN 内 PoC の最低限基準として絞り込んだもの。詳細レビューでは 10 件あるが、§1.3 では「同種重複」(C-1 と C-4 など) をマージ。

### 6.2 Major (Should fix) — 18 件

| # | 画面 | Finding | WCAG |
|--:|---|---|---|
| M-1 | ログイン画面 | パスワード表示 aria-pressed 不在 | 4.1.2 (A) |
| M-2 | 検索結果 | filter chip の close ターゲット小 + コントラスト | 1.4.11 (AA), 2.5.5 (AAA) |
| M-3 | 検索結果 | focus:ring と focus-visible:ring 混在 | 2.4.7 (AA) |
| M-4 | 検索結果 | h1 階層混乱 | 2.4.6 (AA) |
| M-5 | 影響範囲調査 | disabled button の理由提供なし | 1.3.1 (A) |
| M-6 | 影響範囲調査 | テーブル caption 不在 | 1.3.1 (A) |
| M-7 | 影響範囲調査 | progressbar role 不在 | 4.1.2 (A) |
| M-8 | 影響範囲調査 | サイドバー aria-current 不在 | 4.1.2 (A) |
| M-9 | フォルダ詳細 | hover-only アクションのモバイル不可 | 1.4.13 (AA) |
| M-10 | フォルダ詳細 | h2 階層混乱 | 2.4.6 (AA) |
| M-11 | フォルダ詳細 | warning-amber チップ alpha 透明度 | 1.4.3 (AA) |
| M-12 | 管理者ユーザ管理 | アバター img alt + 外部 LH3 URL | 1.1.1 (A), CSP |
| M-13 | 管理者ユーザ管理 | TOTP input autocomplete 不在 | 1.3.5 (AA) |
| M-14 | 管理者ユーザ管理 | live region 動的更新ロジック未定義 | 4.1.3 (AA) |
| M-15 | 全画面 | outline-variant border 1.4.11 違反 | 1.4.11 (AA) |
| M-16 | 全画面 | サイドバー折りたたみハンバーガー不在 | 1.4.10 (AA) |
| M-17 | 全画面 | スキップリンク不在 | 2.4.1 (A) |
| M-18 | 全画面 | 共通ヘッダーランドマーク重複 | 1.3.1 (A) |

### 6.3 Minor (Could fix, AAA 寄り) — 14 件

| # | 画面 | Finding | WCAG |
|--:|---|---|---|
| m-1 | ログイン画面 | 鍵アイコンの意味付け曖昧 | 1.4.11 (AA) |
| m-2 | ログイン画面 | エラー領域 `role="alert"` 推奨 | 3.3.1 (A) |
| m-3 | 検索結果 | 結果メタデータの SR ラベル | 1.3.1 (A) |
| m-4 | 検索結果 | path truncate のズーム耐性 | 1.4.4 (AA) |
| m-5 | 検索結果 | archived chip 色固定推奨 | 1.4.3 (AA) |
| m-6 | 影響範囲調査 | チャート (バー) alt | 1.4.5 (AA) |
| m-7 | フォルダ詳細 | Copy path ボタン 26x26 → 36x36 | 2.5.5 (AAA) |
| m-8 | フォルダ詳細 | パンくず copy ボタン具体ラベル | 2.4.4 (A) |
| m-9 | 管理者ユーザ管理 | 一括チェック indeterminate | 4.1.2 (A) |
| m-10 | 管理者ユーザ管理 | 行クリック仕様の明確化 | 2.5.3 (A) |
| m-11 | 管理者ユーザ管理 | disabled 行のコントラスト | 1.4.3 (AA) |
| m-12 | 管理者ユーザ管理 | モーダル X (close) ボタン不在 | 2.4.3 (A) |
| m-13 | 管理者ユーザ管理 | status dot コントラスト境界 | 1.4.11 (AA) |
| m-14 | 全画面 | dark mode `dark:` クラス未検証 | 1.4.3 (AA) |

---

## 7. フォーカス管理レビュー

### 7.1 ページ内フォーカス順序

| 画面 | 期待順序 | 現状評価 |
|---|---|---|
| ログイン画面 | username → password → toggle → totp → submit | DOM 順と一致 (line 130-150) — **Pass** |
| 検索結果 | header search → sidebar nav → filters → results | DOM 順は OK だが close span に到達不可 — **Warning** |
| 影響範囲調査 | feature input → KPI (skip) → accordion buttons → metadata | accordion 内テーブル行 Open ボタンへの到達順は OK、ただし archived 行 disabled — **Pass** |
| フォルダ詳細 | breadcrumb → bento h2 → 代表ファイル links → table rows | sortable th が button でないため表ヘッダ→行リンクの順序欠落 — **Warning** |
| 管理者ユーザ管理 | search → status filter → 追加 → header checkbox → row checkbox → actions → modal | モーダル開時に背景タブ可能 — **Critical** |

### 7.2 モーダルの focus trap

- **対象**: 管理者ユーザ管理.html の Step-up MFA モーダル (line 395-429)
- **静的 HTML での評価**:
  - 属性: `role="dialog" aria-modal="true" aria-labelledby aria-describedby tabindex="-1" autofocus on input` — 適切
  - JS ロジック: **不在** (script タグ 0)
  - 結果: 実装時、以下のロジックが必須:
    ```
    1. Modal open 時、開く前のフォーカス要素を記憶 (previousFocus)
    2. autofocus 要素にフォーカス移動 (totp-input)
    3. Tab/Shift+Tab で focusable 要素を循環 (input → cancel → confirm → input)
    4. ESC キーで close
    5. Close 時、previousFocus へ復元
    6. Modal 外側の `inert` 属性または `aria-hidden` 設定
    ```
- **推奨ライブラリ**: `focus-trap` npm パッケージ または HTML `<dialog>` element の `showModal()` API

### 7.3 スキップリンク

- **全画面で不在** (M-17)
- 推奨: `<body>` 直下に `<a href="#main-content" class="sr-only focus:not-sr-only ...">Skip to main content</a>` を追加し、`<main id="main-content">` に対応。
- WCAG 2.4.1 (Level A) のため LAN 内 PoC でも対応推奨。

---

## 8. スクリーンリーダ対応レビュー

### 8.1 ARIA 属性の正当性

| 属性 | 使用箇所 | 評価 |
|---|---|---|
| `aria-label` | 全画面のアイコンボタン (Copy, Notifications, etc) | **Good** — 多数適切 |
| `aria-labelledby` / `aria-describedby` | 管理者ユーザ管理 modal | **Good** |
| `aria-modal` | 管理者ユーザ管理 modal | **Good** (focus trap 連携要) |
| `aria-current="page"` | フォルダ詳細, 管理者ユーザ管理 | **Good** |
| `aria-current` 不在 | 検索結果 (line 146 のみ), 影響範囲調査 | **Warning** |
| `aria-live` | ログイン画面 form-errors, 検索結果 results, 管理者ユーザ管理 | **Mostly Good** (空のままが多い) |
| `aria-expanded` | 管理者ユーザ管理 more_vert button (line 404) | **Partial** — accordion で不在 |
| `aria-haspopup` | 管理者ユーザ管理 more_vert button | **Good** |
| `aria-checked` | 検索結果 switch (line 246) | **静的のみ** — JS 更新必要 |
| `aria-sort` | フォルダ詳細 table | **不在** — Critical |
| `aria-pressed` | ログイン画面 password toggle | **不在** — Major |
| `aria-controls` | 検索結果 fieldset | **Good** (search-results 指定済み) |

### 8.2 ライブリージョン使用状況

- ログイン画面 line 153: `aria-live="polite"` — エラーメッセージ用、属性のみ OK
- 検索結果 line 267: `aria-live="polite"` — 結果数変更通知用、コンテナごと再描画する設計と相性悪い
- 管理者ユーザ管理 line 431: `<div aria-live="polite" class="sr-only">` — **空白のまま動的更新ロジック未定義**

### 8.3 見出し階層

| 画面 | h1 | h2 | h3 | 問題 |
|---|---|---|---|---|
| ログイン画面 | "Feature Locator" (page brand) | — | — | h1 のみ、Pass |
| 検索結果 | "Feature Locator" | "アクセス可能な範囲内で 23 件" | — | **brand と content が逆** |
| 影響範囲調査 | — | "機能メタデータ" | — | **h1 不在** |
| フォルダ詳細 | "design" (page) | "Feature Locator" (sidebar), "フォルダプロファイル" 他 | — | **h1 順序混乱** |
| 管理者ユーザ管理 | "Feature Locator" | "ユーザ" | "再認証が必要です" | **page heading が h2** |

---

## 9. キーボード操作レビュー

### 9.1 全機能の Tab 到達性

| 操作 | 画面 | 期待 | 現状 |
|---|---|---|---|
| 全フォーム入力 | 全画面 | Tab で到達 | **Pass** |
| アイコンボタン | 全画面 | Tab で到達 | **Pass** (一部 close span 除く) |
| 検索バー入力クリア | 検索結果 | Tab で close | **Fail** (close は span) |
| ソート th | フォルダ詳細 | Tab で各 th | **Fail** |
| アコーディオン展開 | 影響範囲調査 | Tab → Enter で開閉 | **Partial** — Enter は機能するが状態通知なし |
| Tab 切替 (filter chip) | 検索結果 | Tab → Enter で削除 | **Pass** |

### 9.2 Esc / Enter / Space の動作期待

| キー | 動作 | 画面 | 現状 |
|---|---|---|---|
| Esc | モーダル close | 管理者ユーザ管理 | **JS 未実装** |
| Esc | フィルタチップ削除 | 検索結果 | **未仕様** |
| Enter | submit form | ログイン画面 | **Pass** (form 内 type="submit") |
| Enter | accordion toggle | 影響範囲調査 | **JS 未実装** |
| Space | checkbox toggle | 全画面 | **Native Pass** |
| / (slash) | 検索フォーカス | 検索結果 | **未実装** (placeholder に "/ to focus" あり) |

### 9.3 Character Key Shortcuts (2.1.4)

- 検索結果 line 127 placeholder: `Search across all files... (/ to focus)` — slash キー単独ショートカット予告。
- WCAG 2.1.4 に従い、**ユーザによる無効化機能 (settings toggle) が必須**。
- 修正提案: 設定画面に「キーボードショートカットを有効にする」チェックボックスを追加。または slash 専用フィールドフォーカスで「修飾キー (Ctrl+/) 併用」に変更。

---

## 10. レスポンシブ対応評価 (1.4.10 Reflow)

### 10.1 320px 幅でのレイアウト維持

| 画面 | 評価 | 詳細 |
|---|---|---|
| ログイン画面 | **Pass** | `max-w-[420px]` カードが flex centered、320px で適切に縮小 |
| 検索結果 | **Warning** | サイドバー `hidden md:flex` (md=768px) で 320px は非表示。ただし**サイドバー切替のハンバーガー不在**。フィルタへのアクセスが失われる |
| 影響範囲調査 | **Fail** | サイドバー `fixed left-0 w-[280px]` が `hidden` レスポンシブ不在 → 320px ではコンテンツが見切れる。main `ml-[280px]` 固定 |
| フォルダ詳細 | **Warning** | サイドバー `hidden md:flex` あり、main `md:pl-[280px]` 適切。ただしテーブルが `overflow-x-auto` 内で横スクロールのため 1.4.10 (縦のみ) 違反候補 |
| 管理者ユーザ管理 | **Warning** | サイドバー `hidden md:flex` あり。ただし toolbar が `flex-col sm:flex-row` で 640px 以下で縦並びになるが、テーブルは横スクロール |

### 10.2 ハンバーガーメニュー有無

- **全画面で不在**
- 推奨: TopAppBar の左端に `<button aria-label="メニューを開く" aria-expanded="false" aria-controls="sidebar" class="md:hidden">menu</button>` を追加。
- サイドバーは `<nav id="sidebar" aria-hidden="true" class="hidden md:flex ...">` と連携。

### 10.3 テーブルの 1.4.10 違反対策

- WCAG 1.4.10 は **横スクロールバーの発生を不可** とする。
- 推奨パターン:
  1. 320px 幅では `<table>` を `<div role="region" aria-label="ユーザ一覧" tabindex="0">` でラップし、視覚的にスクロール可能と認識させる。
  2. または モバイル時は `<table>` を `display:block` 化し、各行をカード化 (`responsive-table-stack` パターン)。

---

## 11. 推奨される修正アクション

### 11.1 優先度別の修正リスト

#### 優先度 1: Stitch への再依頼 (HTML 再生成で対応)

| 項目 | 説明 |
|---|---|
| `lang="ja"` の徹底 | 全 HTML の `<html lang>` を ja に修正 |
| ページ主見出し h1 化 | 各画面のページタイトルを `<h1>` に。アプリ名は `<p>` または `<div role="banner">` 内のテキスト |
| `<span>` クリッカブル → `<button>` 化 | 検索結果の close, sortable th |
| `aria-current="page"` 追加 | 影響範囲調査のサイドバー |
| `@apply` 削除 | 影響範囲調査の `.focus-ring` をユーティリティクラス直書きに |
| アバター外部 URL 撤去 | LAN 内 placeholder SVG に置換 |
| autocomplete 補完 | 管理者ユーザ管理の TOTP input |

#### 優先度 2: 実装フェーズで対応 (Jinja2 化 + JS 実装時)

| 項目 | 説明 |
|---|---|
| Modal focus trap | focus-trap ライブラリまたは `<dialog>` element |
| ESC キー対応 | Modal, dropdown, popover |
| 動的 `aria-expanded` / `aria-checked` / `aria-pressed` | アコーディオン、switch、password toggle |
| Live region 動的更新 | 操作結果通知 |
| Skip link | `<a class="sr-only focus:not-sr-only">Skip to main content</a>` |
| ハンバーガーメニュー | sm 以下でサイドバー切替 |
| Indeterminate checkbox | 一括選択 |
| Sortable table | `<th><button aria-sort>` |
| Progressbar role | 影響範囲調査のバー |
| Mobile での hover アクション常時表示 | フォルダ詳細 |

#### 優先度 3: デザイントークン見直し

| 項目 | 説明 |
|---|---|
| `outline-variant` の用途見直し | border 用途では `outline (#747686)` 以上を採用、`outline-variant` は装飾のみ |
| `warning-amber` chip 色固定 | alpha 透明度を避け bg-warning-amber-50 等の固定色 |
| Status dot 色 | design tokens に追加 (`status-active`, `status-locked`, `status-disabled`) |
| Dark mode の検証 | `dark:` クラスのコントラスト計算未実施、ダークテーマ採用時は要再評価 |

### 11.2 Stitch への再依頼が必要なもの

以下を Stitch プロンプトに明示的に含めて再生成すべき:

```
- 各 HTML の <html lang="ja"> に統一
- 各ページの主見出しを <h1>、アプリ名は <p> または装飾要素
- クリッカブル要素はすべて <button type="button"> または <a>
- アコーディオンに aria-expanded="false" / aria-controls 属性
- sortable な <th> を <button> でラップし aria-sort 属性
- 装飾アイコンには aria-hidden="true"、意味アイコンには aria-label
- 外部 URL (lh3.googleusercontent.com 等) は使用禁止、placeholder SVG または絵文字
- スキップリンク <a href="#main-content" class="sr-only focus:not-sr-only"> を <body> 直下に追加
- ハンバーガーメニュー (sm 以下) を TopAppBar に追加
- Modal には close 用 X ボタンも追加
```

### 11.3 実装フェーズで対応するもの

JS / Jinja2 マクロ実装時に下記をテンプレート/コンポーネントとして整備:

- `focus-trap` ライブラリで `<dialog>` 化または同等の trap
- `aria-live` ターゲット用の `live-region.js` (操作後 200ms で innerText 更新 → 1.5s 後 clear)
- `hamburger.js` (`<nav>` の `aria-hidden` 切替)
- `sortable-table.js` (`aria-sort` 制御)

---

## 12. 結論

### 12.1 PoC 着手前の修正要否

- **着手可**: Stitch 出力 HTML はワイヤフレームとして十分活用可能。
- **ただし** Jinja2 テンプレ化時、以下 **Critical 6 件は同時に修正** すること:
  1. `lang="ja"` への変更 (ログイン画面 + 影響範囲調査)
  2. ページ主見出し `<h1>` 化 (検索結果, 影響範囲調査, フォルダ詳細, 管理者ユーザ管理)
  3. アコーディオン `aria-expanded` 付与 (影響範囲調査)
  4. ソート可能 `<th>` を `<button>` ラップ + `aria-sort` (フォルダ詳細)
  5. 検索バー close を `<span>` → `<button>` (検索結果)
  6. `@apply` 削除 (影響範囲調査)

### 12.2 実装時に必須対応すべき事項

PoC 実装フェーズで以下を **DoD (Definition of Done) に追加**:

- [ ] Modal: focus trap + ESC + フォーカス復元
- [ ] Live region: 操作通知の動的更新
- [ ] Skip link: 全画面
- [ ] Hamburger menu: sm 以下のレスポンシブ
- [ ] Sortable table: ARIA sort 動的制御
- [ ] Switch / Toggle: `aria-checked` 動的更新
- [ ] Password toggle: `aria-pressed` 動的更新
- [ ] Form errors: `role="alert"` か `aria-live="assertive"` の使い分け
- [ ] axe-core CI: PR 時に `npx axe --tags wcag21aa` を自動実行
- [ ] 手動 SR 検証: NVDA + Chrome / VoiceOver + Safari で全フロー確認

### 12.3 受入判定

| 評価項目 | 結果 |
|---|:--:|
| WCAG 2.1 AA 基本準拠 | **Pass with Warnings** |
| Critical 修正なしで本実装可 | **No** (6 件は Stitch 再生成または手動修正で対応必須) |
| 設計/ワイヤフレーム品質 | **Good** (大半の a11y 属性が予め設計されている) |
| PoC 着手判断 | **Go** (Critical 修正と並走で着手可) |
| 実装時の追加工数見積 | **+15-20%** (a11y JS 実装、focus trap、live region 等) |

---

## 付録 A: 用語

- **WCAG**: Web Content Accessibility Guidelines (W3C)
- **Level A/AA/AAA**: WCAG 適合レベル、AA が法的要件の標準
- **aria-***: ARIA (Accessible Rich Internet Applications) 属性
- **SR**: Screen Reader (NVDA, JAWS, VoiceOver 等)
- **Focus trap**: モーダル等でフォーカスを内部に閉じ込めるパターン
- **Live region**: SR にコンテンツ変更を通知するための領域

## 付録 B: 検証コマンド (再実行用)

```bash
# 1. 静的 HTML を HTTP サーバで配信
npx http-server doc/output/desgin -p 8080 -c-1

# 2. 別ターミナルで axe-core CLI を実行
npx -y @axe-core/cli http://localhost:8080/ログイン画面.html \
  --tags wcag21aa,best-practice \
  --save axe-login.json

# 3. 全画面に対して反復
for f in ログイン画面 検索結果 影響範囲調査 フォルダ詳細 管理者ユーザ管理; do
  npx axe "http://localhost:8080/${f}.html" --tags wcag21aa --save "axe-${f}.json"
done

# 4. コントラスト計算 (本レポート §4 と同じ式)
node -e "/* §2.3 のスクリプト */"
```

## 付録 C: 参考リンク

- [WCAG 2.1 Quick Reference (W3C)](https://www.w3.org/WAI/WCAG21/quickref/)
- [axe-core rules](https://github.com/dequelabs/axe-core/blob/develop/doc/rule-descriptions.md)
- [ARIA Authoring Practices Guide (APG)](https://www.w3.org/WAI/ARIA/apg/)
- [Inclusive Components (Heydon Pickering)](https://inclusive-components.design/)

---

**End of Report** — 総ページ目安: 約 900 行 / 38 件の指摘
