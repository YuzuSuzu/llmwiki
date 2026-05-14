# Stitch 生成 UI デザインレビュー

| 項目 | 内容 |
|---|---|
| 対象 | `doc/output/desgin/` 配下の 5 画面（HTML / Markdown / PNG）|
| 出典プロンプト | `doc/output/stitch_ui_prompt.md` v0.3 |
| レビュー日 | 2026-05-14 |
| 結論 | ✅ **PoC 実装のリファレンスデザインとして採用可** |

---

## 1. エグゼクティブサマリ

Stitch から **5 画面すべてのデザイン**（PNG + HTML + Markdown）が出力されました。プロンプト v0.3 で要求した **ミニマル・エンタープライズ** スタイル、**機密要件**、**アクセシビリティ**、**step-up MFA**、**ACL スコープ明示** の主要要素はすべて反映されており、品質は高水準です。

| 観点 | スコア | 評価 |
|---|:-:|---|
| プロンプト準拠 | **9/10** | C1〜M7 のほぼ全要素を反映 |
| 機密要件反映 | **9/10** | AD/SSO ボタンなし、ACL スコープ明示、step-up MFA 完全実装 |
| デザイン品質 | **9/10** | ミニマル・エンタープライズ完成度高い、Tailwind カスタムカラー設計が丁寧 |
| アクセシビリティ | **9/10** | aria-modal / aria-labelledby / aria-live / focus:ring 完備 |
| 実装可用性 | **8/10** | HTML がそのまま実装ベースとして使える品質 |

---

## 2. 画面別評価

### 2.1 ログイン画面 (`ログイン画面.png` / `.html`)

**Strengths:**
- ✅ 中央寄せフォーム + ロックアイコン + 「Sign in with your internal account」
- ✅ **「Authentication uses the local users table. Credentials are managed by your administrator.」明示**（C3 認証注記反映）
- ✅ ユーザ ID / パスワード / TOTP コードの 3 フィールド（英日併記）
- ✅ パスワード可視化トグル
- ✅ 「アクセスを希望する場合は管理者へ連絡してください」（セルフサインアップなし）
- ✅ **SSO / OAuth / OIDC / Google / Microsoft ボタンが一切ない**（C3 完全反映）

**懸念事項:**
- ⚠️ **TOTP 入力欄が常時表示**: 要件 AC-06.1 は「管理者必須、一般ユーザは任意 (Q-10)」だが、画面では全ユーザに TOTP 欄が見える。**TOTP 未登録ユーザでは条件付き非表示** が望ましい（Minor）
- ⚠️ ロックアウト状態の表示が見えない（静的画面のため）。「Account locked. Try again in approximately 15 minutes」のエラーパターンは v0.3 プロンプトに含まれているが、UI 実装時に動的表示として追加要

### 2.2 検索結果 (`検索結果.png` / `.html`)

**Strengths:**
- ✅ ヘッダ: lock アイコン + Feature Locator + 検索バー + **「INTERNAL - LAN ONLY」バッジ** + 通知 + ユーザメニュー
- ✅ サイドナビ: Search / Impact analysis / Folders / Admin + Search アイコンに `border-l-[3px] border-primary` でアクティブ表示
- ✅ ファセット: Project / Period / Category 完備、`<fieldset><legend>` で semantic
- ✅ **「Counts reflect accessible scope」注記**（DR Iter2 M1 反映）
- ✅ 「アクセス可能な範囲内で 23 件」ヘッダ
- ✅ 結果カード: 機能名 + team-A バッジ + パス（モノスペース）+ コピーボタン + score + variants 折りたたみ
- ✅ archived バッジ（C gamen）
- ✅ Sort by 関連度
- ✅ aria-controls="search-results" 各 facet

**懸念事項:**
- ⚠️ ファセット件数 `team-A (18)` 等が **可視範囲限定** であることが UI 上で十分明示されているか。「Counts reflect accessible scope」注記はあるが、各件数に対する直接的な紐付けが弱い（Minor）
- ⚠️ スニペット文字数の上限が UI 制限として実装されているか不明。実装時に AC-01.4 (300 字) を厳格化要

