"""API 層: FastAPI ハンドラ・ミドルウェア・Pydantic スキーマ。

呼出 OK: application 層
呼出 NG: db.raw / sqlite3 直接呼出 (import-linter で禁止)
"""
