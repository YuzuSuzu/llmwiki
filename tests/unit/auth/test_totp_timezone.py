"""TOTP timezone 取扱いの回帰テスト (T24-D / Issue #2)。

背景:
    旧実装は ``Clock.now()`` で tz-naive UTC を返し、``TotpService`` 内で
    ``int(now.timestamp())`` を呼んでいた。tz-naive datetime の
    ``timestamp()`` は POSIX 仕様で「ローカルタイムとして解釈」される
    ため、サーバが JST (UTC+9) 環境で動く場合は外部 authenticator アプリ
    (Google Authenticator 等) が生成する正しい TOTP コードが恒久的に
    拒否される (totp_invalid) 不具合があった。

本テストは以下を担保する:
1. ``_utc_posix_seconds`` が aware / naive いずれの datetime も
   「UTC として」同じ POSIX 秒を返す。
2. ``TotpService.generate_code`` / ``verify_code`` が **任意の TZ 環境**
   (Asia/Tokyo、UTC、America/New_York) で ``pyotp.TOTP`` と相互運用できる。
3. **外部 (pyotp) → サーバ (TotpService)** 方向の検証が通る。
4. **サーバ (TotpService) → 外部 (pyotp)** 方向の検証が通る。

Notes:
    Windows では ``time.tzset()`` が利用できないため、TZ 環境を切替えても
    プロセス内 ``time`` 関数の挙動には反映されない。本テストは
    ``zoneinfo`` 経由で aware datetime を作り、``Clock`` の振舞いを
    手動で再現する (旧バグ条件 + 修正後ロジックの両方を直接検証する)
    形式とすることで Windows / Linux 双方で決定論的に動作する。
"""

from __future__ import annotations

import calendar
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
import pytest

from feature_locator.domain.services.totp_service import (
    TOTP_WINDOW,
    TotpService,
    _utc_posix_seconds,
)

# ---------------------------------------------------------------------------
# 観点 1: _utc_posix_seconds が aware/naive を UTC として一致させる
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tz_name",
    ["UTC", "Asia/Tokyo", "America/New_York", "Europe/London", "Pacific/Auckland"],
)
def test_utc_posix_seconds_aware_naive_agree(tz_name: str) -> None:
    """aware (任意 TZ) と naive(UTC) の datetime から同じ POSIX 秒を得る。"""
    # 2026-05-17 12:00:00 UTC
    aware_utc = datetime(2026, 5, 17, 12, 0, 0, tzinfo=UTC)
    naive_utc = aware_utc.replace(tzinfo=None)
    # 任意 TZ の aware (UTC と同瞬間)
    aware_local = aware_utc.astimezone(ZoneInfo(tz_name))

    expected = calendar.timegm(aware_utc.utctimetuple())
    assert _utc_posix_seconds(aware_utc) == expected
    assert _utc_posix_seconds(naive_utc) == expected
    assert _utc_posix_seconds(aware_local) == expected


def test_utc_posix_seconds_naive_is_not_local_interpreted() -> None:
    """旧バグ条件の再現防止: naive datetime は **UTC として** 解釈される。

    Python 標準の ``datetime.timestamp()`` を JST 環境で呼ぶと
    9 時間ずれるが、本関数経由なら一致する。
    """
    naive = datetime(2026, 5, 17, 12, 0, 0)
    aware = naive.replace(tzinfo=UTC)
    # 修正後は naive でも aware (UTC) と完全一致する
    assert _utc_posix_seconds(naive) == _utc_posix_seconds(aware)


# ---------------------------------------------------------------------------
# 観点 2: TotpService と pyotp の相互運用 (任意の TZ ベース wall clock)
# ---------------------------------------------------------------------------

_INTEROP_TZS = ["UTC", "Asia/Tokyo", "America/New_York"]


@pytest.mark.parametrize("tz_name", _INTEROP_TZS)
def test_pyotp_external_code_accepted_by_totp_service(tz_name: str) -> None:
    """外部 authenticator (pyotp) 生成コード → サーバ TotpService が accept。

    "サーバの ``Clock.now()`` が tz-aware UTC を返す" 想定を再現する。
    """
    secret = pyotp.random_base32()
    totp_ext = pyotp.TOTP(secret)
    service = TotpService()

    # サーバ wall clock を「指定 TZ ベース」で組み立て、aware UTC に正規化
    # (本番 ``_UtcClock`` の振舞いを再現)
    local_now = datetime.now(ZoneInfo(tz_name))
    aware_utc_now = local_now.astimezone(UTC)

    # pyotp は POSIX 秒で動くので、同じ瞬間の POSIX 秒を渡す
    posix_now = int(aware_utc_now.timestamp())
    external_code = totp_ext.at(posix_now)

    assert service.verify_code(secret, external_code, now=aware_utc_now) is True