### 2.3 影響範囲調査 (`影響範囲調査.png` / `.html`)

**Strengths:**
- ✅ 分析対象機能入力 + 「A kinou」表示
- ✅ KPI 3 つ: 共起機能 7 / 関連ファイル 23 / 最終参照 2026-04-22
- ✅ 共起機能テーブル: Feature Name / Score / Reasons (API call / DB Table / UI Link) / Action
- ✅ Archived バッジ (C gamen) で旧資料明示
- ✅ 要件定義 / 設計 / 実装 / テスト の **カテゴリ別アコーディオン**（AC-07.2 反映）
- ✅ 右サイド機能メタデータ: Feature ID / プロジェクト / 初回確認 / 最終更新 / **カテゴリ別ファイル数 バー** / 信頼度
- ✅ パス例 `docs/req/A_kinou_spec_v1.md` `src/main/java/...`

**懸念事項:**
- ⚠️ KPI の「共起機能 7」「関連ファイル 23」が **可視範囲限定** であることの明示が**弱い** (検索結果画面では「アクセス可能な範囲内」とあるが、影響範囲調査画面にはこの注記がない)。AC-07.1 の reason `same_file:N` が漏洩経路にならないよう N の可視集合限定を UI で明示要（**Major** — プロンプトには記述したが反映漏れ）

### 2.4 フォルダ詳細 (`フォルダ詳細.png` / `.html`)

**Strengths:**
- ✅ パンくず: `\\10.100.100.100\work › ProjectA › docs › design` + コピーボタン
- ✅ **「ACL Scope: Counts reflect ONLY user's accessible scope.」明示**（M1 完全反映 ★）
- ✅ 「アクセス可能な範囲内 18 ファイル / 6 機能」
- ✅ フォルダプロファイル: Type / Primary subject / Owner team / Last activity / Total files / Size class
- ✅ 代表ファイル 3 件（Design バッジ + 日付）
- ✅ 含まれる機能タグ（A kinou, Kengen kanri shiyou, B touroku kinou, C gamen archived）
- ✅ フォルダ内全ファイルテーブル + 三点メニュー（View evidence 起点）

**懸念事項:**
- ⚠️ 三点メニュークリック時に **EvidenceModal** が表示されることが静的画面では確認できない。HTML にもモーダル本体が含まれていない可能性（要 HTML 確認）
- ℹ️ パス露出（UNC IP 10.100.100.100）。プロンプト §5.4 で「公開ギャラリー警告」を入れているので、Stitch 上では問題ないが、外部共有時には注意

### 2.5 管理者ユーザ管理 (`管理者ユーザ管理.png` / `.html`)

**Strengths:**
- ✅ **Step-up MFA モーダル完全実装**:
  - `role="dialog" aria-modal="true" aria-labelledby aria-describedby`
  - `autofocus` on TOTP input
  - `inputmode="numeric" pattern="[0-9]*" maxlength="6"`
  - 6 桁マス入力
  - **「この操作は監査ログ（hash chain、追記専用）に記録されます。」**（DR Iter2 M3 完全反映 ★★）
  - キャンセル / 確認ボタン
- ✅ `<div aria-live="polite" class="sr-only">` for screen reader announcements
- ✅ Semantic table（thead/tbody）
- ✅ チェックボックス + aria-label
- ✅ SID マスキング `S-1-5-21-...-1104`
- ✅ ステータス: 緑/灰ドット + 有効/無効
- ✅ Copy SID ボタン
- ✅ ページネーション

**懸念事項:**
- ⚠️ Cancel ボタンの挙動を `data-*` 属性等で明示していない（プロンプトでは「元 dialog も閉じる / グレースタイマー更新しない / 失敗カウント不変」と規定）。実装時に JS でこれを保証要
- ⚠️ TOTP 列が「-」のみ表示（全ユーザ未登録扱い）。プロンプトの「アイコンのみ表示 + 件数集計を別タブに分離」が中途半端

---

## 3. プロンプト v0.3 要素の反映状況

