#!/usr/bin/env bash
# Feature Locator 開発環境セットアップ (Linux / macOS / WSL)
#
# 機能:
#   1. Python 3.11 系の存在確認
#   2. .venv 作成 (存在しなければ)
#   3. pip / wheel アップグレード
#   4. pip install -e .[dev]   # pywin32 を含む 'windows' extras はスキップ
#   5. pre-commit hook インストール (pre-commit が利用可能な場合のみ)
#
# 注意:
#   - pre-commit ツール本体は pyproject の依存に含まれていない。
#     必要な開発者は別途 `python -m pip install pre-commit` を行うこと。
#     本スクリプトでは強制インストールしない (新規依存追加禁止ルール準拠)。
#
# 使い方:
#   $ ./scripts/dev_setup.sh
#   $ ./scripts/dev_setup.sh --venv .venv --skip-pre-commit

set -euo pipefail

VENV_DIR=".venv"
SKIP_PRE_COMMIT=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --venv)
            VENV_DIR="${2:?--venv requires a path}"
            shift 2
            ;;
        --skip-pre-commit)
            SKIP_PRE_COMMIT=1
            shift
            ;;
        -h|--help)
            sed -n '1,30p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

# --- 出力ヘルパ ---
c_cyan="$(printf '\033[36m')"
c_green="$(printf '\033[32m')"
c_yellow="$(printf '\033[33m')"
c_red="$(printf '\033[31m')"
c_reset="$(printf '\033[0m')"

step()   { printf '\n%s==> %s%s\n' "$c_cyan"  "$*" "$c_reset"; }
ok()     { printf '%s  OK %s%s\n'  "$c_green" "$*" "$c_reset"; }
warn()   { printf '%s  ! %s%s\n'   "$c_yellow" "$*" "$c_reset"; }
die()    { printf '%s[ERROR] %s%s\n' "$c_red" "$*" "$c_reset" >&2; exit 1; }

# --- 1. Python 3.11 検出 ---
step "Python 3.11 を検出中"

find_python() {
    local candidates=(python3.11 python3 python)
    for c in "${candidates[@]}"; do
        if command -v "$c" >/dev/null 2>&1; then
            local ver
            ver="$("$c" -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null || true)"
            if [[ "$ver" == "3.11" ]]; then
                printf '%s' "$c"
                return 0
            fi
        fi
    done
    return 1
}

if ! PY=$(find_python); then
    die "Python 3.11 が見つかりません。pyenv / asdf / システムパッケージで導入してください。"
fi
ok "Python 3.11 検出: $(command -v "$PY")"

# --- 2. venv 作成 ---
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PATH="$REPO_ROOT/$VENV_DIR"

step "venv をセットアップ: $VENV_PATH"
if [[ ! -d "$VENV_PATH" ]]; then
    "$PY" -m venv "$VENV_PATH" || die "venv 作成に失敗しました。"
    ok "venv 作成完了"
else
    ok "venv は既に存在 (再利用)"
fi

VENV_PY="$VENV_PATH/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
    die "venv 内に python が見つかりません: $VENV_PY"
fi

# --- 3. pip / wheel アップグレード ---
step "pip / wheel をアップグレード"
"$VENV_PY" -m pip install --upgrade pip wheel || die "pip / wheel アップグレードに失敗しました。"
ok "pip / wheel 更新完了"

# --- 4. 依存インストール (editable, dev only; windows extras はスキップ) ---
step "依存をインストール: pip install -e .[dev]"
(
    cd "$REPO_ROOT"
    "$VENV_PY" -m pip install -e ".[dev]"
) || die "依存インストールに失敗しました。"
ok "依存インストール完了 (pywin32 はプラットフォーム条件で自動スキップ)"

# --- 5. pre-commit hook (任意) ---
if [[ "$SKIP_PRE_COMMIT" -eq 1 ]]; then
    warn "pre-commit セットアップをスキップ (--skip-pre-commit 指定)"
else
    step "pre-commit hook を設定 (pre-commit が利用可能な場合のみ)"
    if "$VENV_PY" -m pre_commit --version >/dev/null 2>&1; then
        if "$VENV_PY" -m pre_commit install; then
            ok "pre-commit hook インストール完了"
        else
            warn "pre-commit install が失敗しました。手動で '$VENV_PY -m pre_commit install' を実行してください。"
        fi
    else
        warn "pre-commit が未導入です。利用したい場合は以下を実行してください:"
        printf '    %s -m pip install pre-commit\n' "$VENV_PY"
        printf '    %s -m pre_commit install\n'    "$VENV_PY"
    fi
fi

# --- 完了 ---
printf '\n%sセットアップ完了。%s\n' "$c_green" "$c_reset"
printf '%s次のコマンドで venv を有効化してください:%s\n' "$c_green" "$c_reset"
printf '    source %s/bin/activate\n' "$VENV_DIR"
printf '%s動作確認:%s\n' "$c_green" "$c_reset"
printf '    make check    # lint + type + boundary\n'
printf '    make test     # pytest (spike 除外)\n'
