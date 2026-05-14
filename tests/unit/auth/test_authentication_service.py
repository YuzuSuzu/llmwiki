"""AuthenticationService の単体テスト (T07 Phase 9a)。

In-memory Fake gateway + FakeClock で決定論的に検証する。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from feature_locator.domain.models.auth import Session, User, UserStatus
from feature_locator.domain.services.auth_service import (
    LOCKOUT_DURATION_MINUTES,
    LOCKOUT_THRESHOLD,
    Argon2PasswordHasher,
    AuthenticationService,
    AuthFailureReason,
    Sha256SessionTokenGenerator,
)
from feature_locator.domain.services.totp_service import TotpService

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeClock:
    """手動進行のテスト用 ``Clock``。"""

    def __init__(self, start: datetime) -> None:
        """初期化。"""
        self._now = start

    def now(self) -> datetime:
        """現在時刻を返す (進行は ``advance`` で)。"""
        return self._now

    def monotonic(self) -> float:
        """ダミー単調クロック (本テストでは未使用)。"""
        return self._now.timestamp()

    def advance(self, delta: timedelta) -> None:
        """時間を進める。"""
        self._now = self._now + delta


class FakeUsersGateway:
    """in-memory UsersGateway 実装。"""

    def __init__(self) -> None:
        """初期化。"""
        self.users: dict[int, User] = {}
        self.password_hashes: dict[int, str] = {}
        self.totp_secrets: dict[int, str | None] = {}
        self._seq = 0

    def insert(
        self,
        *,
        username: str,
        password_hash: str,
        sid: str | None,
        is_admin: bool,
        totp_secret: str | None = None,
        status: UserStatus = UserStatus.ACTIVE,
    ) -> User:
        """テスト用挿入 (内部 ID 自動採番)。"""
        self._seq += 1
        user = User(
            user_id=self._seq,
            username=username,
            display_name=None,
            sid=sid,
            is_admin=is_admin,
            status=status,
            failed_attempts=0,
            lockout_until=None,
            created_at="2026-01-01T00:00:00",
            updated_at="2026-01-01T00:00:00",
        )
        self.users[user.user_id] = user
        self.password_hashes[user.user_id] = password_hash
        self.totp_secrets[user.user_id] = totp_secret
        return user

    def get_user_by_username(self, username: str) -> User | None:
        """username で検索。"""
        for u in self.users.values():
            if u.username == username:
                return u
        return None

    def get_user_by_id(self, user_id: int) -> User | None:
        """user_id で検索。"""
        return self.users.get(user_id)

    def get_password_hash(self, user_id: int) -> str | None:
        """hash 取得。"""
        return self.password_hashes.get(user_id)

    def get_totp_secret(self, user_id: int) -> str | None:
        """secret 取得。"""
        return self.totp_secrets.get(user_id)

    def increment_failed_attempts(self, user_id: int) -> int:
        """失敗回数 +1。"""
        u = self.users[user_id]
        new = u.failed_attempts + 1
        self.users[user_id] = replace(u, failed_attempts=new)
        return new

    def reset_failed_attempts(self, user_id: int) -> None:
        """失敗回数 0 + lockout 解除。"""
        u = self.users[user_id]
        self.users[user_id] = replace(u, failed_attempts=0, lockout_until=None)

    def set_lockout(self, user_id: int, until: datetime) -> None:
        """lockout_until 設定。"""
        u = self.users[user_id]
        self.users[user_id] = replace(u, lockout_until=until)

    def update_password_hash(self, user_id: int, new_hash: str) -> None:
        """hash 更新。"""
        self.password_hashes[user_id] = new_hash


class FakeSessionsGateway:
    """in-memory SessionsGateway 実装。"""

    def __init__(self) -> None:
        """初期化。"""
        self.sessions: dict[str, Session] = {}
        self.insert_calls: int = 0

    def insert_session(
        self,
        *,
        session_id: str,
        user_id: int,
        token_hash: str,
        csrf_token_hash: str,
        expires_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
    ) -> bool:
        """セッション登録。"""
        self.insert_calls += 1
        if session_id in self.sessions:
            return False
        self.sessions[session_id] = Session(
            session_id=session_id,
            user_id=user_id,
            token_hash=token_hash,
            csrf_token_hash=csrf_token_hash,
            expires_at=expires_at,
            last_totp_at=None,
            step_up_verified_at=None,
            ip_address=ip_address,
            user_agent=user_agent,
            created_at="2026-01-01T00:00:00",
        )
        return True

    def get_session(self, session_id: str) -> Session | None:
        """session_id 検索。"""
        return self.sessions.get(session_id)

    def update_session_step_up(
        self,
        session_id: str,
        *,
        last_totp_at: datetime,
        step_up_verified_at: datetime | None,
    ) -> bool:
        """TOTP / step-up 時刻更新。"""
        s = self.sessions.get(session_id)
        if s is None:
            return False
        self.sessions[session_id] = replace(
            s,
            last_totp_at=last_totp_at,
            step_up_verified_at=step_up_verified_at or s.step_up_verified_at,
        )
        return True

    def delete_session(self, session_id: str) -> bool:
        """セッション削除。"""
        return self.sessions.pop(session_id, None) is not None


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def hasher() -> Argon2PasswordHasher:
    """テスト軽量化のため低 cost パラメータ。"""
    return Argon2PasswordHasher(time_cost=1, memory_cost_kib=8 * 1024, parallelism=1)


@pytest.fixture
def clock() -> FakeClock:
    """2026-05-14 12:00:00 開始。"""
    return FakeClock(datetime(2026, 5, 14, 12, 0, 0))


@pytest.fixture
def totp() -> TotpService:
    """TotpService インスタンス。"""
    return TotpService()


@pytest.fixture
def auth(
    hasher: Argon2PasswordHasher,
    clock: FakeClock,
    totp: TotpService,
) -> tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway]:
    """AuthenticationService + Fake gateways 一式。"""
    users = FakeUsersGateway()
    sessions = FakeSessionsGateway()
    service = AuthenticationService(
        users=users,
        sessions=sessions,
        password_hasher=hasher,
        token_generator=Sha256SessionTokenGenerator(),
        totp_service=totp,
        clock=clock,
    )
    return service, users, sessions


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_authenticate_success_for_normal_user(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """正常系: 非 admin の認証成功でセッションが発行される。"""
    service, users, sessions = auth
    users.insert(
        username="alice",
        password_hash=hasher.hash("secret"),
        sid="S-1-5-21-1",
        is_admin=False,
    )
    result = service.authenticate("alice", "secret")
    assert result.ok is True
    assert result.reason == AuthFailureReason.OK
    assert result.session is not None
    assert result.plaintext_token is not None
    assert result.plaintext_csrf is not None
    assert len(sessions.sessions) == 1


def test_authenticate_failure_increments_failed_attempts(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """パスワード不一致時に failed_attempts が +1 される。"""
    service, users, _ = auth
    u = users.insert(
        username="bob",
        password_hash=hasher.hash("correct"),
        sid="S-1-5-21-2",
        is_admin=False,
    )
    result = service.authenticate("bob", "wrong")
    assert result.ok is False
    assert result.reason == AuthFailureReason.BAD_PASSWORD
    assert users.users[u.user_id].failed_attempts == 1


def test_authenticate_lockout_after_threshold(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    clock: FakeClock,
) -> None:
    """連続失敗 LOCKOUT_THRESHOLD 回で lockout_until が設定される。"""
    service, users, _ = auth
    u = users.insert(
        username="carol",
        password_hash=hasher.hash("correct"),
        sid="S-1-5-21-3",
        is_admin=False,
    )
    for _ in range(LOCKOUT_THRESHOLD):
        service.authenticate("carol", "wrong")
    locked = users.users[u.user_id]
    assert locked.failed_attempts >= LOCKOUT_THRESHOLD
    assert locked.lockout_until is not None
    expected_min = clock.now() + timedelta(minutes=LOCKOUT_DURATION_MINUTES - 1)
    assert locked.lockout_until >= expected_min


def test_authenticate_rejects_during_lockout(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    clock: FakeClock,
) -> None:
    """lockout 期間中は正しいパスワードでも LOCKED_OUT。"""
    service, users, _ = auth
    u = users.insert(
        username="dave",
        password_hash=hasher.hash("correct"),
        sid="S-1-5-21-4",
        is_admin=False,
    )
    users.set_lockout(u.user_id, clock.now() + timedelta(minutes=10))
    result = service.authenticate("dave", "correct")
    assert result.ok is False
    assert result.reason == AuthFailureReason.LOCKED_OUT


def test_authenticate_lockout_expires_with_time(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    clock: FakeClock,
) -> None:
    """lockout_until を超過したら認証可能になる。"""
    service, users, _ = auth
    u = users.insert(
        username="eve",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-5",
        is_admin=False,
    )
    users.set_lockout(u.user_id, clock.now() + timedelta(minutes=5))
    clock.advance(timedelta(minutes=10))
    result = service.authenticate("eve", "pw")
    assert result.ok is True


def test_authenticate_disabled_user(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """disabled ユーザは認証失敗。"""
    service, users, _ = auth
    users.insert(
        username="frank",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-6",
        is_admin=False,
        status=UserStatus.DISABLED,
    )
    result = service.authenticate("frank", "pw")
    assert result.ok is False
    assert result.reason == AuthFailureReason.DISABLED


def test_authenticate_unknown_user(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
) -> None:
    """存在しないユーザは UNKNOWN_USER。"""
    service, _, _ = auth
    result = service.authenticate("ghost", "pw")
    assert result.ok is False
    assert result.reason == AuthFailureReason.UNKNOWN_USER


def test_authenticate_unmapped_sid(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """SID 未マップのユーザは UNMAPPED_SID。"""
    service, users, _ = auth
    users.insert(
        username="hank",
        password_hash=hasher.hash("pw"),
        sid=None,
        is_admin=False,
    )
    result = service.authenticate("hank", "pw")
    assert result.ok is False
    assert result.reason == AuthFailureReason.UNMAPPED_SID


def test_authenticate_admin_requires_totp(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    totp: TotpService,
) -> None:
    """admin で TOTP 未入力なら TOTP_REQUIRED。"""
    service, users, _ = auth
    secret = totp.generate_secret()
    users.insert(
        username="iris",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-9",
        is_admin=True,
        totp_secret=secret,
    )
    result = service.authenticate("iris", "pw")
    assert result.ok is False
    assert result.reason == AuthFailureReason.TOTP_REQUIRED


def test_authenticate_admin_with_invalid_totp(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    totp: TotpService,
) -> None:
    """誤った TOTP コードは TOTP_INVALID。"""
    service, users, _ = auth
    secret = totp.generate_secret()
    users.insert(
        username="jack",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-10",
        is_admin=True,
        totp_secret=secret,
    )
    result = service.authenticate("jack", "pw", "000000")
    assert result.ok is False
    assert result.reason == AuthFailureReason.TOTP_INVALID


def test_authenticate_admin_with_valid_totp(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    totp: TotpService,
    clock: FakeClock,
) -> None:
    """正しい TOTP コードで認証成功 + step_up_verified_at が記録される。"""
    service, users, sessions = auth
    secret = totp.generate_secret()
    users.insert(
        username="kim",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-11",
        is_admin=True,
        totp_secret=secret,
    )
    code = totp.generate_code(secret, now=clock.now())
    result = service.authenticate("kim", "pw", code)
    assert result.ok is True, result.reason
    assert result.session is not None
    stored = sessions.sessions[result.session.session_id]
    assert stored.last_totp_at is not None
    assert stored.step_up_verified_at is not None


def test_verify_session_success(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """発行後 verify_session で User+Session が返る。"""
    service, users, _ = auth
    users.insert(
        username="lily",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-12",
        is_admin=False,
    )
    auth_result = service.authenticate("lily", "pw")
    assert auth_result.ok and auth_result.session and auth_result.plaintext_token
    verified = service.verify_session(
        auth_result.session.session_id, auth_result.plaintext_token
    )
    assert verified is not None
    assert verified.user.username == "lily"


def test_verify_session_rejects_wrong_token(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """改竄 token は None。"""
    service, users, _ = auth
    users.insert(
        username="mia",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-13",
        is_admin=False,
    )
    auth_result = service.authenticate("mia", "pw")
    assert auth_result.ok and auth_result.session
    assert service.verify_session(auth_result.session.session_id, "bogus") is None


def test_verify_session_rejects_expired(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
    clock: FakeClock,
) -> None:
    """expires_at 経過後は None。"""
    service, users, _ = auth
    users.insert(
        username="noa",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-14",
        is_admin=False,
    )
    auth_result = service.authenticate("noa", "pw")
    assert auth_result.ok and auth_result.session and auth_result.plaintext_token
    clock.advance(timedelta(hours=2))
    assert (
        service.verify_session(auth_result.session.session_id, auth_result.plaintext_token)
        is None
    )


def test_logout_removes_session(
    auth: tuple[AuthenticationService, FakeUsersGateway, FakeSessionsGateway],
    hasher: Argon2PasswordHasher,
) -> None:
    """logout 後はセッションが消えて verify が None。"""
    service, users, sessions = auth
    users.insert(
        username="omar",
        password_hash=hasher.hash("pw"),
        sid="S-1-5-21-15",
        is_admin=False,
    )
    auth_result = service.authenticate("omar", "pw")
    assert auth_result.ok and auth_result.session
    sid_value = auth_result.session.session_id
    assert service.logout(sid_value) is True
    assert sid_value not in sessions.sessions
    assert service.logout(sid_value) is False
