# 機能抽出と紐付けの具体例: A機能

| 項目 | 内容 |
|---|---|
| ドキュメント ID | EX-001 |
| バージョン | 0.2 (v1.0 連動更新) |
| 作成日 | 2026-05-14 |
| 最終更新 | 2026-05-14 (要件 v1.0 反映: 関連設計の参照を v1.0 / v0.4 に更新、業務固有辞書の構築方式を AI 自動発見に変更) |
| 目的 | 「A機能」を例に、Excel / Word / PDF など複数形式・複数フォルダ横断でどう紐付けられるかを具体的に示す |
| 関連設計 | `01_requirements.md` **v1.0** (FR-04, FR-27, FR-29, FR-32, FR-33 改訂, FR-35 新規) / `02_functional_design.md` v0.4 (§4) |

---

## 1. 全体パイプライン

```mermaid
graph LR
  A[target_roots<br/>Excel/Word/PDF/MD/TXT] -->|① 巡回 + Read-Only| B[Scanner]
  B -->|② Office ロック回避| ST[Local staging copy]
  ST -->|③ markitdown 変換| C[raw/converted/*.md<br/>すべて Markdown 化]
  C -->|④ FTS5 登録| D[raw_fts<br/>全文検索インデックス]
  D -->|⑤ ルールベース抽出| E[features<br/>feature_mentions]
  E -->|⑥ 分類 + alias 拡張| F[5 カテゴリ + alias]
  E -->|⑦ 同名近似グループ化| G[file_groups<br/>代表ファイル選定]
  E -->|⑧ 共起計算| H[feature_cooccurrence]
```

要件 FR-01〜04、FR-27、FR-32 と機能設計書 §4 に対応。

---

## 2. 想定シナリオ: 「A機能」がこう散らばっているケース

実際のドキュメント配置例:

```
\\10.100.100.100\work\ProjectA\
├── docs\requirements\
│   └── A機能_要件定義.xlsx              ← Excel
├── docs\design\
│   ├── A機能_基本設計.docx               ← Word
│   ├── A機能_詳細設計_v1.xlsx
│   ├── A機能_詳細設計_v2.xlsx
│   └── A機能_詳細設計_最新.xlsx          ← 同名近似 3 件
├── test\
│   └── A機能_テストケース.xlsx
├── src\modules\featureA\
│   ├── Controller.py                     ← 実装コード
│   └── queries.sql
├── notes\
│   └── A機能_打合せ議事録.pdf            ← PDF
└── \\10.100.100.101\work2\old_docs\
    └── A機能_旧仕様.docx                 ← 別サーバの old 配下
```

これに対する処理を **8 段階** で説明。

---

## 3. 処理段階の詳細

### ① 変換: 全ファイル形式を Markdown に統一 (FR-02)

`markitdown` ライブラリで以下のように変換され、すべて `raw/converted/*.md` に格納されます:

| 元ファイル形式 | 変換のポイント |
|---|---|
| `.xlsx` | シート別にセクション、表は Markdown table、結合セル展開 |
| `.docx` | 見出し階層保持 (`#` `##`)、本文、表 |
| `.pdf` | OCR なし、テキスト層から抽出。見出しと本文の構造化 |
| `.md / .txt / .csv` | 軽い整形のみ、ほぼそのまま |

**変換後はすべて同じ Markdown 形式**になるので、以降の処理はファイル形式に依存しません。

### ② 機能名抽出: 複数経路でヒット (FR-04)

`A機能` を以下の **3 つの経路** で同じ canonical_name `"A機能"` として登録:

| 抽出経路 | 例 |
|---|---|
| **ファイル名から** | `A機能_要件定義.xlsx` → ファイル名に "A機能" 接尾辞 |
| **本文から** | `## A機能の概要` （Word 見出し）, `A機能では利用者が...` （本文）|
| **表ヘッダ・シート名から** | Excel のシート名 `A機能仕様`、表ヘッダ `A機能ID` |

ルール（NFR で確定）:
- 接尾辞辞書: `機能 / 画面 / API / 処理 / 要件 / バッチ / 帳票`
- 各接尾辞の前 1〜10 文字を candidate として抽出
- 出現箇所ごとに `feature_mentions` テーブルに記録（file_id、snippet、page_number、sheet_name 等）

### ③ Alias 拡張: 表記揺れも同一機能扱い

| canonical | alias 例 |
|---|---|
| `A機能` | `A 機能` (半角スペース), `A-機能`, `機能A`, `機能 A`, ローマ字 `A kinou` |

