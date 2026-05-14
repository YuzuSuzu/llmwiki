"""Auth glue 層 (T07 Phase 9a)。

レイヤ契約 (api → application → domain → infrastructure → db) 外の
中間層として、``application`` から ``db.raw`` への橋渡しを担当する。
``scanner`` パッケージと同じ役割 (scanner.db_writer 参照)。
"""
