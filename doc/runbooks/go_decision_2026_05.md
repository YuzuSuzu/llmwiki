# 本番投入最終判定: 観測性 / 異常検知基盤 (T24-BN-b)

| 項目 | 内容 |
|---|---|
| ドキュメント ID | RUNBOOK-GO-DECISION-001 |
| 判定日 | 2026-05-25 |
| 判定者 | devops-architect Agent (DR 最終確認) |
| 対象 | `observability_dashboard.md` v1.5 + `incident_logging.md` v1.6 |
| 関連実装 | T24-BC〜T24-BN の集積 (commit 6c範囲) |

---

## 1. 総合判定: **GO with conditions**

両 Runbook は **Medium 残課題 0 件** まで収束し、設計・実装・テスト・文書のいずれも **本番投入に必要な水準を満たしている**。ただし投入「前」に運用側で物理的に実施する必要のある条件が **3 点** あり、これらを満たすことを条件に GO。

### 1.1 本基盤に到達した品質指標

| 指標 | 値 |
|---|---|
| Runbook 残 Medium (observability) | **0 件** ✅ |
| Runbook 残 Medium (incident_logging) | **0 件** ✅ |
| Runbook 残 Low 合計 | 15 件 (v2.0 以降) |
| 解消済 (累計) | TR-DB 8 件 + TR-INC 20 件 |
| テスト件数 | 306 件全 pass (unit + integration) |
| Runbook 行数合計 | 約 2,700 行 (v1.0 → v1.5/v1.6 まで履歴付き) |

---

## 2. 投入前に必須 (GO conditions、3 件)

### 2.1 `/metrics` の IP allow-list 物理適用

**根拠**: `observability_dashboard.md` §5.1 (Windows Defender Firewall)

```powershell
New-NetFirewallRule -DisplayName "Feature Locator Metrics" `
    -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow `
    -RemoteAddress "<Prometheus サーバ IP>"
```

- アプリ層 `MetricsAclMiddleware` (TR-DB-15) と二段防御
- 片肺だけで投入すると recon リスクが顕在化
- **証跡**: `Get-NetFirewallRule` 出力を変更管理ログに保存

### 2.2 `log/alert/` の NTFS ACL 適用

**根拠**: `incident_logging.md` §2.1.1

```powershell
icacls log\alert /grant:r "DOMAIN\OperationsGroup:(OI)(CI)M" /T
icacls log\alert /grant:r "SYSTEM:(OI)(CI)F" /T
icacls log\alert /deny "Authenticated Users:(OI)(CI)R" /T
```

- incident JSONL は recon 価値の高い情報を含む
- Defense in Depth の最終層
- **証跡**: `icacls log\alert` の出力を変更管理ログに保存

### 2.3 `uvicorn --workers 1` の運用ルール固定

**根拠**: `observability_dashboard.md` §3.1 / M4 (DR Round 1)

- multi-worker で起動すると `prometheus_client.REGISTRY` がプロセス毎独立になり、scrape のたびに別 worker に当たって TTL キャッシュが効かず、メトリクス値がブレる
- SLO 判定そのものが壊れる
- **対応**: systemd / NSSM / タスクスケジューラの起動定義に `--workers 1` を明記、起動スクリプトを git 管理

---

## 3. 本番投入後 1 ヶ月で最初に評価すべき指標 (5 件)

### 3.1 `fl_incidents_emit_failed_count_total` の rate

- **意味**: sink 自体の健全性
- **理想値**: 1 ヶ月で 0
- **異常時**: `_PENDING_FIFO` 上限 100 の妥当性を再評価 (TR-INC-22)

### 3.2 `fl_metrics_collect_errors_total{collector}` の collector 別内訳

- **意味**: どの collector が本番で詰まりやすいか
- **観察項目**: DB / disk / l1_stats のどれが多いか
- **対応**: SLO 設計に反映、M3 self-health の実効性検証

### 3.3 incident JSONL の月末件数 + Upsert 集約率

- **指標**: `(count 合計) / (行数)` の比率
- **異常パターン**:
  - 極端に低い → fingerprint 設計ミス (集約が効いていない)
  - 極端に高い → 本当の異常が埋もれる可能性
- **連動**: TR-INC-14 (N=10,000 閾値) への到達速度予測

### 3.4 `/metrics` の P95 latency と scrape タイムアウト率

