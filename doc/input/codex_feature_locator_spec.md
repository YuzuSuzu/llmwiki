# Codex CLI 実装指示書: Feature Locator / 機能所在マップ

## 0. このドキュメントの目的

このMarkdownは、Codex CLIに読み込ませて実装させるための実装指示書です。

あなた（Codex）は、このリポジトリに **Feature Locator / 機能所在マップ** を実装してください。

このシステムは、`C:\work` のような大量ドキュメント配下から、特定の機能・要件・画面・API・業務用語に関連する **フォルダ、ファイル、類似機能、根拠スニペット** を素早く検索し、Web UIまたはCLI/API経由でAIが回答できるようにするものです。

---

## 1. 背景

チーム開発でドキュメントが増えすぎており、必要な情報を探すのに時間がかかっている。

一番の困りごとは、長い要約ではない。

欲しいものは以下。

```text
「A機能はどこのフォルダにあるか？」
「そのフォルダには何が書いてあるか？」
「どのファイルを見ればよいか？」
「A機能に似た機能は何か？」
「根拠となるファイル・スニペットはどれか？」
```

Karpathy式のLLM Wikiをそのまま使うのではなく、LLM Wikiの「Markdownで中間成果物を育てる」考え方だけを使い、**Feature Locator / Folder Map / Routing Index** として再設計する。

---

## 2. ゴール

### 2.1 最終ゴール

ユーザーがWeb UIまたはCLI/APIで次のように聞ける。

```text
Aの機能所在と、それに類似する機能を教えて
```

システムは次を返す。

```text
- A機能に関連するフォルダ
- 各フォルダに何が書いてあるか
- 関連する代表ファイル
- 類似機能
- 類似理由
- 根拠スニペット
- 元ファイルパス
- old / archive / backup 配下などの注意点
```

### 2.2 PoCゴール

最初のPoCでは、対象を1プロジェクトまたは1フォルダ配下に絞ってよい。

最低限、以下を実現する。

```text
1. 対象フォルダを再帰スキャンする
2. 変更ファイルを検知する
3. Office / PDF / テキスト系ファイルをMarkdown化する
4. SQLiteにファイル・フォルダ・機能名ヒットを登録する
5. フォルダごとの説明Markdownを生成する
6. 機能ごとの所在Markdownを生成する
7. /search-feature APIで機能所在を返す
8. /similar-features APIで類似機能を返す
9. Web UIまたはCLIで質問できる
```

---

## 3. 非ゴール

以下はやらない。

```text
- LLMに仕様全体を勝手に統合させる
- 長文の仕様要約Wikiを作る
- LLM出力を唯一の正とする
- 毎日全ファイルを再処理する
- 存在しないファイルパスや仕様をAIに作らせる
- raw/配下の原典をLLMに編集させる
- Web UIだけで検索ロジックを実装する
```

このシステムは「仕様を確定するシステム」ではなく、**見るべき場所に素早く案内するシステム**である。

---

## 4. 重要な設計原則

### 4.1 AIに探させるのではなく、検索基盤が探し、AIが説明する

悪い設計:

```text
ユーザー質問
  → LLMがC:\work全体を自由探索
  → LLMが回答
```

良い設計:

```text
ユーザー質問
  → Query API
  → SQLite / FTS / vector index / wiki / raw を検索
  → 構造化検索結果
  → LLMが回答文を生成
```

### 4.2 rawは編集不可

`raw/` はMarkdown化された原典層である。LLMやWeb UIから編集してはいけない。

### 4.3 wikiは地図

`wiki/` は要約百科事典ではない。以下のための地図である。

```text
- 機能 → フォルダ
- フォルダ → 含まれる機能・資料
- 機能 → 類似機能
- 機能 → 代表ファイル
```

### 4.4 大量ファイル前提

大量ファイルに耐えるため、毎回全件処理しない。

```text
- mtime + size + sha256で差分検知
- 変更ファイルだけ変換
- 変更フォルダだけ再集計
- 関連機能ページだけ再生成
```

### 4.5 旧資料を現行扱いしない