| プロンプト要素 | 反映状況 | 備考 |
|---|:-:|---|
| C1 公開ギャラリー警告 | N/A | doc 上の運用ルールで対応 (UI 範囲外) |
| C2 出典バージョン | ✅ | v0.7 維持 |
| C3 認証コンテキスト (AD/SSO 禁止) | ✅ | ログイン画面で完全反映 |
| M1 step-up MFA モーダル | ✅ | 管理者画面で完全実装 |
| M2 内部スキーマ名除去 | ✅ | スニペット例も業務日本語名 |
| M3 View evidence 定義 | △ | 三点メニュー起点で記述、モーダル本体は別 HTML 要確認 |
| M4 SSOT 化 | ✅ | (これはプロンプト構造の話) |
| M5 a11y 詳細 | ✅ | aria-* / focus-ring / live region 完備 |
| M6 403 統一文言 | N/A | エラー画面が静的に含まれないため判定不可 |
| M7 共通コンポーネント投入順序 | ✅ | ヘッダー / フッター / サイドナビが画面間で一貫 |
| DR2 facet 件数 ACL 整合 | ◯ | 検索結果・フォルダ詳細で明示、影響範囲調査で弱い |
| DR2 監査ログ UI 可視化 | ✅ | step-up モーダル内に明示 |
| DR2 EvidenceModal | △ | 起点は OK、本体実装は別途確認要 |
| DR2 step-up Cancel 後挙動 | △ | UI ラベルだけ、JS 実装は要 |

---

## 4. 残存課題と次のアクション

### 🔴 修正推奨 (Major)

1. **影響範囲調査画面に ACL Scope 注記追加** — KPI「共起機能 7 / 関連ファイル 23」が要求ユーザの可視範囲限定であることを明示。検索結果・フォルダ詳細画面と同じ「Counts reflect accessible scope」を追加再依頼

### 🟡 検証が必要 (Minor)

2. **View evidence モーダル** の HTML 確認（`フォルダ詳細.html` の末尾にモーダル定義があるか）
3. **403 エラー画面** が共通コンポーネントとして生成されているか（プロンプト §3.6）
4. **ログイン画面の TOTP 条件付き表示** — 一般ユーザでは TOTP 欄を非表示にする UI バリアントが必要
5. **ロックアウト表示** の UI バリアント

### 🟢 採用判断

**結論**: 現状の Stitch 出力は **PoC 実装のリファレンスデザインとして十分**。Tailwind カスタムカラー設計、semantic markup、aria-* 属性、step-up MFA モーダル実装はそのまま実装ベースに転用可能。Major 1 件（影響範囲調査の ACL Scope 注記）だけ Stitch に再依頼すれば完全。

---

## 5. Stitch 出力の品質特徴（参考）

- **Tailwind CSS** + カスタムカラー定義（Material Design 3 風）
- **Inter / JetBrains Mono** フォント指定
- **darkMode: "class"** 対応準備済
- **Material Symbols Outlined** アイコン採用
- **Roundness**: rounded-lg / rounded-xl / rounded-full の段階的使い分け
- **Focus management**: 全インタラクション要素に `focus:ring-2 focus:ring-primary focus:ring-offset-2`
- **Spacing tokens**: card-padding / gutter / unit / header-height / sidebar-width

実装時の追加考慮:
- レスポンシブ対応（タブレット以下では sidebar を畳む）
- ダークモード切替の動作（Light/Dark トグル UI 追加）
- パスコピー機能の 3 形式（生 / Markdown / チケット引用）モーダル

---

## 6. 推奨される次の行動

1. **影響範囲調査の ACL Scope 注記追加** を Stitch に再依頼（少量プロンプトで足りる）
2. **View evidence モーダル + 403 エラーページ** の HTML を確認（既存ファイルに含まれていない場合は別途生成依頼）
3. PoC 実装時に **Stitch 出力 HTML をベースに** Jinja2 テンプレート化
4. **ダークモード** の動作確認（class 切替）
5. **a11y 自動チェック**（axe-core 等）で WCAG AA 検証
