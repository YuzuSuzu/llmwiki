# Feature Locator E2E パイプライン解剖 (Gemini Canvas 追補資料)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | PRES-FL-PIPELINE-WALKTHROUGH-001 |
| 作成日 | 2026-05-25 |
| 位置付け | `04_technical_deepdive.md` の **実行フロー特化版**。01〜04 の補足 |
| 対象 | 直属の上司 + 技術質問者 |
| 想定スライド数 | 本編 10 枚 (各 phase ごとに 1 枚 + 全体俯瞰 + まとめ) |
| ねらい | **「フォルダ探索 → 中身把握 → DB 登録 → 検索 → DB 調査 → AI → 出力」の 7 phase** を、各 phase で **何を / どう実装し / なぜそうしたか / どの情報を出すか** で揃える |

---

## 使い方 (Gemini Canvas)

1. Gemini → 右上「Canvas」モードを ON
2. 下記「===== Gemini に貼る本文 (ここから) =====」〜「===== ここまで =====」をコピー
3. 既存スライド (01〜04) とは **別ファイル** として生成 → 「E2E パイプライン解剖」として接続

---

===== Gemini に貼る本文 (ここから) =====

# 役割

あなたは経験豊富なシステム設計・プレゼン設計のプロフェッショナルです。
以下の素材から、Google Slides 形式 (Canvas) で **本編 10 枚** の **E2E パイプライン解剖資料** を作成してください。

# 発表条件

- **テーマ**: Feature Locator が「フォルダ探索 → ファイルの中身把握 → DB 登録 → Web 検索 → DB 調査 → AI → 出力」の **各段階で何を / どう実装しているか**
- **聴衆**: 直属の上司 (技術背景あり) + 技術質問者
- **トーン**: 各 phase の入力 / 処理 / 出力を構造的に示す / 「なぜそうしたか」を必ず添える / 誇張なし
- **配色**: 落ち着いた業務向け (青系 + グレー、phase ごとに薄い色帯でタグ付け)
- **構成統一**: 各 phase スライドを **「入力 → 処理 → 出力 + なぜこの実装か」** の 4 ブロックで揃える

# 各スライドの内容指示

---

## スライド 1: 表紙

- タイトル: **Feature Locator E2E パイプライン解剖**
- サブタイトル: 7 phase を「入力 → 処理 → 出力 → なぜ」で読む
- 日付: 2026 年 5 月 / 発表者名は空欄
- 左下にアクセントカラー帯 (他資料と統一)

---

## スライド 2: 全体俯瞰 — 7 phase の流れ

**大見出し**: 「データはこの 7 段を通って情報になる」

中央に横長フロー図 (左から右へ):

```
┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐
│ ①探索    │ →  │ ②中身把握 │ → │ ③DB登録 │ →  │ ④Web検索 │ →  │ ⑤DB調査  │ →  │ ⑥AI回答  │ →  │ ⑦出力    │
│ scan     │    │ convert  │    │ index/  │    │ FastAPI │    │ FTS5    │    │ Codex   │    │ JSON +   │
│ pywin32  │    │markitdown│    │ extract │    │ handler │    │ MATCH   │    │ CLI     │    │ HTML +   │
│ + os.walk│    │ + 7抽出器 │    │ + ACL   │    │ + 6 MW  │    │ + ACL   │    │ + 4防御 │    │ audit    │
└─────────┘    └─────────┘    └─────────┘    └─────────┘    └─────────┘    └─────────┘    └─────────┘
   (取り込み bulk = daily で 1〜3 を順次実行)        (検索 query 1 リクエスト = 4〜7 を 1 トランザクションで実行)
```

下部に **2 つのモード** の説明:

| モード | 含まれる phase | トリガ | 頻度 |
|---|---|---|---|
| **取り込み (Ingest)** | ① 探索 → ② 中身把握 → ③ DB 登録 | `feature-locator daily` | 日次 / 手動 |
| **検索 (Query)** | ④ Web 検索 → ⑤ DB 調査 → ⑥ AI → ⑦ 出力 | ユーザリクエスト | リアルタイム |

> 各 phase は **独立 Service**。daily 失敗時は失敗 phase から再開可能。

