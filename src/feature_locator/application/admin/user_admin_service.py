"""管理者向けユーザ管理ユースケース (T07 Phase 9a)。

責務:
- ``add_user``: SID 解決 + パスワード hash + admin の TOTP secret 生成。
- ``list_users``: ``users`` 一覧 (sid マスク表示はプレゼンテーション層で実施)。
- ``disable_user``: 論理削除 (status=disabled)。
- ``reset_totp``: 管理者 TOTP 再発行 + provisioning URI。

import-linter 整合:
    本モジュールは ``application`` 層なので ``db.raw`` を直接 import せず、
    ``feature_locator.auth.db_gateways`` 経由で操作する。
    また ``infrastructure.credential`` (pywin32) を Port 経由で受け取り、
    Windows 非依存テストでは ``FakeSidResolver`` を注入する。

参照: doc/output/01_requirements.md v1.0 FR-23 (ユーザ管理 CLI)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.engine import Engine

from feature_locator.auth import user_admin_gateway
from feature_locator.auth.db_gateways import SqlAlchemyUsersGateway
from feature_locator.auth.totp_secret_storage import TotpSecretStorage
from feature_locator.db.connection import create_app_engine, get_default_db_path
from feature_locator.domain.models.auth import User, UserRole
from feature_locator.domain.ports.password_hasher import PasswordHasher
from feature_locator.domain.ports.sid_resolver import SidResolver
from feature_locator.domain.services.auth_service import (
    Argon2PasswordHasher,
)
from feature_locator.domain.services.totp_service import TotpService
from feature_locator.infrastructure.credential.dpapi_provider import (
    CredentialProvider,
    DpapiCredentialProvider,
    DpapiScope,
    FakeCredentialProvider,
)

logger = logging.getLogger(__name__)


def _default_totp_secret_storage(
    *, scope: DpapiScope = "machine"
) -> TotpSecretStorage:
    """環境に応じた既定の ``TotpSecretStorage`` を選択する (NFR-S-23, AUD-C-1)。

    Windows + pywin32 が利用可能なら DPAPI を使い、それ以外
    (Linux CI / Windows でも pywin32 不在の dev) は ``FakeCredentialProvider``
    を用いる。Fake は本番には流用しないことが ``dpapi_provider`` 側で
    docstring 警告済。

    Returns:
        Lazily 構築された ``TotpSecretStorage``。
    """
    provider: CredentialProvider
    try:
        provider = DpapiCredentialProvider()
    except RuntimeError:
        # pywin32 不在環境 (Linux CI / dev) は Fake にフォールバック
        logger.info(
            "TOTP secret storage: pywin32 unavailable, using FakeCredentialProvider"
        )
        provider = FakeCredentialProvider()
    return TotpSecretStorage(provider, scope=scope)


@dataclass(frozen=True)
class AddUserResult:
    """``UserAdminService.add_user`` の戻り値。

    Attributes:
        user_id: 作成された user_id。
        user: 取得した ``User`` ドメインモデル。
        totp_provisioning_uri: admin の場合のみ非 None。
        totp_secret: admin の場合のみ非 None (CLI 表示直後に破棄)。
    """

    user_id: int
    user: User
    totp_provisioning_uri: str | None
    totp_secret: str | None


@dataclass(frozen=True)
class ResetTotpResult:
    """``UserAdminService.reset_totp`` の戻り値。"""

    user_id: int
    totp_secret: str
    provisioning_uri: str


class UserAdminService:
    """管理者ユースケース (CLI + Web 管理画面共用)。"""

    def __init__(
        self,
        *,
        engine: Engine,
        password_hasher: PasswordHasher,
        totp_service: TotpService,
        sid_resolver: SidResolver | None,
        totp_secret_storage: TotpSecretStorage | None = None,
    ) -> None:
        """初期化。

        Args:
            engine: SQLAlchemy ``Engine``。
            password_hasher: ``PasswordHasher`` Port 実装。
            totp_service: TOTP サービス。
            sid_resolver: SID 解決 Port (None で SID 自動解決無効)。
            totp_secret_storage: TOTP secret を DPAPI で wrap する Storage。
                ``None`` の場合は実行環境に応じて自動選択 (Windows + pywin32 →
                DPAPI、それ以外 → Fake)。NFR-S-23 (DPAPI スコープ、AUD-C-1)
                対応として、DB 保存前に必ず ``store`` を介す。
        """
        self._engine = engine
        self._hasher = password_hasher
        self._totp = totp_service
        self._sid_resolver = sid_resolver
        self._users = SqlAlchemyUsersGateway(engine)
        self._admin_gw = user_admin_gateway
        self._totp_storage = totp_secret_storage or _default_totp_secret_storage()

    @classmethod
    def from_db_path(
        cls,
        db_path: str | Path | None = None,
        *,
        password_hasher: PasswordHasher | None = None,
        totp_service: TotpService | None = None,
        sid_resolver: SidResolver | None = None,
        totp_secret_storage: TotpSecretStorage | None = None,
        engine: Engine | None = None,
    ) -> UserAdminService:
        """DB パスから ``UserAdminService`` を生成する (CLI 用ファクトリ)。

        Args:
            db_path: DB パス。
            password_hasher: 注入する PasswordHasher。
            totp_service: 注入する TotpService。
            sid_resolver: SID 解決 Port。
            totp_secret_storage: TOTP secret 保管ストレージ。
            engine: 共有 SQLAlchemy ``Engine`` (T24-M)。``None`` の場合は
                ``db_path`` から ``create_app_engine`` で生成する従来動作。
                AppContainer / orchestrator から共有 engine を注入することで
                コネクションプールを共有する。
        """
        path = str(db_path) if db_path is not None else get_default_db_path()
        real_engine = engine if engine is not None else create_app_engine(path)
        hasher = password_hasher or Argon2PasswordHasher()
        totp = totp_service or TotpService()
        return cls(
            engine=real_engine,
            password_hasher=hasher,
            totp_service=totp,
            sid_resolver=sid_resolver,
            totp_secret_storage=totp_secret_storage,
        )

    # ---------------------------------------------------------------
    # ユースケース
    # ---------------------------------------------------------------

    def add_user(
        self,
        username: str,
        *,
        password: str,
        display_name: str | None = None,
        is_admin: bool = False,
        sid: str | None = None,
        lookup_sid: bool = False,
        role: UserRole | str | None = None,
    ) -> AddUserResult:
        """新規ユーザを作成する。

        Args:
            username: ログイン名。
            password: 平文パスワード (内部で Argon2id hash 化)。
            display_name: 表示名。
            is_admin: 管理者フラグ (True で TOTP 強制)。
            sid: 明示的に SID を指定する場合。
            lookup_sid: True かつ ``sid is None`` で SidResolver を呼ぶ。
            role: ロール (``UserRole`` または文字列)。指定なしの場合は
                ``is_admin=True`` → ``ADMIN``、それ以外は ``GENERAL`` に
                自動決定する。``audit_viewer`` は ``is_admin=False`` の場合のみ
                指定可能 (T22-B R2-N-3)。

        Returns:
            ``AddUserResult``。

        Raises:
            ValueError: username / password が空、既に存在する場合、または
                role と is_admin の整合性が崩れている場合。
        """
        if not username:
            raise ValueError("username must not be empty")
        if not password:
            raise ValueError("password must not be empty")

        # ---- role 解決 (T22-B) ----
        resolved_role: UserRole
        if role is None:
            resolved_role = UserRole.ADMIN if is_admin else UserRole.GENERAL
        else:
            try:
                resolved_role = role if isinstance(role, UserRole) else UserRole(role)
            except ValueError as exc:
                raise ValueError(f"invalid role: {role!r}") from exc
            # is_admin と role の整合性チェック (audit_viewer は admin 兼任不可)。
            if is_admin and resolved_role != UserRole.ADMIN:
                raise ValueError(
                    "is_admin=True requires role='admin' (audit_viewer cannot be admin)"
                )
            if resolved_role == UserRole.ADMIN and not is_admin:
                raise ValueError(
                    "role='admin' requires is_admin=True (TOTP 必須)"
                )

        resolved_sid: str | None = sid
        if resolved_sid is None and lookup_sid and self._sid_resolver is not None:
            resolved_sid = self._sid_resolver.resolve_username_to_sid(username)
            if resolved_sid is None:
                logger.warning(
                    "add_user: sid lookup returned None",
                    extra={"username": username},
                )

        password_hash = self._hasher.hash(password)
        totp_secret: str | None = None
        provisioning_uri: str | None = None
        stored_secret: str | None = None
        if is_admin:
            totp_secret = self._totp.generate_secret()
            provisioning_uri = self._totp.provisioning_uri(totp_secret, username)
            # NFR-S-23 / AUD-C-1: 平文 Base32 を直接 DB に格納しない。
            # DPAPI でラップした base64 文字列を保存する。
            stored_secret = self._totp_storage.store(totp_secret)

        user_id = self._admin_gw.insert_user(
            self._engine,
            username=username,
            display_name=display_name,
            sid=resolved_sid,
            password_hash=password_hash,
            totp_secret=stored_secret,
            is_admin=is_admin,
            role=resolved_role.value,
        )
        user = self._users.get_user_by_id(user_id)
        if user is None:
            raise RuntimeError(
                f"add_user: failed to fetch newly inserted user_id={user_id}"
            )
        logger.info(
            "add_user: created",
            extra={
                "user_id": user_id,
                "username": username,
                "is_admin": is_admin,
                "role": resolved_role.value,
                "sid_present": resolved_sid is not None,
            },
        )
        return AddUserResult(
            user_id=user_id,
            user=user,
            totp_provisioning_uri=provisioning_uri,
            totp_secret=totp_secret,
        )

    def list_users(self, *, include_disabled: bool = False) -> list[User]:
        """ユーザ一覧を取得する。"""
        return self._admin_gw.list_users(
            self._engine, include_disabled=include_disabled
        )

    def get_user_by_username(self, username: str) -> User | None:
        """username で User を引く (CLI OBO target 解決用、T24-B)。

        Args:
            username: 検索対象 username。

        Returns:
            User があれば返す。なければ None。disabled も含む生 lookup。
        """
        if not username:
            return None
        return self._users.get_user_by_username(username)

    def find_admin_by_sid(self, sid: str) -> User | None:
        """指定 SID を持つ ``is_admin=True`` の active User を返す (T24-B)。

        OBO (On-Behalf-Of) CLI 経路の admin 認可検証に使う。

        SECURITY:
            本メソッドは「DB 上 admin として登録された SID か」を判定する
            のみで、呼出プロセスが本当にその SID のトークンを保有して
            いるかは検証しない (CLI 信頼境界での自己申告)。本番運用では
            ``OpenProcessToken`` で OS トークンから実 SID を取得し、本値
            と一致するか上位レイヤで検証することを推奨する (FR-18 強化)。

        Args:
            sid: 検索対象 SID。

        Returns:
            該当 admin (active) が居れば ``User``、無ければ ``None``。
        """
        if not sid:
            return None
        # 専用 index 付き lookup は users_repo に未実装のため、active 一覧
        # を線形検索する (admin 件数 << 100 を想定、PoC レベルで十分速い)。
        for user in self._admin_gw.list_users(
            self._engine, include_disabled=False
        ):
            if user.sid == sid and user.is_admin:
                return user
        return None

    def disable_user(self, username: str) -> bool:
        """ユーザを無効化する。

        Args:
            username: 対象ログイン名。

        Returns:
            該当ユーザが存在し disabled に更新できれば ``True``。
        """
        user = self._users.get_user_by_username(username)
        if user is None:
            logger.info("disable_user: not found", extra={"username": username})
            return False
        result = self._admin_gw.disable_user(self._engine, user.user_id)
        if result:
            logger.info(
                "disable_user: ok",
                extra={"username": username, "user_id": user.user_id},
            )
        return result

    def reset_totp(self, username: str) -> ResetTotpResult:
        """対象ユーザの TOTP secret を再生成する (管理者用)。

        Args:
            username: 対象ログイン名。

        Returns:
            ``ResetTotpResult``。

        Raises:
            LookupError: ユーザが存在しない場合。
        """
        user = self._users.get_user_by_username(username)
        if user is None:
            raise LookupError(f"user not found: {username}")
        secret = self._totp.generate_secret()
        uri = self._totp.provisioning_uri(secret, username)
        # NFR-S-23 / AUD-C-1: DPAPI ラップ後の文字列を DB に格納する。
        stored_secret = self._totp_storage.store(secret)
        self._admin_gw.update_totp_secret(self._engine, user.user_id, stored_secret)
        logger.info(
            "reset_totp: rotated", extra={"user_id": user.user_id, "username": username}
        )
        return ResetTotpResult(
            user_id=user.user_id,
            totp_secret=secret,
            provisioning_uri=uri,
        )