次のようなパス・ファイル名は注意対象。

```text
old
archive
backup
bk
past
deprecated
廃止
旧
過去
退避
```

これらは検索結果に出してよいが、現行仕様とは断定しない。

---

## 5. 推奨技術スタック

PoCでは以下を推奨する。

```text
Language: Python 3.11+
API: FastAPI
CLI: Typer
DB: SQLite + FTS5
Markdown conversion: markitdown優先、失敗時はフォールバック
Web UI: 最小ならFastAPIのHTMLテンプレート、余力があればReact/Next.js
Vector search: PoCでは任意。最初は共起・FTS・文字列類似でよい
LLM連携: 抽象化インターフェースを作る。OpenAI/社内LLM/ローカルLLMを差し替え可能にする
Codex連携: tools/*.py または Query API を Codex CLI から呼び出せるようにする
```

実装時は、外部APIキーや社内LLMエンドポイントをコードに直書きしない。`.env` または環境変数を使う。

---

## 6. ディレクトリ構成

以下の構成で実装する。

```text
feature-locator/
  README.md
  pyproject.toml
  .env.example
  .gitignore

  config/
    default.yaml

  raw/
    converted/
    manifest.jsonl

  wiki/
    features/
    folders/
    indexes/
    log.md

  state/
    index.db
    vector/
    run_logs/

  src/
    feature_locator/
      __init__.py

      config.py
      logging_config.py

      scanner/
        scan_changes.py
        hashing.py
        ignore_rules.py

      converter/
        convert_to_md.py
        converters.py

      indexer/
        db.py
        schema.sql
        build_index.py
        fts.py

      extractor/
        extract_features.py
        aliases.py
        folder_profile.py

      similarity/
        compute_similarity.py

      wiki/
        update_wiki.py
        render_feature_page.py
        render_folder_page.py

      query/
        search_feature.py
        similar_features.py
        get_folder_profile.py
        get_evidence.py
        answer.py

      api/
        app.py
        models.py

      cli.py

  tools/
    search_feature.py
    similar_features.py
    rebuild_index.py
    scan_once.py

  web/
    templates/
      index.html
      feature.html
      folder.html
    static/

  tests/
    test_scanner.py
    test_converter.py
    test_indexer.py
    test_query.py
```

---

## 7. 設定ファイル仕様

`config/default.yaml` を作る。

```yaml
target_roots:
  - "C:\\work"

output:
  raw_dir: "raw/converted"
  wiki_dir: "wiki"
  state_dir: "state"
  db_path: "state/index.db"

scan:
  include_extensions:
    - ".xlsx"
    - ".xls"
    - ".docx"
    - ".pptx"
    - ".pdf"
    - ".md"
    - ".txt"
    - ".csv"
  exclude_dirs:
    - ".git"
    - "node_modules"
    - "__pycache__"
  old_archive_keywords:
    - "old"
    - "archive"
    - "backup"
    - "bk"
    - "deprecated"
    - "廃止"
    - "旧"
    - "過去"
    - "退避"

conversion:
  use_markitdown: true
  max_file_mb: 100
  on_error: "record_and_skip"

feature_extraction:
  min_hit_count: 1
  max_snippet_chars: 300
  feature_suffixes:
    - "機能"
    - "画面"
    - "API"
    - "処理"
    - "要件"
    - "バッチ"
    - "帳票"

query:
  default_limit: 20
  similar_limit: 10

llm:
  provider: "none"
  model: ""
  endpoint: ""
  api_key_env: ""
```

---

## 8. SQLiteスキーマ

`src/feature_locator/indexer/schema.sql` を作る。