---

## スライド 3: ① フォルダ探索 (scan)

**大見出し**: 「ファイルシステムを真実源に、差分だけ拾う」

### 入力
- `config.scan.target_roots[]` — 検索対象フォルダ群 (`C:\work\` `E:\漫画\` 等)
- `include_extensions[]` — `.docx .xlsx .pptx .pdf .txt .md .zip .rar` 等
- `exclude_dirs[]` — `node_modules` `__pycache__` 等

### 処理 (技術詳細)

```
ScannerService.run_once()
  │
  ├─ 1. _gather_crawled(target_roots, include_ext, exclude_dirs)
  │     └─ os.walk + os.stat (mtime / size 取得)
  │
  ├─ 2. fetch_existing(engine, root_paths)
  │     └─ SELECT * FROM files WHERE folder_id IN (...)
  │
  ├─ 3. diff_against_db(crawled, existing, staging)
  │     ├─ 新規: crawled に在って DB に無い      → added
  │     ├─ 変更: mtime/size が異なる             → modified
  │     ├─ 削除: DB に在って crawled に無い      → deleted
  │     └─ Office 系は staging に一時 COPY (排他制御回避)
  │
  ├─ 4. _persist(engine, diff, run_id, target_roots)
  │     ├─ folders Upsert (label / path)
  │     ├─ files INSERT / UPDATE (status=active|deleted)
  │     └─ NTFS ACL pull → acl_cache (L2 同期)
  │
  └─ 5. _emit_scan_incident_if_needed(report)
        └─ errors ≥ 10 件で incident emit (10-99: MEDIUM / 100+: HIGH)
```

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| `files` テーブル | file_id / source_path / file_name / mtime / size / status |
| `folders` テーブル | folder_id / folder_path / label (target_root の logical name) |
| `acl_cache` テーブル | (file_id, sid) → allow (L2 キャッシュ更新) |
| `ScanReport` | added / modified / deleted / unchanged / errors の件数 |
| `log/alert/incidents.jsonl` | エラー閾値超過時のみ |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| `os.walk` + `os.stat` で **差分検知**を自前実装 | OS 標準で完結、追加サービス不要 |
| Office 系を **staging に COPY** してから処理 | Word/Excel は Windows 排他ロックがかかる → 直接読むと失敗 |
| **NTFS ACL も同時 pull** | scan = 「現実 (FS) と DB を一致させる時点」だから ACL も同じタイミングで同期 |
| errors を **閾値で incident 化** | 1 件のエラーは正常、大量エラーは権限変更 / drive 障害の予兆 |

---

## スライド 4: ② ファイルの中身を把握 (convert)

**大見出し**: 「Office / PDF を Markdown に統一」

### 入力
- `files.status='active' AND conversion_status='pending'` の行
- 物理ファイル (staging または source_path)

### 処理 (技術詳細)

```
ConverterService.run_once()
  │
  ├─ 1. pending 行を抽出 (LIMIT batch_size)
  │
  ├─ 2. CompositeConverter.convert(file_path)
  │     ├─ TextConverter   ← .txt .md .csv .log
  │     ├─ MarkitdownConverter ← .docx .xlsx .pptx .pdf .html
  │     └─ (将来) PdfOcrConverter ← 画像 PDF
  │
  ├─ 3. 出力 Markdown を <state>/converted/<hash>.md に書き出し
  │
  └─ 4. UPDATE files SET
           converted_path = '<path>',
           conversion_status = 'success' | 'failed' | 'unsupported'
         WHERE file_id = ?
```

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| `state/converted/<hash>.md` | Markdown 化された本文 (Office の表 / 段落 / リストが保持される) |
| `files.converted_path` | 上記 .md への相対パス |
| `files.conversion_status` | `success` / `failed` / `unsupported` |
| `ConverterReport` | converted / skipped / failed |

### Markdown 化の例

| 入力 (`切削.pptx`) | 出力 (`<hash>.md`) |
|---|---|
| スライド 1: 「先端点制御」 (タイトル枠) | `# 先端点制御` |
| スライド 1: 「主軸回転を高速化」(本文枠) | `主軸回転を高速化` |
| スライド 2: 表 (条件 / 値) | `\| 条件 \| 値 \|` の Markdown 表 |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **markitdown** (Microsoft 製) を採用 | Office を Markdown 化する OSS の中で **最も頑健**、追加 LLM 不要 |
| 出力フォーマットを **Markdown に統一** | 後段 (extract / index / AI) が **形式を意識しなくていい** |
| converted ファイルは **content hash でキャッシュ** | 同一ファイルの再 convert を skip → 取り込み時間が短縮 |
| `CompositeConverter` で **拡張子別に振り分け** | テキスト系は markitdown を通さず軽量処理 (1ms vs 100ms) |

---

## スライド 5: ③ DB 登録 (index + extract)

**大見出し**: 「本文を 2 種の FTS5 に同時投入、メタは別経路で抽出」

### 入力
- `files.conversion_status='success' AND extraction_status='pending'`
- `state/converted/<hash>.md` (本文)

### 処理 (技術詳細)

```
ExtractorService.run_once()
  │
  ├─ 1. pending 行を抽出
  │
  ├─ 2. body = Path(converted_path).read_text()
  │     └─ MAX_BODY_BYTES (約 1MB) で切り詰め (FTS5 安全マージン)
  │
  ├─ 3. classification = RuleClassifier.classify(file_path, body[:1000])
  │     └─ ファイル先頭 1KB から category (技術 / 営業 / 経理 …) を推定
  │
  ├─ 4. UPDATE files SET
  │        body = :body,
  │        classifier_category = :cat
  │      WHERE file_id = :id
  │
  └─ 5. ↓ ここで FTS5 トリガが自動発火 ↓
        ├─ raw_fts (unicode61): source_path / file_name / content をindex
        └─ body_fts (trigram):  body のみを 3-gram でindex
```

### FTS5 仮想テーブル 2 種の使い分け

| FTS5 表 | tokenizer | index 対象 | クエリ用途 |
|---|---|---|---|
| `raw_fts` | **unicode61** | source_path / converted_path / folder_path / file_name / content | ファイル名 / パスの **英数字検索** |
| `body_fts` | **trigram** | body のみ | 本文の **日本語 3-gram 検索** (「先端点制御」をフレーズ検索) |

トリガによる自動同期 (SQL 抜粋):

```sql
CREATE TRIGGER raw_fts_after_update_content
  AFTER UPDATE OF body, converted_path ON files BEGIN
    UPDATE raw_fts
       SET content = COALESCE(NEW.body, ''),
           converted_path = COALESCE(NEW.converted_path, '')
     WHERE rowid = NEW.file_id;
END
```

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| `files.body` | 切り詰め済 Markdown 本文 (1MB 以下) |
| `files.classifier_category` | カテゴリ (技術 / 営業 / 経理 / 漫画 / …) |
| `raw_fts` (FTS5) | 外箱 (ファイル名 / パス / content) の転置 index |
| `body_fts` (FTS5) | 本文の 3-gram 転置 index |
| `feature_mentions` (extract が抽出する場合) | feature_id / file_id / snippet (最大 300 文字) |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **FTS5 を 2 つ持つ** (raw_fts + body_fts) | 「外箱検索」と「中身検索」で **最適な tokenizer が違う** から |
| trigram は **追加ビルド不要** (SQLite 3.34+ 同梱) | 形態素辞書のメンテコスト 0 |
| index は **トリガで自動同期** | アプリ側で UPDATE 漏れがあっても DB 整合性が壊れない |
| body を **1MB で切る** | FTS5 の安全マージン + 検索コンテキストとしては十分 |

---

## スライド 6: ④ Web 画面で検索 (FastAPI handler)

**大見出し**: 「リクエストが Service に届くまでに 6 段の middleware を通る」

### 入力
- HTTP GET `/search?q=<query>&limit=20&offset=0`
- Cookie: `session=<token>` (Argon2id ハッシュで検証)

### 処理 (技術詳細)

```
Request (q="先端点制御")
   │
   ▼
┌─────────────────────────────────────┐
│ Audit Middleware (最外)              │ 応答後に audit_log を書く責務を確保
├─────────────────────────────────────┤
│ DummyDelay Middleware                │ 応答時間正規化 (タイミング攻撃対策)
├─────────────────────────────────────┤
│ RateLimit Middleware (3 軸)          │ IP / user / endpoint で token bucket
├─────────────────────────────────────┤
│ Acl Middleware                       │ request.state.acl_query_service を attach
├─────────────────────────────────────┤
│ Obo Middleware                       │ Authorization: OBO ヘッダで委譲 SID を解決
├─────────────────────────────────────┤
│ Auth Middleware (最内)               │ session 検証 → request.state.session
└─────────────────────────────────────┘
   │
   ▼
search_handler(request, q, limit, offset)
   │
   ├─ 1. session から requesting_sid 取得
   ├─ 2. acl_query_service.visible_file_ids(sid) → set[int]
   ├─ 3. SearchService.search(q, limit, offset, visible_file_ids)
   ├─ 4. SearchService.total_matching(q, visible_file_ids)
   └─ 5. Jinja2 で HTML レンダ (HTMX で部分更新)
```

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| HTTP 200 (HTML) | 検索結果 (FeatureHit のリスト + total) |
| `audit_log` テーブル | user_id / endpoint / query_hash / result_count / chain hash |
| Cookie | 既存 session token (更新なし) |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **6 段 middleware を Service の外側に置く** | handler は **業務ロジックだけ** に集中 (1 関数 30 行以内) |
| ACL 解決を **middleware で済ませる** | 全 handler が `request.state.acl_query_service` を共有 → 重複コード 0 |
| **HTMX で部分更新** | SPA を作らずに SSR + 動的更新を両立 → JS ビルド工程 0 |
| 検索クエリは **handler で hash 化してから audit_log** | 平文の検索クエリを監査ログに残さない (PII 配慮) |

---

## スライド 7: ⑤ DB 調査 (FTS5 + ACL filter)

**大見出し**: 「2 種類の FTS5 を 1 クエリで横断、ACL は集合演算で 1 発」

### 入力
- `query = "先端点制御"` (handler から)
- `visible_file_ids: set[int]` (L1 BitMap キャッシュから)
- `limit / offset`

### 処理 (技術詳細)

```
SearchService.search(q, limit, offset, visible_file_ids)
  │
  ├─ 1. _scored_candidates(query) — feature_aliases に対するスコア計算
  │     └─ (現状) Python in-memory ranking。将来 FTS5 BM25 へ移行 (T25)
  │
  ├─ 2. page = candidates[offset : offset+limit]
  │
  ├─ 3. fetch_visible_files_for_features(feature_ids, visible_file_ids)
  │     └─ SQL: SELECT ... FROM feature_mentions m
  │             JOIN files f ON m.file_id = f.file_id
  │            WHERE m.feature_id IN (:ids)
  │              AND f.file_id IN (:visible_file_ids)   ← ACL filter
  │              AND f.status = 'active'
  │
  └─ 4. FeatureHit を組み立てて返す

SearchService.search_bodies(q, limit, visible_file_ids)
  │
  └─ SQL: SELECT b.file_id,
                snippet(body_fts, 0, '<mark>', '</mark>', '…', 30) AS snip,
                f.source_path, f.file_name, fo.label, f.modified_at
            FROM body_fts b
            JOIN files f   ON f.file_id = b.file_id
            JOIN folders fo ON fo.folder_id = f.folder_id
           WHERE body_fts MATCH :q              ← trigram フレーズ検索
             AND f.status = 'active'
           ORDER BY f.modified_at DESC NULLS LAST
           LIMIT :lim
        + Python 側で visible_file_ids ∋ file_id をフィルタ
```

### FTS5 snippet 関数の使い方

```sql
snippet(body_fts, 0, '<mark>', '</mark>', '…', 30)
   │         │   │           │            │   │
   │         │   start タグ  end タグ      │   前後 token 数
   │         column index (0=content)     ellipsis
   table
```

→ 結果例: `…主軸回転と<mark>先端点制御</mark>を組み合わせて切削条件を…`

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| `list[FeatureHit]` | feature_id / canonical_name / score / file_count / project_labels |
| `list[BodyHit]` | file_id / source_path / file_name / snippet (HTML mark 付き) / modified_at |
| `total_matching` | ACL 適用後の総件数 (cursor pagination 用) |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **`body_fts MATCH` をフレーズ検索で発行** | クエリ内のスペースを SQL injection から守る + 部分一致を保証 |
| **snippet() を SQL 側で生成** | アプリ側で本文 1MB を読まずに済む → メモリ 1KB 以下で完了 |
| **ACL filter を SQL の WHERE に押し込む** | DB エンジンが index を使える → join cost が線形 |
| **visible_file_ids を集合 (set) で渡す** | L1 BitMap (pyroaring) との和集合 / 差集合が μs 級 |

---

## スライド 8: ⑥ AI 回答 (Codex CLI + 4 段防御)

**大見出し**: 「検索結果を root として、AI が日本語で答える」

### 入力
- `question = "先端点制御を扱っているファイルは?"` (handler から)
- `requesting_sid` (ACL 解決用)

### 処理 (技術詳細)

```
AskService.ask(question, requesting_sid, user_id)
  │
  ├─ 1. ACL 解決
  │     visible_file_ids = acl_query_service.visible_file_ids(sid)
  │
  ├─ 2. 3 種の検索を並列実行 (asyncio.to_thread)
  │     ├─ search()        ← features ベース  → FeatureHit[]
  │     ├─ search_files()  ← ファイル名検索    → FileHit[]
  │     └─ search_bodies() ← body_fts trigram → BodyHit[]
  │
  ├─ 3. structured_results を組み立て (3 種を結合、JSON 化)
  │
  ├─ 4. llm_adapter.complete(prompt, structured_results)
  │     ├─ Codex CLI (subprocess)
  │     │   └─ --disable browser_use / shell_tool / plugins
  │     │      / network_access / file_write / mcp / ... (計 12 個)
  │     └─ AzureOpenAIAdapter (embedded モード時)
  │
  ├─ 5. 応答 post-check
  │     ├─ regex で URL / img / Markdown link を検出
  │     ├─ 検出時 → external_access_detected incident emit (HIGH)
  │     └─ 検出時 → 応答を固定文字列 + incident_id に差し替え
  │
  ├─ 6. min_latency_sec 未満なら asyncio.sleep で padding
  │     (タイミングサイドチャネル対策、NFR-S-17)
  │
  └─ 7. audit_log に user_id / query_hash / allowed / status を記録
```

### 4 段防御の重ね合わせ

| 段 | 守るもの | 破られたら |
|---|---|---|
| 1 CLI flags (12 個 `--disable`) | プロセス I/O (network / fs / plugins) | → 2 段で止める |
| 2 Prompt で「URL を出すな」 | LLM 出力の自主規制 | → 3 段で止める |
| 3 Post-check (regex) | URL / img の検出 | → 4 段で止める |
| 4 応答遮断 (固定文字列差替) | **ユーザが原文を見ること** | 最後の砦 |

### 出力 (情報)

| 出力先 | 内容 |
|---|---|
| `AskReport.answer` | LLM 回答テキスト (Markdown) |
| `AskReport.citations` | 根拠 file_id 群 (snippet 付き) |
| `AskReport.status` | `ok` / `not_available` / `blocked` / `error` |
| `audit_log` | user_id / query_hash / allowed / latency |
| `incidents.jsonl` (検知時のみ) | external_access_detected |

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **検索 3 種を並列で AI に渡す** | features / file 名 / 本文 の **3 視点から根拠を集める** ことで AI の幻覚を抑制 |
| **structured_results を JSON で渡す** | LLM が「どの file_id を根拠にしたか」を **指し示せる** ようになる |
| **min_latency_sec で応答時間 padding** | 「処理成功 / 失敗」を応答時間差で外部推定できないようにする |
| **応答 post-check + 遮断** | LLM が prompt を破っても、**最後にユーザに渡さない** |

---

## スライド 9: ⑦ 出力 (Response + audit + incident)

**大見出し**: 「3 系統に同時に書く: ユーザ / 監査 / 観測」

### 入力
- handler / service が組み立てた結果オブジェクト

### 処理 (技術詳細)

```
Response 出力時:
   │
   ├─ 1. ユーザ向け
   │     ├─ /search   → HTMX 部分テンプレ (Jinja2)
   │     ├─ /ask      → JSON (FastAPI 自動シリアライズ)
   │     └─ /impact/N → 影響範囲ページ (HTML)
   │
   ├─ 2. 監査向け (AuditMiddleware が最外で処理)
   │     INSERT INTO audit_log
   │       (ts, user_id, endpoint, query_hash, result_count,
   │        prev_hash, row_hash)                    ← hash chain 構築
   │     VALUES (...)
   │
   └─ 3. 観測向け (異常時のみ)
         emit_incident(category=..., severity=..., detail=...)
           │
           ├─ filelock 取得 (cross-process 排他)
           ├─ fingerprint 計算 → 同種異常は count++ で Upsert
           ├─ hash chain (prev_hash + record_hash)
           ├─ 機密マスキング 3 層 (key名 / 値 / ANSI escape)
           └─ atomic write → log/alert/incidents.jsonl
```

### 出力 (情報) — 3 系統まとめ

| 系統 | 形式 | 受け手 | 用途 |
|---|---|---|---|
| **ユーザ** | HTML (HTMX) / JSON | Web 画面 / CLI | 業務利用 |
| **監査** | audit_log (DB) + hash chain | 監査担当 / 法務 | 改竄不可な証跡 |
| **観測** | incidents.jsonl (file) | 別アプリ (SMTP メール) | 5 分以内に管理者通知 |

### 監査ログのフィールド例

```
ts            : 2026-05-25T08:42:17+09:00
user_id       : 47
endpoint      : POST /ask
query_hash    : sha256:7f3c...                      ← 平文クエリは残さない
result_count  : 3
allowed       : true
latency_ms    : 1240
prev_hash     : abc123...
row_hash      : def456...                            ← chain 検証用
```

### incident 出力例 (JSONL 1 行)

```json
{
  "schema_version": "1.0",
  "incident_id": "019E5A4F...",
  "ts": "2026-05-25T08:42:17+09:00",
  "severity": "high",
  "category": "external_access_detected",
  "source": "ask_service.post_check",
  "title": "LLM response contains external URL",
  "detail": { "url_count": 1, "user_id": 47 },
  "fingerprint": "sha256:...",
  "count": 1,
  "runbook": "doc/runbooks/llm_egress_defense.md#section-4"
}
```

### なぜこの実装か

| 決断 | 理由 |
|---|---|
| **3 系統を同時に書く** | ユーザ応答だけ書くと **何が起きたか後から追えない** |
| **audit_log は hash chain で連鎖** | 1 行改竄で全 後続 hash がズレる → 検知可能 |
| **incident は別ファイル (JSONL)** | DB 障害時でもファイルなら書ける + 別アプリが読みやすい |
| **fingerprint で Upsert** | 同種異常の連発で **メール爆撃** を防ぐ (count++ で集約) |
| **filelock で cross-process 安全** | `cli daily` と `serve` が同時に書いても破綻しない |

---

## スライド 10: まとめ — 7 phase が「情報」を作る流れ

**大見出し**: 「データはどこで `情報` に変わるか」

### 各 phase の責務サマリ (1 枚総括表)

| # | Phase | 入力 | 主な技術 | 出力 (情報) |
|---|---|---|---|---|
| ① | scan | target_roots | `os.walk` + 差分検知 + NTFS ACL pull | files / folders / acl_cache |
| ② | convert | files (pending) | markitdown + CompositeConverter | `<hash>.md` (Markdown 統一) |
| ③ | index / extract | converted.md | FTS5 トリガ (raw_fts unicode61 + body_fts trigram) | files.body / raw_fts / body_fts |
| ④ | Web 検索 | HTTP request | FastAPI + 6 段 middleware | 認証済 request + ACL attach |
| ⑤ | DB 調査 | query + ACL | FTS5 MATCH + snippet() + ACL set 演算 | FeatureHit / BodyHit |
| ⑥ | AI | hits + question | Codex CLI + 4 段防御 + 応答 padding | AskReport (answer + citations) |
| ⑦ | 出力 | response + events | HTMX/JSON + hash chain + incident JSONL | 3 系統 (ユーザ / 監査 / 観測) |

### 各 phase に共通する 3 つの設計原則

1. **入力 / 出力を DB か file に明示** — service 間で in-memory 状態を持たない → 単独再実行可能
2. **失敗時の選択肢を持つ** — convert 失敗 = status='failed' で残す / scan 大量エラー = incident emit / AI 異常応答 = 遮断 + incident
3. **観測点を埋め込む** — どの phase からも `emit_incident()` を呼べる → どこで何が起きたか追跡可能

### なぜこの構成で **「情報」** が出せるのか

> **「データ (バイト列)」を「情報 (意味)」に変えるには、文脈と権限が必要**

- ② で **構造 (Markdown)** を与え、
- ③ で **検索可能性 (FTS5)** を与え、
- ④⑤ で **権限 (ACL)** を与え、
- ⑥ で **言語 (自然文)** を与え、
- ⑦ で **証跡 (audit + incident)** を残す

**この 5 つが揃って初めて「業務に使える情報」になる** — 1 つでも欠けたら使えない。

===== ここまで =====

---

## 補足: 既存資料との位置関係

| 資料 | 主目的 | 主スライド数 |
|---|---|---|
| `01_progress_report_outline.md` | 業務価値 (So What) | 本編 13 + Appendix 5 |
| `02_gemini_canvas_prompt.md` | 上記の Canvas プロンプト | (同上) |
| `03_appendix_facts.md` | 事実集 (Q&A) | — |
| `04_technical_deepdive.md` | 技術アーキテクチャ (How / Why) | 本編 12 |
| **`05_pipeline_walkthrough.md` (本資料)** | **E2E パイプライン解剖 (各 phase の入出力)** | **本編 10** |

発表当日の運用想定:
- **メイン提示**: 01 (業務価値)
- **「技術的にどうやっている?」 → 04**
- **「具体的にデータがどう流れる?」 → 05 (本資料)**
- **「数値の裏付けは?」 → 03**

---

## 各 phase スライドの構成統一規則 (作成時に守ること)

| ブロック | 含めるもの |
|---|---|
| **入力** | この phase が受け取るデータ (型 / source) |
| **処理 (技術詳細)** | 主要な擬似コード + key となる SQL / API / ライブラリ呼出 |
| **出力 (情報)** | この phase の終わりにどのテーブル / ファイル / 構造体に何が書かれるか |
| **なぜこの実装か** | 採用理由を 3〜5 行の表で。「代替を選ばなかった理由」を含める |

---

## 参考: 本資料の根拠 (リポジトリ内出典)

| 主張 | 出典 |
|---|---|
| scan の 5 step (crawl → fetch → diff → persist → emit) | `src/feature_locator/application/scanner_service.py` (`run_once`) |
| convert の CompositeConverter | `src/feature_locator/application/converter_service.py` (`_build_default_converter`) |
| extract の body 上限 1MB | `src/feature_locator/application/extractor_service.py` (`MAX_BODY_BYTES`) |
| raw_fts (unicode61) + body_fts (trigram) | `src/feature_locator/db/migrations/versions/20260514_0001_initial_schema.py` + `20260522_0005_add_body_fts_trigram.py` |
| FTS5 トリガによる自動同期 | 同上 (`CREATE TRIGGER raw_fts_after_*`) |
| 6 段 middleware の順序 | `src/feature_locator/api/app.py` (module docstring) |
| `snippet(body_fts, 0, '<mark>', '</mark>', '…', 30)` | `src/feature_locator/similarity/db_gateways.py` (`search_files_by_body`) |
| AskService の 3 種検索並列 + 4 段防御 + min_latency padding | `src/feature_locator/application/llm/ask_service.py` (`ask` / `_ask_inner`) |
| incident JSONL + filelock + hash chain | `doc/runbooks/incident_logging.md` |
| audit_log hash chain | `doc/runbooks/db_operations.md` / `dpapi_key_rotation.md` |