`feature_aliases` テーブルで管理。検索クエリ「A機能」「A 機能」どちらでも同じヒット集合を返します。

### ④ ファイル分類: 5 カテゴリに自動振り分け (FR-32)

ルールベース分類器が **フォルダ階層 + 命名規則 + 拡張子** で判定:

| ファイル | カテゴリ | 判定根拠 |
|---|---|---|
| `A機能_要件定義.xlsx` | requirements | フォルダ `docs/requirements/` + 名前 `_要件` |
| `A機能_基本設計.docx` | design | フォルダ `docs/design/` + 名前 `_設計` |
| `A機能_詳細設計_最新.xlsx` | design | 同上 |
| `A機能_テストケース.xlsx` | test | フォルダ `test/` + 名前 `_テスト` |
| `Controller.py` | implementation | フォルダ `src/` + 拡張子 `.py` |
| `A機能_打合せ議事録.pdf` | other | パターン不一致 |
| `A機能_旧仕様.docx` | design + **archived フラグ** | パスに `old_docs` (キーワード辞書) |

精度目標: **マクロ F1 ≥ 0.7** (NFR-Q-09)、業務固有辞書は本番昇格時に **FR-35 AI 自動発見ジョブ + 管理者承認**で拡充（NFR-O-05 / v1.0 で業務担当者ヒアリングから置換）。

### ⑤ 同名近似ファイルのグループ化と代表ファイル選定 (FR-27)

`A機能_詳細設計_v1.xlsx / _v2.xlsx / _最新.xlsx` の 3 件は:

1. **編集距離 ≤ 3**（Unicode コードポイント単位）+ **先頭 2 文字一致** で同一グループ化
2. `file_groups` テーブルに登録
3. 代表スコア = `0.6 × recency + 0.4 × naming`
   - naming スコア: `_最新` = 1.0、`_v3` = 0.8、`_v2` = 0.6、`_v1` = 0.4、`_old` = 0.2、配列外 = 0.0
4. → **代表ファイル: A機能_詳細設計_最新.xlsx**
5. 検索結果ではこれが上位表示、他の 2 件は `variants[]` に折り畳まれる
6. タイブレーク: 同スコア時は `source_path` 辞書順昇順（NFR-R-03 冪等性）

### ⑥ 共起と関連付け (FR-29 影響範囲調査)

`feature_cooccurrence` テーブルに以下を事前計算（日次バッチで更新）:

| 共起ペア | 同一ファイル数 | 同一フォルダ数 | スコア |
|---|---:|---:|---:|
| A機能 ↔ B機能 | 5 | 8 | 0.78 |
| A機能 ↔ 権限管理API | 3 | 6 | 0.71 |
| A機能 ↔ C画面 | 1 | 2 | 0.42 (archived) |

これにより「A機能の影響範囲」を問えば、上記の共起機能 + 関連ファイル群がカテゴリ別に返ります。

### ⑦ フォルダが分かれていても紐付く理由

**機能名は全 target_roots を横断して同じ canonical_name に集約** されるためです:

| 機能名 | 出現プロジェクト | フォルダ |
|---|---|---|
| `A機能` (feature_id=42) | team-A | docs/requirements/, docs/design/, test/, src/, notes/ |
| `A機能` (feature_id=42) | archive-2025 | old_docs/ (archived フラグ) |

すべて `feature_id=42` で繋がるので、検索 1 回で全フォルダ横断結果が返ります。

### ⑧ 検索結果のイメージ

`GET /search-feature?query=A機能` のレスポンス:

```json
{
  "data": {
    "files": [
      {
        "feature_id": 42,
        "canonical_name": "A機能",
        "representative_file": {
          "path": "\\\\10.100.100.100\\work\\ProjectA\\docs\\design\\A機能_詳細設計_最新.xlsx",
          "category": "design",
          "score": 0.92,
          "project_label": "team-A",
          "snippet": "A機能では利用者が申請情報を登録する...",
          "modified_at": "2026-04-22"
        },
        "variants": [
          {"path": "...A機能_詳細設計_v2.xlsx", "modified_at": "2026-03-10"},
          {"path": "...A機能_詳細設計_v1.xlsx", "modified_at": "2026-01-15"}
        ]
      },
      {
        "feature_id": 42,
        "representative_file": {
          "path": "...\\docs\\requirements\\A機能_要件定義.xlsx",
          "category": "requirements",
          "score": 0.85
        }
      },
      {
        "feature_id": 42,
        "representative_file": {
          "path": "...\\old_docs\\A機能_旧仕様.docx",
          "category": "design",
          "archived": true,
          "score": 0.31
        }
      }
    ],
    "facets": {
      "project_label": {"team-A": 6, "archive-2025": 1},
      "feature_category": {"requirements": 1, "design": 3, "test": 1, "implementation": 2}
    }
  },
  "meta": {
    "total": 7,
    "has_more": false,
    "next_cursor": null
  }
}
```