```sql
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS files (
  file_id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_path TEXT NOT NULL UNIQUE,
  converted_path TEXT,
  folder_path TEXT NOT NULL,
  file_name TEXT NOT NULL,
  extension TEXT NOT NULL,
  size_bytes INTEGER,
  modified_at TEXT,
  sha256 TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  conversion_status TEXT NOT NULL DEFAULT 'pending',
  conversion_error TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS folders (
  folder_id INTEGER PRIMARY KEY AUTOINCREMENT,
  folder_path TEXT NOT NULL UNIQUE,
  folder_type TEXT,
  summary_short TEXT,
  main_topics TEXT,
  representative_files TEXT,
  is_old_or_archive INTEGER NOT NULL DEFAULT 0,
  last_scanned_at TEXT,
  last_summarized_at TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS features (
  feature_id INTEGER PRIMARY KEY AUTOINCREMENT,
  canonical_name TEXT NOT NULL UNIQUE,
  feature_type TEXT,
  description_short TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS feature_aliases (
  alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
  feature_id INTEGER NOT NULL,
  alias TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5,
  source TEXT NOT NULL DEFAULT 'rule',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(feature_id, alias),
  FOREIGN KEY(feature_id) REFERENCES features(feature_id)
);

CREATE TABLE IF NOT EXISTS feature_mentions (
  mention_id INTEGER PRIMARY KEY AUTOINCREMENT,
  feature_id INTEGER,
  alias TEXT NOT NULL,
  file_id INTEGER NOT NULL,
  folder_path TEXT NOT NULL,
  hit_count INTEGER NOT NULL DEFAULT 1,
  confidence REAL NOT NULL DEFAULT 0.5,
  snippet TEXT,
  sheet_name TEXT,
  page_number INTEGER,
  detected_by TEXT NOT NULL DEFAULT 'keyword',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(feature_id) REFERENCES features(feature_id),
  FOREIGN KEY(file_id) REFERENCES files(file_id)
);

CREATE TABLE IF NOT EXISTS feature_similarity (
  similarity_id INTEGER PRIMARY KEY AUTOINCREMENT,
  feature_id INTEGER NOT NULL,
  similar_feature_id INTEGER NOT NULL,
  score REAL NOT NULL,
  reason TEXT,
  computed_by TEXT NOT NULL DEFAULT 'co_occurrence',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(feature_id, similar_feature_id),
  FOREIGN KEY(feature_id) REFERENCES features(feature_id),
  FOREIGN KEY(similar_feature_id) REFERENCES features(feature_id)
);

CREATE TABLE IF NOT EXISTS change_log (
  log_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  source_path TEXT NOT NULL,
  change_type TEXT NOT NULL,
  old_sha256 TEXT,
  new_sha256 TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS answer_logs (
  answer_id INTEGER PRIMARY KEY AUTOINCREMENT,
  question TEXT NOT NULL,
  normalized_query TEXT,
  retrieved_feature_ids TEXT,
  retrieved_file_ids TEXT,
  answer TEXT,
  model TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE VIRTUAL TABLE IF NOT EXISTS raw_fts USING fts5(
  source_path,
  converted_path,
  folder_path,
  file_name,
  content
);
```

---

## 9. 処理フロー

### 9.1 日次バッチ

CLIコマンド:

```bash
python -m feature_locator.cli scan --config config/default.yaml
python -m feature_locator.cli convert --config config/default.yaml
python -m feature_locator.cli index --config config/default.yaml
python -m feature_locator.cli extract --config config/default.yaml
python -m feature_locator.cli similarity --config config/default.yaml
python -m feature_locator.cli update-wiki --config config/default.yaml
```

まとめて実行するコマンドも作る。

```bash
python -m feature_locator.cli daily --config config/default.yaml
```

### 9.2 ユーザー検索

CLI:

```bash
python -m feature_locator.cli search-feature "A機能"
python -m feature_locator.cli similar-features "A機能"
python -m feature_locator.cli ask "Aの機能所在とそれに類似する機能を教えて"
```

API:

```http
GET /search-feature?query=A機能
GET /similar-features?query=A機能
GET /folder-profile?path=C%3A%5Cwork%5CProjectA%5Cdocs%5Cdesign
GET /evidence?query=A機能
POST /ask
```

---

## 10. 各モジュールの実装要件

### 10.1 scanner

対象フォルダを再帰スキャンする。

実装要件:

