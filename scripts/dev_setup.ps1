#Requires -Version 5.1
<#
.SYNOPSIS
    Feature Locator 開発環境セットアップ (Windows)

.DESCRIPTION
    管理者権限不要。以下を実行する:
      1. Python 3.11 系の存在確認
      2. .venv 作成 (存在しなければ)
      3. pip / wheel アップグレード
      4. pip install -e .[dev,windows]
      5. pre-commit hook インストール (pre-commit が PATH にある場合のみ)

.NOTES
    pre-commit ツール本体は pyproject の依存に含まれていないため、
    必要な開発者は別途 `python -m pip install pre-commit` を行うこと。
    本スクリプトでは強制インストールしない (新規依存追加禁止ルール準拠)。

.EXAMPLE
    PS> .\scripts\dev_setup.ps1
#>

[CmdletBinding()]
param(
    [string]$VenvDir = ".venv",
    [switch]$SkipPreCommit
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "  OK $Message" -ForegroundColor Green
}

function Write-WarnMsg {
    param([string]$Message)
    Write-Host "  ! $Message" -ForegroundColor Yellow
}

function Resolve-Python311 {
    # 優先: py launcher -> python -> python3
    $candidates = @(
        @{ Cmd = "py"; PreArgs = @("-3.11") },
        @{ Cmd = "python"; PreArgs = @() },
        @{ Cmd = "python3"; PreArgs = @() }
    )
    foreach ($cand in $candidates) {
        $cmdPath = Get-Command $cand.Cmd -ErrorAction SilentlyContinue
        if ($null -eq $cmdPath) { continue }
        try {
            $verArgs = @() + $cand.PreArgs + @("-c", "import sys;print('%d.%d'%sys.version_info[:2])")
            $out = & $cand.Cmd @verArgs 2>$null
            if ($LASTEXITCODE -ne 0) { continue }
            $ver = ($out | Select-Object -First 1).Trim()
            if ($ver -eq "3.11") {
                return @{ Exe = $cand.Cmd; PreArgs = $cand.PreArgs; Version = $ver }
            }
        }
        catch {
            continue
        }
    }
    return $null
}

# --- 1. Python 3.11 確認 ---
Write-Step "Python 3.11 を検出中"
$python = Resolve-Python311
if ($null -eq $python) {
    Write-Error "Python 3.11 が見つかりません。https://www.python.org/downloads/ から 3.11 系を導入してください。"
    exit 1
}
Write-Ok ("Python {0} ({1} {2})" -f $python.Version, $python.Exe, ($python.PreArgs -join " "))

# --- 2. venv 作成 ---
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPath = Join-Path $repoRoot $VenvDir
Write-Step "venv をセットアップ: $venvPath"

if (-not (Test-Path $venvPath)) {
    $venvArgs = @() + $python.PreArgs + @("-m", "venv", $venvPath)
    & $python.Exe @venvArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Error "venv 作成に失敗しました。"
        exit 1
    }
    Write-Ok "venv 作成完了"
}
else {
    Write-Ok "venv は既に存在 (再利用)"
}

$venvPy = Join-Path $venvPath "Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Error "venv 内に python.exe が見つかりません: $venvPy"
    exit 1
}

# --- 3. pip / wheel アップグレード ---
Write-Step "pip / wheel をアップグレード"
& $venvPy -m pip install --upgrade pip wheel
if ($LASTEXITCODE -ne 0) {
    Write-Error "pip / wheel アップグレードに失敗しました。"
    exit 1
}
Write-Ok "pip / wheel 更新完了"

# --- 4. 依存インストール (editable) ---
Write-Step "依存をインストール: pip install -e .[dev,windows]"
Push-Location $repoRoot
try {
    & $venvPy -m pip install -e ".[dev,windows]"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "依存インストールに失敗しました。"
        exit 1
    }
}
finally {
    Pop-Location
}
Write-Ok "依存インストール完了"

# --- 5. pre-commit hook (任意) ---
if ($SkipPreCommit) {
    Write-WarnMsg "pre-commit セットアップをスキップ (-SkipPreCommit 指定)"
}
else {
    Write-Step "pre-commit hook を設定 (pre-commit が利用可能な場合のみ)"
    & $venvPy -m pre_commit --version 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & $venvPy -m pre_commit install
        if ($LASTEXITCODE -eq 0) {
            Write-Ok "pre-commit hook インストール完了"
        }
        else {
            Write-WarnMsg "pre-commit install が失敗しました。手動で 'python -m pre_commit install' を実行してください。"
        }
    }
    else {
        Write-WarnMsg "pre-commit が未導入です。利用したい場合は以下を実行してください:"
        Write-Host "    $venvPy -m pip install pre-commit" -ForegroundColor DarkGray
        Write-Host "    $venvPy -m pre_commit install" -ForegroundColor DarkGray
    }
}

# --- 完了 ---
Write-Host ""
Write-Host "セットアップ完了。" -ForegroundColor Green
Write-Host "次のコマンドで venv を有効化してください:" -ForegroundColor Green
Write-Host "    .\$VenvDir\Scripts\Activate.ps1" -ForegroundColor White
Write-Host "動作確認:" -ForegroundColor Green
Write-Host "    make check    # lint + type + boundary" -ForegroundColor White
Write-Host "    make test     # pytest (spike 除外)" -ForegroundColor White
