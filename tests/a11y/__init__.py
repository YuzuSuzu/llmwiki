"""T19 Phase 9 a11y axe-core テストパッケージ。

責務:
    - WCAG 2.1 AA 自動検査 (axe-core) を Playwright + ローカル Uvicorn 経由で
      実行する。E2E と異なり実 DOM を要求するため別ディレクトリに分離した。
    - Playwright が未インストールの環境 (Windows ローカル一部) では
      ``conftest.py`` がモジュールごと skip する。

CI 統合:
    - ``.github/workflows/ci.yml`` の ``a11y-axe`` job (ubuntu-latest) が
      ``pytest tests/a11y -v`` を実行する。
    - axe-core JS は ``node_modules/axe-core/axe.min.js`` から読み出し、
      ``page.add_script_tag(content=...)`` で各ページに注入する (CDN 不可)。

出典:
    - doc/output/01_requirements.md v1.0 NFR-Q-03 / AC-31〜AC-34
    - doc/output/28_a11y_compliance_report.md (本タスクで新規)
"""
