"""変換 Adapter (T08 Phase 2)。

``domain.ports.Converter`` Protocol の具象実装。

- ``TextConverter``: ``.md`` / ``.txt`` / ``.csv`` をエンコーディング検出
  しつつ UTF-8 で出力。
- ``MarkitdownConverter``: ``.xlsx`` / ``.docx`` / ``.pptx`` / ``.pdf`` 等を
  ``markitdown`` ライブラリで Markdown 化。
- ``CompositeConverter``: 拡張子で具象を選択して dispatch。

参照: 02_functional_design.md v0.4 §4.7
"""
