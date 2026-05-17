# T24-D: TOTP timezone 取扱い修正 (Issue #2 / Critical bug fix)

| 項目 | 値 |
|------|----|
| 種別 | Critical production blocker bug fix |
| 関連 Issue | T24-C で検出された Issue #2 |
| 影響範囲 | admin login MFA + step-up MFA + Web UI 全認証経路 |
| 後方互換 | 一部破壊的変更あり (本文 §6) |
| テスト数 | 696 → **722** (+26) |
| import-linter | 7 contracts kept (維持) |

## 1. 根本原因 — tz-naive datetime の POSIX 仕様の罠

### 現象

JST (UTC+9) で動く Windows 11 サーバ上で、外部 authenticator アプリ
(Google Authenticator / Microsoft Authenticator 等) が生成した正しい TOTP
コードを Web UI 上の login form に入力すると **常に "totp_invalid" で
拒否される** という現象が T24-C 実機検証で確認された。

### 計測

```text
aware ts: 1779002493
naive ts: 1778970093  (diff = -32400s = -9h)
```

サーバ内部の counter が UTC ベースの外部 authenticator より **9 時間 (32400 秒)
過去側** にずれていた。30 秒 step の TOTP では 1080 step 分ずれているので、
window=1 (±90s) では絶対に一致しない。

### 仕組み

- 旧 `Clock.now()` (`src/feature_locator/application/admin/auth_services.py`):
  ```python
  def now(self) -> datetime:
      return datetime.now(UTC).replace(tzinfo=None)
  ```
  → tz-naive UTC datetime を返していた。

- TotpService (`src/feature_locator/domain/services/totp_service.py`):
  ```python
  timestamp = int(now.timestamp())
  ```