@pytest.mark.parametrize("tz_name", _INTEROP_TZS)
def test_pyotp_external_code_accepted_when_clock_returns_naive(tz_name: str) -> None:
    """旧 Clock 仕様 (naive UTC) でも、TotpService の defense で accept される。

    後方互換: 既存テストの ``FakeClock`` は naive を返すが、それでも
    外部 (pyotp) と整合する。
    """
    secret = pyotp.random_base32()
    totp_ext = pyotp.TOTP(secret)
    service = TotpService()

    local_now = datetime.now(ZoneInfo(tz_name))
    aware_utc_now = local_now.astimezone(UTC)
    naive_utc_now = aware_utc_now.replace(tzinfo=None)  # 旧 Clock 振舞い再現

    posix_now = int(aware_utc_now.timestamp())
    external_code = totp_ext.at(posix_now)

    # naive で渡しても OK でなければ T24-D 修正前の不具合に逆戻り
    assert service.verify_code(secret, external_code, now=naive_utc_now) is True


@pytest.mark.parametrize("tz_name", _INTEROP_TZS)
def test_totp_service_code_accepted_by_pyotp(tz_name: str) -> None:
    """サーバ TotpService 生成コード → 外部 pyotp が accept (逆方向)。"""
    secret = pyotp.random_base32()
    totp_ext = pyotp.TOTP(secret)
    service = TotpService()

    local_now = datetime.now(ZoneInfo(tz_name))
    aware_utc_now = local_now.astimezone(UTC)
    posix_now = int(aware_utc_now.timestamp())

    server_code = service.generate_code(secret, now=aware_utc_now)

    assert totp_ext.verify(server_code, for_time=posix_now, valid_window=TOTP_WINDOW)


def test_old_bug_repro_naive_local_skew_is_now_fixed() -> None:
    """旧バグの恒久回帰: naive UTC を渡しても POSIX 秒がローカル解釈で
    ずれる事象が起きないことを確認する。

    旧コードでは ``int(datetime(...).timestamp())`` が JST 環境で
    9 時間 (32400 秒) 大きい値になっていた。修正後はゼロ差。
    """
    naive = datetime(2026, 5, 17, 12, 0, 0)
    aware = naive.replace(tzinfo=UTC)
    diff = _utc_posix_seconds(aware) - _utc_posix_seconds(naive)
    assert diff == 0, f"timezone skew detected: {diff}s (expected 0)"


# ---------------------------------------------------------------------------
# 観点 3: ±1 step window が aware/naive どちらでも一貫
# ---------------------------------------------------------------------------


def test_window_works_with_aware_and_naive() -> None:
    """±30s ずらしたコードが aware/naive 双方で受理される (window 一貫性)。"""
    service = TotpService()
    secret = service.generate_secret()
    base_aware = datetime(2026, 5, 17, 12, 0, 0, tzinfo=UTC)
    base_naive = base_aware.replace(tzinfo=None)

    past_aware = base_aware - timedelta(seconds=30)
    code = service.generate_code(secret, now=past_aware)

    assert service.verify_code(secret, code, now=base_aware) is True
    assert service.verify_code(secret, code, now=base_naive) is True


# ---------------------------------------------------------------------------
# 観点 4: _UtcClock が tz-aware UTC を返す (本番 Clock の契約)
# ---------------------------------------------------------------------------


def test_production_clock_returns_tz_aware_utc() -> None:
    """``_UtcClock().now()`` は tz-aware UTC を返す (T24-D 契約)。"""
    from feature_locator.application.admin.auth_services import _UtcClock

    now = _UtcClock().now()
    assert now.tzinfo is not None, "production clock must return tz-aware datetime"
    assert now.utcoffset() == timedelta(0), "production clock must be UTC"


# ---------------------------------------------------------------------------
# 観点 5: AuthenticationService 経由の外部 TOTP 受理 (E2E 的)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tz_name", _INTEROP_TZS)
def test_authentication_service_accepts_external_totp(tz_name: str) -> None:
    """``AuthenticationService.authenticate`` が **外部 pyotp 生成コード** を
    受理する (admin の login MFA、step-up MFA 双方の代表シナリオ)。

    T24-D の本丸: 「外部 authenticator が常に totp_invalid」バグの完全回帰。
    """
    from feature_locator.domain.services.auth_service import (
        Argon2PasswordHasher,
        AuthenticationService,
        AuthFailureReason,
        Sha256SessionTokenGenerator,
    )

    # Fake gateways (重複定義回避のため test_authentication_service.py のものを再利用)
    from tests.unit.auth.test_authentication_service import (
        FakeClock,
        FakeSessionsGateway,
        FakeUsersGateway,
    )

    # サーバ wall clock を「指定 TZ ベース」で aware UTC に正規化
    local_now = datetime.now(ZoneInfo(tz_name))
    aware_utc_now = local_now.astimezone(UTC)
    # AuthenticationService が使う Clock は aware UTC を返す (本番再現)
    clock = FakeClock(aware_utc_now)

    secret = pyotp.random_base32()
    external_code = pyotp.TOTP(secret).at(int(aware_utc_now.timestamp()))

    users = FakeUsersGateway()
    sessions = FakeSessionsGateway()
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)
    users.insert(
        username="admin",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-99",
        is_admin=True,
        totp_secret=secret,
    )
    service = AuthenticationService(
        users=users,
        sessions=sessions,
        password_hasher=hasher,
        token_generator=Sha256SessionTokenGenerator(),
        totp_service=TotpService(),
        clock=clock,
    )

    result = service.authenticate("admin", "pw", external_code)
    assert result.ok is True, f"expected accept, got {result.reason} (tz={tz_name})"
    assert result.reason == AuthFailureReason.OK
