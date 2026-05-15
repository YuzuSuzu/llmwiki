# Feature Locator — Makefile
# Phase 0 scaffold: install / lint / test / lint-imports / fmt の最小ターゲット
# CC-1 (DevOps) 追加: format / type / boundary / check / test-all / db-* エイリアス
# H-1 (T17): Windows cp932 デコード障害根絶のため PYTHONUTF8=1 を global 化。
#            .importlinter / pyproject.toml / 日本語 docstring を含む src の
#            読込で ``UnicodeDecodeError: 'cp932'`` が発生する回帰を抑止する。

export PYTHONUTF8 := 1
export PYTHONIOENCODING := utf-8

PY      ?= python
PIP     ?= $(PY) -m pip
PYTEST  ?= $(PY) -m pytest
RUFF    ?= $(PY) -m ruff
MYPY    ?= $(PY) -m mypy
IMPLINT ?= $(PY) -m importlinter
ALEMBIC ?= $(PY) -m alembic

# spike マーカーを除外するための pytest 式
PYTEST_NOT_SPIKE ?= -m "not spike"

.PHONY: help install install-dev dev-setup lint fmt format lint-imports boundary typecheck type \
        test test-all test-cov check db-upgrade db-current clean \
        npm-install build-css build-assets

help:
	@echo "Available targets:"
	@echo "  install        - 本体依存のみインストール"
	@echo "  install-dev    - 開発依存込みでインストール (editable, pip)"
	@echo "  dev-setup      - dev_setup スクリプト経由でフルセットアップ"
	@echo "  lint           - ruff check"
	@echo "  fmt            - ruff format + ruff check --fix"
	@echo "  format         - ruff format (alias)"
	@echo "  lint-imports   - import-linter (NFR-M-10 境界強制)"
	@echo "  boundary       - import-linter (alias)"
	@echo "  typecheck      - mypy strict"
	@echo "  type           - mypy strict (alias)"
	@echo "  test           - pytest (spike 除外)"
	@echo "  test-all       - pytest 全マーカー"
	@echo "  test-cov       - pytest + coverage"
	@echo "  check          - lint + type + boundary をまとめて実行"
	@echo "  db-upgrade     - alembic upgrade head"
	@echo "  db-current     - alembic current"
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
	$(PYTEST) $(PYTEST_NOT_SPIKE)

test-all:
	$(PYTEST)

test-cov:
	$(PYTEST) --cov=feature_locator --cov-report=term-missing --cov-report=html

# --- CC-1 (DevOps 拡充) で追加したエイリアス / 集約ターゲット ---
# 既存ターゲットを上書きせず、別名 / 拡張のみを提供する。

# OS 別の dev_setup スクリプトを呼び出す。
# Windows (PowerShell が COMSPEC) でも make が GNU Make の場合に動くよう、
# OS を判定して分岐する。
ifeq ($(OS),Windows_NT)
DEV_SETUP_CMD = powershell -NoProfile -ExecutionPolicy Bypass -File scripts/dev_setup.ps1
else
DEV_SETUP_CMD = bash scripts/dev_setup.sh
endif

dev-setup:
	$(DEV_SETUP_CMD)

format:
	$(RUFF) format src tests tools

type: typecheck

boundary: lint-imports

# lint + type + boundary を一括実行。CI と pre-push の双方で再利用する。
check: lint type boundary

# Alembic 操作ラッパ。alembic.ini をリポジトリ直下から自動検出する。
db-upgrade:
	$(ALEMBIC) upgrade head

db-current:
	$(ALEMBIC) current

clean:
	$(PY) -c "import shutil, pathlib; [shutil.rmtree(p, ignore_errors=True) for p in ['.pytest_cache', '.mypy_cache', '.ruff_cache', 'htmlcov', 'build', 'dist']]"

# H-7 (T17): Tailwind PostCSS / HTMX 配布物 build。CDN 依存ゼロ運用のため
# node が利用可能な環境ではコミット成果物との一致を `npm run build` で
# 検証できる。CI ``tailwind-build`` job が同等の検証を行う。
npm-install:
	npm install --no-fund --no-audit

build-css:
	npm run build:css

build-assets:
	npm run build
