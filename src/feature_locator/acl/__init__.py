"""ACL glue 層 (T15 Phase 9b)。

``application`` 層が ``db.raw`` を直接 import しないための薄い中継。
``auth`` パッケージと同じ設計 (非レイヤパッケージ + db_gateways)。
"""