```text
- 設定ファイルのtarget_rootsを読む
- include_extensions以外は除外
- exclude_dirs配下を除外
- ファイルパス、サイズ、mtimeを取得
- 新規・更新・削除を検出
- 更新候補のみsha256を計算
- filesテーブルを更新
- change_logに記録
- old/archive/backup判定をfolderに反映
```

### 10.2 converter

Office/PDF/テキスト系ファイルをMarkdown化する。

実装要件:

```text
- .md/.txt/.csvはそのまま、または軽く整形してraw/convertedへコピー
- .xlsx/.xls/.docx/.pptx/.pdfはmarkitdownが使えれば使う
- 変換失敗時はconversion_errorに記録してスキップ
- 元ファイルパスとconverted_pathの対応をmanifest.jsonlに出す
- converted_pathはWindowsパスを安全なファイル名に変換する
```

パス変換例:

```text
C:\work\ProjectA\docs\design\A機能_基本設計.xlsx
→ raw/converted/C_work_ProjectA_docs_design_A機能_基本設計.md
```

### 10.3 indexer

Markdown本文をDBに登録する。

実装要件:

```text
- converted_pathから本文を読む
- raw_ftsに登録する
- filesのconversion_statusを更新する
- 既存登録がある場合は差し替える
```

### 10.4 extractor

機能名・要件名・画面名・API名を抽出する。

PoCではルールベースでよい。

抽出候補:

```text
- ファイル名に含まれる「xxx機能」
- 本文に含まれる「xxx機能」
- 「xxx画面」
- 「xxxAPI」
- 「xxx処理」
- 「xxx要件」
- 「xxxバッチ」
- Excel変換Markdown内の見出し・表ヘッダ
```

実装要件:

```text
- 候補語をfeaturesに登録
- 同じ意味っぽい語はfeature_aliasesに登録
- feature_mentionsにfile_id/folder_path/snippetを登録
- ヒット数を計算
- snippetは最大300文字程度
```

### 10.5 folder_profile

フォルダごとの説明を作る。

PoCではLLMなしでよい。ファイル名・機能ヒット・拡張子・old/archive判定から生成する。

LLMが設定されている場合のみ、LLMで短い説明を生成する。

出力内容:

```text
- folder_path
- folder_type
- summary_short
- main_topics
- representative_files
- warnings
```

### 10.6 similarity

類似機能を計算する。

PoCでは以下のスコアでよい。

```text
score =
  0.40 * same_folder_score
+ 0.30 * same_file_score
+ 0.20 * string_similarity
+ 0.10 * alias_similarity
```

実装要件:

```text
- 同じフォルダに出る機能を類似候補にする
- 同じファイルに出る機能をより高く評価する
- 文字列が近いものを評価する
- feature_similarityに保存する
- reasonを人間が読める文で保存する
```

### 10.7 wiki generator

Markdown地図を生成する。

#### `wiki/folders/<safe_path>.md`

例:

```markdown
# C:\work\ProjectA\docs\design

## このフォルダの主題

ProjectAの基本設計・API設計資料が格納されている可能性があります。

## 含まれる主な機能

- A機能
- B機能
- 共通認証

## 主なファイル

| ファイル | 内容種別 | 関連機能 |
|---|---|---|
| A機能_基本設計.xlsx | Excel | A機能 |
| A機能_API設計.xlsx | Excel | A機能 |

## 注意

- old/archive/backup配下ではありません。
```

#### `wiki/features/<feature>.md`

例:

```markdown
# A機能

## 関連フォルダ

| 関連度 | フォルダ | 種別 | 何が書いてあるか | 主なファイル |
|---|---|---|---|---|
| 高 | C:\work\ProjectA\docs\requirements | requirements | A機能の要件資料候補 | A機能_要件.xlsx |
| 高 | C:\work\ProjectA\docs\design | design | A機能の設計資料候補 | A機能_基本設計.xlsx |

## 類似機能

| 機能 | スコア | 理由 |
|---|---:|---|
| A登録機能 | 0.91 | 同じ設計フォルダ・同じファイルに出現 |

## 根拠スニペット

| ファイル | スニペット |
|---|---|
| C:\work\ProjectA\docs\design\A機能_基本設計.xlsx | ... |
```