「すべての件数は要求ユーザの可視範囲のみ」が NFR-S-17 / AC-08.3 で保証されます。

---

## 4. ファイル形式別の注意点

| 形式 | 抽出精度の特徴 | 注意点 |
|---|---|---|
| **Excel (xlsx/xls)** | シート別・表ヘッダ別に Markdown 化、表構造を保持できる | 結合セル・グラフ画像・マクロ内容は欠落 |
| **Word (docx)** | 見出し階層が `#` で残るため精度高い | 画像内テキストは抽出されない（OCR なし）|
| **PowerPoint (pptx)** | スライド別にセクション化、テキスト + 表 | 画像内テキスト・SmartArt 内テキストは欠落 |
| **PDF** | テキスト層から抽出 | **スキャン PDF は抽出不能**（PoC では OCR 非対応）|
| **Markdown** | そのまま処理、最も高精度 | - |
| **テキスト/CSV** | そのまま処理 | 構造化情報なし、頻度のみ |

PoC ではスキャン PDF は `conversion_status = failed` で記録され、検索結果には出ないが change_log に残ります（NFR-R-01 部分失敗の許容）。

---

## 5. 影響範囲調査の出力例

`GET /impact-analysis?feature=A機能` で同じ A機能 を起点に:

```json
{
  "data": {
    "co_occurring_features": [
      {"feature": "B機能", "score": 0.78, "reason": "same_file:5, same_folder:8"},
      {"feature": "権限管理API", "score": 0.71, "reason": "same_file:3, same_folder:6"}
    ],
    "categorized": {
      "requirements": [{"path": "...A機能_要件定義.xlsx", "score": 0.85}],
      "design": [
        {"path": "...A機能_基本設計.docx", "score": 0.88},
        {"path": "...A機能_詳細設計_最新.xlsx", "score": 0.92}
      ],
      "implementation": [
        {"path": "...src/modules/featureA/Controller.py", "score": 0.72}
      ],
      "test": [
        {"path": "...A機能_テストケース.xlsx", "score": 0.78}
      ],
      "other": [
        {"path": "...A機能_打合せ議事録.pdf", "score": 0.51}
      ]
    },
    "archived": [
      {"path": "...old_docs/A機能_旧仕様.docx", "score": 0.31}
    ],
    "meta": {
      "feature": "A機能",
      "total_visible": 8,
      "last_referenced": "2026-04-22"
    }
  }
}
```

---

## 6. まとめ

「A機能」を**フォルダ横断・形式横断**で紐付ける鍵は:

1. **markitdown による形式の統一**（Markdown 化）
2. **canonical_name + alias で表記揺れ吸収**
3. **feature_id をキーに全 target_roots を横断集約**
4. **5 カテゴリ自動分類 + 代表ファイル選定でノイズ排除**
5. **共起計算で「関連機能」を検出**

精度のチューニングは PoC 段階で gold-set 20 件 → 本番 50 件での **nDCG@20 ≥ 0.75 / F1 ≥ 0.7** を CI で検証する設計（NFR-Q-08/09）。

---

## 7. 関連ドキュメント

| 参照先 | 該当箇所 |
|---|---|
| `01_requirements.md` **v1.0** | FR-04 (機能名抽出) / FR-27 (代表ファイル) / FR-29 (影響範囲調査) / FR-32 (分類器) / **FR-33 (辞書二層 + AI 自動発見, v1.0 改訂)** / **FR-35 (AI 自動発見ジョブ, v1.0 新規)** / NFR-Q-07 (alias) / NFR-Q-09 (F1 ≥ 0.7) |
| `02_functional_design.md` **v0.4** | §4.2 (編集距離) / §4.3 (分類器, v0.4 で FR-35 注記) / §4.5 (共起事前計算) / §4.6 (代表ファイル選定) |
| `03_api_design.md` v0.3 | `/search-feature` / `/impact-analysis` のレスポンス形状 |
| `04_architecture.md` v0.3 | §8.1 (データフロー) / ADR-016 (staging コピー) |