- **意味**: 60s TTL キャッシュが意図通り効いているか
- **異常時**: scrape timeout 発生なら TR-DB-25 (collector latency Histogram) 前倒し

### 3.5 複合インシデント発生時の MTTR

- **指標**: alert 発火 → Runbook 参照 → 復旧確認 までの所要時間
- **目標**: 1 ヶ月で 1 件以上発生し、運用者が単独で 30 分以内に対応開始
- **達成時**: 運用者単独対応 (DR 観点 2) の実証完了

---

## 4. Watch List (条件外、推奨)

### 4.1 別アプリチームとのハンドオフ

- **TR-INC-21** (Replay 攻撃対策) は別アプリ側責務として残置中
- 別アプリ実装担当に Runbook §6.2 の検証義務を **明示的に文書化したハンドオフ会** が必要
- 現状は「お願いベース」で、別アプリが実装サボると無音化攻撃が成立する

### 4.2 複合障害時の参照順をクイックリファレンス化

DR で例示された参照順:

```
DB 破損 + 機密漏洩疑い 同時発生:
1st: incident_logging.md §3 Severity → critical 判定の確認
2nd: db_operations.md (incident の runbook リンク経由) → quick_check / リストア
3rd: incident_logging.md §2.5 (verify_chain) → incident JSONL 自体の改竄有無確認
4th: observability_dashboard.md §4 alert 定義 → 同時刻に他 alert が発火していないか時系列照合
```

これを `incident_logging.md` §0 か `observability_dashboard.md` §0 に「クイックリファレンス」として追記推奨 (Low、TR-INC-25 で起票予定)。

### 4.3 integration テストの拡充

- 現状: incident 3 件のみ
- 観測性側の `/metrics` snapshot integration が 0 件 (TR-DB-23 は port Fake で代替済)
- v2.0 計画に組み込み: `/metrics` end-to-end snapshot 1 件追加

---

## 5. 各 DR 観点の評価結果

| # | 観点 | 評価 |
|---|------|------|
| 1 | セキュリティ最低要件 | ✅ 必須表現で書かれ、設定例も実行可能、実装側に二段防御の片側が存在 |
| 2 | 運用者単独対応 | ✅ 判断ツリー + Runbook クロスリンク + Alertmanager 動線一貫 |
| 3 | 見落とし要注意 (sleeper) | ⚠️ TR-INC-21 / TR-DB-14 / TR-INC-14 / TR-INC-19 が要 watch |
| 4 | 2 基盤の連携文書化 | ✅ 責務分離表 + sink 健全性の閉ループ成立 |
| 5 | テスト充足度 | ⚠️ integration 3 件は incident logging に限れば必要十分、`/metrics` snapshot は手動 smoke が事実上の代替 |
| 6 | 新メンバ 1 日立ち上がり | ✅ 半日で全体像、1 日で運用導入可能 |
| 7 | Runbook バージョン管理 | ✅ 解消 ID と T24-BX が 1:1 対応、ロールバック逆引き可能 |
| 8 | 複合障害参照順 | ⚠️ Runbook 内未明示、§0 追記を推奨 |

---

## 6. 結論

**本基盤は本番投入可能水準に到達した**。直近 1 ヶ月の集中投資 (T24-BC〜T24-BN) で:

- **Medium 残課題 0 件** (両 Runbook)
- **306 件全テスト pass**
- **Runbook 2,700 行 (履歴付き)**
- **Hexagonal Architecture 準拠** (TR-DB-17 解消)
- **二段防御セキュリティ** (NW 層 + アプリ層)

を達成。**§2 の 3 つの GO conditions を実施した上で本番 cutover** すれば、§3 の 5 指標を 1 ヶ月見守ることで運用安定性を検証できる。

§4 watch list は次の四半期で順次対応、§5 観点 3 / 5 / 8 は v2.0 計画に統合。

---

## 7. 参照

- `doc/runbooks/observability_dashboard.md` (v1.5)
- `doc/runbooks/incident_logging.md` (v1.6)
- `doc/runbooks/db_operations.md` (v1.2)
- `doc/runbooks/target_roots_change.md` (v1.2)
- `doc/runbooks/acl_sync.md`
- 全 T24-BX commit (`67f0277` 〜 `fc60d53`)

---

*最終 DR 担当: devops-architect Agent (2026-05-25)*