#### `wiki/indexes/feature_to_folder_index.md`

機能名からフォルダを引く表。

#### `wiki/indexes/similar_feature_index.md`

類似機能の表。

#### `wiki/log.md`

日次処理ログ。

---

## 11. Query API仕様

FastAPIで実装する。

### 11.1 `GET /health`

レスポンス:

```json
{"status": "ok"}
```

### 11.2 `GET /search-feature?query=A機能`

レスポンス例:

```json
{
  "query": "A機能",
  "normalized_query": "A機能",
  "folders": [
    {
      "path": "C:\\work\\ProjectA\\docs\\design",
      "rank": "high",
      "score": 0.92,
      "folder_type": "design",
      "description": "A機能の設計資料候補",
      "files": [
        {
          "source_path": "C:\\work\\ProjectA\\docs\\design\\A機能_基本設計.xlsx",
          "converted_path": "raw/converted/C_work_ProjectA_docs_design_A機能_基本設計.md",
          "hit_count": 8,
          "snippets": ["..."]
        }
      ],
      "warnings": []
    }
  ]
}
```

### 11.3 `GET /similar-features?query=A機能`

レスポンス例:

```json
{
  "query": "A機能",
  "similar": [
    {
      "feature": "A登録機能",
      "score": 0.91,
      "reason": "同じ設計フォルダ・同じファイルに出現"
    }
  ]
}
```

### 11.4 `GET /folder-profile?path=...`

フォルダ説明を返す。

### 11.5 `GET /evidence?query=A機能`

根拠スニペットを返す。

### 11.6 `POST /ask`

リクエスト:

```json
{
  "question": "Aの機能所在とそれに類似する機能を教えて"
}
```

レスポンス:

```json
{
  "answer": "...",
  "structured": {
    "feature": "A機能",
    "folders": [],
    "similar_features": [],
    "evidence": []
  }
}
```

`/ask` は、まず検索APIを内部呼び出しし、その構造化結果だけをLLMに渡して回答文を生成する。

LLMが未設定の場合は、テンプレートで回答を生成する。

---

## 12. Web UI要件

PoCではシンプルでよい。

### 12.1 トップ画面

入力欄:

```text
Aの機能所在とそれに類似する機能を教えて
```

表示:

```text
- AI回答
- 関連フォルダカード
- 類似機能カード
- 根拠スニペット
- 元ファイルリンクまたはパス
```

### 12.2 構造化表示

回答文だけにしない。以下を必ずカードや表で表示する。

```text
- 関連フォルダ
- 主なファイル
- 類似機能
- 類似理由
- 注意
- 根拠
```

---

## 13. Codex CLI連携

Codex CLIからこの実装を進める前提で、以下を用意する。

### 13.1 Codexが直接実行できるツール

`tools/search_feature.py`

```bash
python tools/search_feature.py "A機能"
```

`tools/similar_features.py`

```bash
python tools/similar_features.py "A機能"
```

`tools/scan_once.py`

```bash
python tools/scan_once.py --config config/default.yaml
```

`tools/rebuild_index.py`

```bash
python tools/rebuild_index.py --config config/default.yaml
```

### 13.2 Codexへの想定プロンプト

```text
このリポジトリの docs/codex_feature_locator_spec.md を読んでください。
Phase 1から順に実装してください。
まずはPoCとして、Python/FastAPI/SQLiteで以下を作ってください。

1. 設定ファイル読み込み
2. 対象フォルダスキャン
3. SQLiteスキーマ作成
4. Markdown変換
5. FTS登録
6. 機能名抽出
7. /search-feature API
8. /similar-features API
9. 最小Web UI
10. pytest

実装後、READMEにセットアップ方法と実行方法を書いてください。
```

### 13.3 非対話実行例

Codex CLIの非対話モードを使う場合は、次のような運用を想定する。

```bash
codex exec "docs/codex_feature_locator_spec.md を読み、Phase 1 のスキャナとSQLite初期化を実装してください。テストも追加してください。"
```

