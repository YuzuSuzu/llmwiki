"""CLI コマンド群のサブパッケージ (T24-BM-c)。

``cli.py`` (2,500+ 行) を機能別に分割するための準備。
各モジュールは ``register_*(app: typer.Typer)`` 関数を提供し、
``cli.py`` 側がそれを呼び出してコマンド登録する。

現在の構成:
    acl_cmds.py     — ``acl-sync`` / ``acl-verify`` / ``acl-drift`` (T24-BM-c で抽出)

将来の分割予定 (T24-BN 以降):
    scan_cmds.py    — ``scan`` / ``convert`` / ``index`` / ``extract`` / ``similarity`` / ``update-wiki``
    daily_cmds.py   — ``daily`` (post-hook 含む)
    admin_cmds.py   — ``user-add`` / ``user-disable`` / ``migrate-totp`` / ``user-totp-reset``
    audit_cmds.py   — ``audit-verify`` / ``audit-purge`` / ``audit-sync-anchor``
    hardening_cmds.py — ``hardening-drift`` / ``hardening-sid-check`` / ``hardening-wfp-check``
    search_cmds.py  — ``search-feature`` / ``similar-features`` / ``impact-analysis`` /
                      ``feature-projects`` / ``ask``
    serve_cmds.py   — ``serve``
    db_cmds.py      — ``db-upgrade`` / ``db-downgrade`` / ``db-current``

設計判断:
    ``cli/`` ディレクトリ化 (Python パッケージ化) すると ``cli.py`` との衝突
    があるため、別名 ``cli_commands/`` で進める。pyproject.toml の entry point
    (``feature-locator = "feature_locator.cli:app"``) は不変。
"""

from __future__ import annotations

__all__: list[str] = []
