"""ルート conftest プレースホルダ。

プロジェクト全体で共有する fixture は ``tests/conftest.py`` 側に集約する。
このファイルはルートからの pytest 実行時に ``src/`` を `pythonpath` に通すための
土台として置く（実体は ``pytest.ini`` の ``pythonpath = src`` で行う）。
"""

from __future__ import annotations