または段階的に実行する。

```bash
codex exec "docs/codex_feature_locator_spec.md の Phase 2 を実装してください。Markdown変換とraw manifestを作ってください。"
```

---

## 14. 実装フェーズ

### Phase 0: プロジェクト初期化

やること:

```text
- pyproject.toml作成
- src/feature_locator構成作成
- config/default.yaml作成
- README作成
- pytest設定
```

完了条件:

```text
- pytestが実行できる
- python -m feature_locator.cli --help が動く
```

### Phase 1: スキャンとDB初期化

やること:

```text
- SQLiteスキーマ作成
- 設定ファイル読み込み
- ファイルスキャン
- 変更検知
- files/folders/change_log登録
```

完了条件:

```text
- テスト用フォルダをスキャンできる
- 新規/更新/削除を検知できる
```

### Phase 2: Markdown変換

やること:

```text
- converter実装
- .md/.txt/.csv対応
- markitdownがあればOffice/PDF対応
- manifest.jsonl出力
```

完了条件:

```text
- 変換結果がraw/convertedに出る
- 失敗時にDBにエラーが残る
```

### Phase 3: FTSと機能抽出

やること:

```text
- raw_fts登録
- ルールベースで機能名抽出
- features/feature_mentions登録
```

完了条件:

```text
- "A機能"を含むテストファイルからfeature_mentionsが作られる
```

### Phase 4: 類似機能

やること:

```text
- 同一フォルダ/同一ファイル/文字列類似でスコア計算
- feature_similarity登録
```

完了条件:

```text
- A機能に対して類似候補が返る
```

### Phase 5: Wiki生成

やること:

```text
- wiki/folders生成
- wiki/features生成
- wiki/indexes生成
- wiki/log.md追記
```

完了条件:

```text
- 人間が読めるMarkdown地図が生成される
```

### Phase 6: Query API

やること:

```text
- FastAPI実装
- /health
- /search-feature
- /similar-features
- /folder-profile
- /evidence
- /ask
```

完了条件:

```text
- curlで検索結果が返る
```

### Phase 7: Web UI

やること:

```text
- 検索フォーム
- AI回答表示
- 関連フォルダカード
- 類似機能カード
- 根拠表示
```

完了条件:

```text
- ブラウザから質問できる
```

### Phase 8: LLM連携

やること:

```text
- LLM provider interface作成
- LLM未設定時はテンプレート回答
- LLM設定時は検索結果だけを渡して回答生成
```

完了条件:

```text
- LLMなしでも動く
- LLMありなら自然文回答が生成される
```

### Phase 9: Codex/MCP連携の準備

やること:

```text
- tools/*.py整備
- API仕様をOpenAPIで公開
- MCP化しやすい関数境界にする
```

完了条件:

```text
- Codex CLIがtools/search_feature.pyを実行して結果を読める
```

---

## 15. 回答生成プロンプト

`src/feature_locator/query/answer.py` に以下の思想を実装する。

システムプロンプト:

```text
あなたは社内ドキュメント探索アシスタントです。

目的:
- 仕様を断定することではなく、見るべきフォルダとファイルを案内すること。
- 回答には必ず根拠となるフォルダ、ファイル、スニペットを含めること。
- 検索結果にないパス・ファイル名を作らないこと。
- old / archive / backup / 廃止 / 旧 配下は現行資料として断定しないこと。
- 類似機能は、同一フォルダ・同一ファイル・別名・類似度スコアなどの根拠を添えること。
- 不明な場合は不明と書くこと。
- 長い仕様要約はしないこと。
```

ユーザー質問と検索結果を渡し、回答を作る。

LLMが未設定の場合は、テンプレートで以下を返す。

```text
{feature} に関連する資料は以下のフォルダにあります。

1. {folder}
   - 内容: {description}
   - 主なファイル: {files}
   - 関連度: {rank}

類似機能:
- {similar_feature}: {reason}

注意:
{warnings}
```

---

## 16. テスト要件

pytestで最低限以下を作る。