- Python 仕様: **tz-naive datetime に対して `.timestamp()` を呼ぶと、
  Python はそれを「ローカルタイム」として解釈する** (POSIX 仕様、
  公式 docs: https://docs.python.org/3/library/datetime.html#datetime.datetime.timestamp )。
  したがって JST 環境では「naive datetime の数値 12:00:00 は JST 12:00:00 を
  表す」と解釈され、UTC エポック秒は `12:00:00 - 09:00 = 03:00:00 UTC` の
  POSIX 秒となる。

- サーバ内部では `now` (naive) も `verify_code(now=now)` 内の `.timestamp()`
  も同じ規約 (naive=local 解釈) で動作するため、**内部生成コード同士は
  一致** していた。が、外部 authenticator は UTC エポック秒を素直に
  計算するため、サーバ内部とは恒久的に 9 時間ずれていた。

## 2. 採用した修正 — 二重防御 (defense in depth)

### 修正 A: `Clock.now()` を tz-aware UTC で返す

`src/feature_locator/application/admin/auth_services.py`

```python
class _UtcClock:
    def now(self) -> datetime:
        return datetime.now(UTC)  # tz-aware UTC
```

### 修正 B: TotpService 側で UTC 解釈を強制 (防御コード)

`src/feature_locator/domain/services/totp_service.py`

```python
def _utc_posix_seconds(now: datetime) -> int:
    if now.tzinfo is None:
        # naive datetime を「UTC として」秒変換 (calendar.timegm は UTC 前提)
        return calendar.timegm(now.utctimetuple())
    return int(now.astimezone(UTC).timestamp())
```

`generate_code` / `verify_code` は `int(now.timestamp())` を
`_utc_posix_seconds(now)` に置換。

### なぜ二重防御か

- **修正 A 単独**では、テストの `FakeClock` が naive を返している既存 696
  テスト群が壊れる可能性がある。
- **修正 B 単独**では、TotpService 以外のクロック利用箇所
  (`session.expires_at`、`user.lockout_until` 等) が naive で残り、
  本番運用での暗黙の前提が露出しない。
- **両方適用** することで:
  - 本番経路は tz-aware UTC で統一され、POSIX 秒変換が安全。
  - テストの `FakeClock` (naive) も TotpService 内で UTC として正規化される
    ため、テストを書き換えずに済む (後方互換)。
  - 将来 `Clock.now()` を他の aware tz で返す実装が現れても、TotpService は
    自前で UTC 正規化するため壊れない。

### 修正 C: glue 層での DB 復元値の正規化

`src/feature_locator/auth/db_gateways.py`

旧 `Clock.now()` が naive UTC を返していた時代に DB に保存された
オフセット無し ISO8601 文字列 (`2026-05-17T12:00:00`) と、新 aware UTC を
比較する際の `TypeError: can't compare offset-naive and offset-aware datetimes`
を回避するため、`_parse_utc_iso` で復元時に **naive を UTC として aware 化**
する。

```python
def _parse_utc_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)
```

これにより既存 DB row (旧スキーマ) も新コードで安全に比較できる。

## 3. DR 3 ラウンドで発見した問題と修正内容

### Round 1

| # | 問題 | 修正 |
|---|------|------|
| 1-1 | DB に保存済の naive iso 文字列と新 aware `Clock.now()` の比較で `TypeError` が起きうる | `_parse_utc_iso` を glue 層に追加し、`_record_to_user` / `_record_to_session` 経由で常に aware UTC で復元 |
| 1-2 | テストの timing race の可能性 (`generate` と `verify` の wall clock 読みが別瞬間) | 修正不要。`valid_window=TOTP_WINDOW` で ±1 step (30s) 吸収済 |

### Round 2

| # | 問題 | 修正 |
|---|------|------|
| 2-1 | `TotpService` 単体テストのみで `AuthenticationService` 経由の受理を担保していない | `test_authentication_service_accepts_external_totp` を追加 (3 TZ × pyotp 外部生成) |
| 2-2 | docstring に POSIX 仕様の罠の説明が薄い | `_utc_posix_seconds` docstring に背景と影響範囲を追記 |

### Round 3

| # | 問題 | 修正 |
|---|------|------|
| 3-1 | `_parse_utc_iso` の単体テストが無く、後方互換性 (旧 naive row 復元) を確実に担保できない | `test_db_gateways_tz.py` を新規追加 (5 ケース) |
| 3-2 | 不正 ISO 入力で silent fallback が無いか確認 | `_parse_utc_iso` は `datetime.fromisoformat` の `ValueError` を伝播 (silent fallback 禁止)、テストで明示 |

## 4. 回帰テスト一覧と検証 TZ

### `tests/unit/auth/test_totp_timezone.py` (21 tests)

| テスト | 観点 | TZ |
|--------|------|----|
| `test_utc_posix_seconds_aware_naive_agree[...]` ×5 | aware/naive が UTC 換算で一致 | UTC / Asia/Tokyo / America/New_York / Europe/London / Pacific/Auckland |
| `test_utc_posix_seconds_naive_is_not_local_interpreted` | naive が UTC として解釈される | (固定 datetime) |
| `test_pyotp_external_code_accepted_by_totp_service[...]` ×3 | **外部 pyotp → サーバ TotpService** で aware UTC | UTC / Asia/Tokyo / America/New_York |
| `test_pyotp_external_code_accepted_when_clock_returns_naive[...]` ×3 | **外部 pyotp → サーバ TotpService** で naive (旧 Clock) | UTC / Asia/Tokyo / America/New_York |
| `test_totp_service_code_accepted_by_pyotp[...]` ×3 | **サーバ TotpService → 外部 pyotp** (逆方向) | UTC / Asia/Tokyo / America/New_York |
| `test_old_bug_repro_naive_local_skew_is_now_fixed` | 旧バグの再発防止 (秒差 0) | (固定 datetime) |
| `test_window_works_with_aware_and_naive` | ±1 step window が aware/naive 両方で一貫 | (固定 datetime) |
| `test_production_clock_returns_tz_aware_utc` | 本番 `_UtcClock` が aware UTC を返す契約 | (実時刻) |
| `test_authentication_service_accepts_external_totp[...]` ×3 | **AuthenticationService 経由** で外部 pyotp 受理 | UTC / Asia/Tokyo / America/New_York |

### `tests/unit/auth/test_db_gateways_tz.py` (5 tests)

| テスト | 観点 |
|--------|------|
| `test_parse_utc_iso_naive_is_treated_as_utc` | オフセット無し ISO は UTC として aware 化される (後方互換) |
| `test_parse_utc_iso_offset_zero_kept` | `+00:00` 付きはそのまま保持 |
| `test_parse_utc_iso_non_utc_offset_normalized_to_utc` | 非 UTC オフセット (例: `+09:00`) は UTC へ正規化 |
| `test_parse_utc_iso_comparable_with_aware_clock_now` | 旧 naive row と新 aware `Clock.now()` の比較で `TypeError` が出ない |
| `test_parse_utc_iso_invalid_raises_value_error` | 不正 ISO は `ValueError` を伝播 (silent fallback 禁止) |

### Windows での TZ テスト実装方針

Windows では `time.tzset()` が利用できないため、`os.environ["TZ"]` を
切替えてもプロセス内 `time` 関数の挙動には反映されない。本テストは
`zoneinfo.ZoneInfo` 経由で aware datetime を作って各 TZ 環境を再現し、
`pyotp` には POSIX エポック秒を直接渡すことで Windows / Linux 双方で
決定論的に動作させた。

## 5. 最終テスト数

| 段階 | テスト数 |
|------|----------|
| Before T24-D | 696 passed |
| Round 1 完了時 | 714 passed (+18) |
| Round 2 完了時 | 717 passed (+21) |
| **Round 3 完了時 (最終)** | **722 passed (+26)** |
| skipped | 11 (環境依存、変化なし) |
| ruff (修正ファイル) | 新規警告 0 |
| import-linter | 7 contracts kept |

## 6. 後方互換性の影響と対応指針

### 影響 A: 既存 admin の TOTP 認証フローの破壊的変更

- **これまで**: サーバ内部生成の TOTP コードが内部一貫性のみで動いており、
  外部 authenticator は機能していなかった (Issue #2)。
- **これから**: 外部 authenticator (Google Authenticator 等) で provisioning
  URI を読み込んだ admin のみが、正しい TOTP コードでログインできる。
- **対応**:
  - 既存 admin の `users.totp_secret` (DPAPI 暗号化 Base32) はそのまま再利用可能。
  - 既存 admin は `feature-locator admin issue-recovery-otpauth` 等で
    provisioning URI を再表示し、authenticator アプリに登録する。
  - 再 enroll (`generate_secret` から再発行) は **不要** (秘密値は維持される)。

### 影響 B: 既存セッションの自動失効

- 既存セッション row の `expires_at` は naive iso だが、新 `_parse_utc_iso`
  で aware UTC として復元される。比較は問題なく動作するが、
  サーバ再起動時に session table を破棄する場合は不要。
- 16 時間 TTL を超えた既存セッションは通常通り失効。短時間の運用継続も問題なし。

### 影響 C: cache 系 (L1/L2 ACL)

- `_clock.now()` を内部で `inserted_at` として保持し相対差分計算するのみ。
  プロセス起動後はすべて aware UTC で統一されるため影響なし。
- テストでは `FakeClock` (naive) を使い続けても、cache 内部で aware/naive 比較が
  混じらないため (FakeClock は 1 プロセス内で完結する) `TypeError` は起きない。

### 影響 D: テスト Fake

- `tests/unit/auth/test_authentication_service.py::FakeClock` は naive datetime
  を保持し続けるが、TotpService 内の `_utc_posix_seconds` が naive を UTC として
  正規化するため、既存テストは無修正で全件通過。

### 運用手順 (本番デプロイ時)

1. デプロイ前: 既存 admin に「次回ログインから authenticator app の TOTP が
   有効になる」旨を周知。
2. デプロイ: 通常通り `mkdocs build && systemctl restart feature-locator`。
3. デプロイ後: admin が初回 login 時に `feature-locator admin
   issue-recovery-otpauth --username <name>` で otpauth URI を取得し、
   authenticator app に登録、現在コードでログイン。
4. 失敗時: `/login` で `totp_invalid` が出続ける場合は時刻同期 (NTP) を確認、
   または `admin user-reset-totp` で再 enroll。

## 7. 変更ファイル一覧

| ファイル | 種別 |
|---------|------|
| `src/feature_locator/application/admin/auth_services.py` | `_UtcClock.now()` を aware UTC に変更 |
| `src/feature_locator/domain/services/totp_service.py` | `_utc_posix_seconds` 追加、generate/verify から利用 |
| `src/feature_locator/domain/ports/clock.py` | Clock Protocol docstring を aware UTC 契約に更新 |
| `src/feature_locator/auth/db_gateways.py` | `_parse_utc_iso` 追加、user/session 復元で利用 |
| `tests/e2e/conftest.py` | `current_totp_code` の docstring/コメント更新 |
| `tests/unit/auth/test_totp_timezone.py` | **新規** 21 tests (TZ 回帰 + pyotp 相互運用 + AuthenticationService E2E) |
| `tests/unit/auth/test_db_gateways_tz.py` | **新規** 5 tests (`_parse_utc_iso` 単体) |
| `pyproject.toml` | dev 依存に `pyotp>=2.9,<3.0`、`tzdata>=2024.1; sys_platform == 'win32'` 追加 |
| `doc/output/54_t24d_totp_timezone_fix.md` | **新規** 本レポート |
