"""``TotpSecretStorage`` の既定生成 factory (T24-O P2 #3 DRY 集約)。

集約前は ``application/admin/auth_services.py:_default_totp_secret_storage``
(scope 固定 ``machine``) と ``application/admin/user_admin_service.py:
_default_totp_secret_storage`` (scope 引数あり) が独立に存在し、
typical case として「片側のみ修正される」メンテ漏れリスクがあった。
本モジュールに集約し、両 caller は infrastructure factory を呼ぶよう
書き換える (auth_services / user_admin_service 内の私的関数は後方互換
シムとして残し、内部で本 factory に委譲)。

設計:
    - ``default_totp_secret_storage(scope)`` のみ公開
    - pywin32 利用可能 + DPAPI 構築成功 → ``DpapiCredentialProvider``
    - それ以外 (pywin32 不在 / Linux CI / dev) → ``FakeCredentialProvider``
      with INFO ログ
    - ``FL_ENV=production`` 時の起動拒否は ``api/app.py`` の
      ``_validate_production_dpapi`` が担う (本 factory では強制しない)。
      理由: factory は副作用なしの構築ヘルパに留め、起動時 guard と
      責務分離する (SRP)。

参照:
    - T24-H 監査レポート P2 #3
    - NFR-S-23 (DPAPI スコープ), AUD-C-1 (本番昇格ブロッカー)
"""

from __future__ import annotations

import logging

from feature_locator.auth.totp_secret_storage import TotpSecretStorage
from feature_locator.infrastructure.credential.dpapi_provider import (
    CredentialProvider,
    DpapiCredentialProvider,
    DpapiScope,
    FakeCredentialProvider,
)

logger = logging.getLogger(__name__)


def default_totp_secret_storage(
    *, scope: DpapiScope = "machine"
) -> TotpSecretStorage:
    """環境に応じた既定の ``TotpSecretStorage`` を構築する (NFR-S-23, AUD-C-1)。

    Windows + pywin32 が利用可能なら DPAPI を使い、それ以外
    (Linux CI / Windows でも pywin32 不在の dev) は
    ``FakeCredentialProvider`` を用いる。Fake は本番禁止のため
    ``api/app.py`` の本番ガード (``_validate_production_dpapi``) で
    起動時に拒否する。

    Args:
        scope: DPAPI スコープ (``machine`` / ``user``)。
            ``user_admin_service`` 経路は CLI / 単体運用前提で ``machine``、
            ``auth_services`` 経路もマルチユーザ共有 DB を想定し ``machine``
            を既定とする。テスト / 特殊運用で明示的に ``user`` に切替可。

    Returns:
        Lazily 構築された ``TotpSecretStorage``。

    Notes:
        - 本 factory は副作用なし (環境変数の解釈や exit 1 はしない)。
          本番昇格ブロッカー判定は呼出側 (api/app の startup guard) が担う。
    """
    provider: CredentialProvider
    try:
        provider = DpapiCredentialProvider()
    except RuntimeError:
        # pywin32 不在環境 (Linux CI / dev) は Fake にフォールバック。
        # ログメッセージは呼出元 (auth_services / user_admin_service) を
        # 区別しない汎用 wording に統一 (集約の意図と整合)。
        logger.info(
            "TOTP secret storage: pywin32 unavailable, "
            "using FakeCredentialProvider (scope=%s)",
            scope,
        )
        provider = FakeCredentialProvider()
    return TotpSecretStorage(provider, scope=scope)
