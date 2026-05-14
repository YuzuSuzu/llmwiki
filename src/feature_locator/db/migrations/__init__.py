"""Alembic マイグレーション置き場。

機能設計書 02_functional_design.md v0.3 §3 の DDL を、依存逆順
(folders → files → features → feature_aliases → ACL → FTS → 集計 → 認証 → 監査)
で順次適用する (FD-C1 修正済)。
"""
