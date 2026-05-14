# Feature Locator — Makefile
# Phase 0 scaffold: install / lint / test / lint-imports / fmt の最小ターゲット

PY      ?= python
PIP     ?= $(PY) -m pip
PYTEST  ?= $(PY) -m pytest
RUFF    ?= $(PY) -m ruff
MYPY    ?= $(PY) -m mypy
IMPLINT ?= $(PY) -m importlinter

.PHONY: help install install-dev lint fmt lint-imports typecheck test test-cov clean

help:
	@echo "Available targets:"
	@echo "  install        - 本体依存のみインストール"
	@echo "  install-dev    - 開発依存込みでインストール (editable)"
	@echo "  lint           - ruff によるチェック"
	@echo "  fmt            - ruff format による自動整形"
	@echo "  lint-imports   - import-linter (NFR-M-10 境界強制)"
	@echo "  typecheck      - mypy strict"
	@echo "  test           - pytest 実行"
	@echo "  test-cov       - pytest + coverage"
	@echo "  clean          - cache を削除"

install:
	$(PIP) install -e .

install-dev:
	$(PIP) install -e ".[dev,windows]"

lint:
	$(RUFF) check src tests tools

fmt:
	$(RUFF) format src tests tools
	$(RUFF) check --fix src tests tools

lint-imports:
	$(IMPLINT) lint

typecheck:
	$(MYPY)

test:
	$(PYTEST)

test-cov:
	$(PYTEST) --cov=feature_locator --cov-report=term-missing --cov-report=html

clean:
	$(PY) -c "import shutil, pathlib; [shutil.rmtree(p, ignore_errors=True) for p in ['.pytest_cache', '.mypy_cache', '.ruff_cache', 'htmlcov', 'build', 'dist']]"