```text
test_scanner.py
- 対象拡張子だけ拾う
- 除外ディレクトリを無視する
- 新規/更新/削除を検出する

test_converter.py
- txt/md/csvをrawに出力できる
- 変換失敗をDBに記録できる

test_indexer.py
- raw_ftsに登録できる
- filesテーブルが更新される

test_extractor.py
- A機能を抽出できる
- A画面/A APIなどを抽出できる

test_similarity.py
- 同じファイルに出る機能のスコアが高い

test_query.py
- search_featureがフォルダ・ファイル・スニペットを返す
- similar_featuresが類似機能を返す
```

---

## 17. サンプルデータ

テスト用に以下のようなダミーファイルを作る。

```text
tests/fixtures/work/ProjectA/docs/requirements/A機能_要件.md
tests/fixtures/work/ProjectA/docs/design/A機能_基本設計.md
tests/fixtures/work/ProjectA/docs/design/A登録機能_API設計.md
tests/fixtures/work/ProjectA/test/A機能_テストケース.md
tests/fixtures/work/ProjectA/old_docs/A機能_旧仕様.md
```

内容例:

```markdown
# A機能 要件

A機能では利用者が申請情報を登録する。
A登録機能と連携する。
入力チェック、権限確認、申請状態更新を行う。
```

---

## 18. 受け入れ条件

以下を満たせばPoC完了。

```text
1. python -m feature_locator.cli daily --config config/default.yaml が動く
2. state/index.db が作られる
3. raw/converted にMarkdownが作られる
4. wiki/folders にフォルダページが作られる
5. wiki/features に機能ページが作られる
6. python -m feature_locator.cli search-feature "A機能" が関連フォルダを返す
7. python -m feature_locator.cli similar-features "A機能" が類似機能を返す
8. uvicorn feature_locator.api.app:app --reload でAPIが起動する
9. /search-feature?query=A機能 がJSONを返す
10. Web UIで「Aの機能所在とそれに類似する機能を教えて」と聞ける
11. 回答にフォルダ、ファイル、根拠スニペットが含まれる
12. old_docs配下は注意表示される
13. pytestが通る
```

---

## 19. 実装時の注意

```text
- Windowsパスを正しく扱うこと
- 日本語ファイル名を壊さないこと
- ファイル名を安全なMarkdownファイル名に変換すること
- 文字コードはUTF-8を基本とすること
- 読めないファイルで処理全体を止めないこと
- 大きすぎるファイルは設定に従ってスキップすること
- ログを残すこと
- LLM連携なしでも動作すること
- データを外部送信しない設定をデフォルトにすること
```

---

## 20. 最初にCodexがやるべきこと

Codexはまず以下を実行する。

```text
1. このMarkdownを読む
2. 現在のリポジトリ構成を確認する
3. 足りないディレクトリを作る
4. pyproject.tomlを作る
5. SQLiteスキーマを実装する
6. CLIの骨格を作る
7. テスト用fixtureを作る
8. Phase 1のスキャン機能を実装する
9. pytestを通す
10. READMEに実行方法を書く
```

以降はPhase順に進める。

---

## 21. 完成後の利用イメージ

日次更新:

```bash
python -m feature_locator.cli daily --config config/default.yaml
```

API起動:

```bash
uvicorn feature_locator.api.app:app --reload
```

CLI検索:

```bash
python -m feature_locator.cli ask "Aの機能所在とそれに類似する機能を教えて"
```

Web UI:

```text
http://localhost:8000/
```

Codex CLIからの問い合わせ:

```bash
codex exec "tools/search_feature.py を使って A機能 の所在を調べ、tools/similar_features.py で類似機能も出してください。結果を日本語で簡潔にまとめてください。"
```

---

## 22. 最重要メッセージ

このシステムの本質は以下。

```text
AIに大量ドキュメントを自由探索させるのではない。
検索インデックスが正確に探し、
AIはその結果を人間にわかりやすく説明する。
```

作るものは「LLM Wiki」ではない。

作るものは、

```text
Feature Locator
= 機能所在マップ
= Feature-to-Folder Index
= Folder Map
= AI Query UI
```

である。
