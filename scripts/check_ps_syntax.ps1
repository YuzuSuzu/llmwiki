<#
.SYNOPSIS
    PowerShell スクリプト群の構文チェック (CI 用補助) (T24-BP-b)。

.DESCRIPTION
    scripts/ 配下の全 .ps1 を AST parse して構文エラーを検出する。
    Pester が無い CI 環境でも実行可能 (PowerShell 標準のみ使用)。

    検査対象:
      scripts/*.ps1
      tests/scripts/*.ps1 (Pester テスト本体は除外)

    実行:
        pwsh -File scripts/check_ps_syntax.ps1
        または
        powershell -File scripts/check_ps_syntax.ps1

.PARAMETER Path
    検査対象パス (既定: scripts/)

.PARAMETER Recurse
    サブディレクトリも対象にする

.EXAMPLE
    .\scripts\check_ps_syntax.ps1
    .\scripts\check_ps_syntax.ps1 -Path tests/scripts -Recurse
#>
[CmdletBinding()]
param(
    [string[]]$Path = @("scripts"),
    [switch]$Recurse
)

$ErrorActionPreference = "Stop"

$total = 0
$failed = @()

foreach ($p in $Path) {
    if (-not (Test-Path $p)) {
        Write-Warning "Path not found: $p"
        continue
    }
    $params = @{ Path = $p; Filter = "*.ps1" }
    if ($Recurse) { $params.Recurse = $true }
    $files = Get-ChildItem @params -ErrorAction SilentlyContinue
    foreach ($f in $files) {
        # 自身は除外
        if ($f.FullName -eq $PSCommandPath) { continue }
        $total++
        $errors = $null
        $tokens = $null
        try {
            # UTF-8 明示読み込み (Windows PowerShell 5.1 既定 cp932 を回避)
            $utf8 = [System.Text.UTF8Encoding]::new($false)
            $content = [System.IO.File]::ReadAllText($f.FullName, $utf8)
            $null = [System.Management.Automation.Language.Parser]::ParseInput(
                $content, [ref]$tokens, [ref]$errors
            )
            if ($errors.Count -gt 0) {
                $failed += [PSCustomObject]@{
                    File   = $f.FullName
                    Errors = $errors | ForEach-Object { "L$($_.Extent.StartLineNumber): $($_.Message)" }
                }
                Write-Host "FAIL: $($f.Name) ($($errors.Count) errors)" -ForegroundColor Red
            } else {
                Write-Host "PASS: $($f.Name)" -ForegroundColor Green
            }
        } catch {
            $failed += [PSCustomObject]@{
                File   = $f.FullName
                Errors = @("Exception: $($_.Exception.Message)")
            }
            Write-Host "FAIL: $($f.Name) (exception)" -ForegroundColor Red
        }
    }
}

Write-Host ""
Write-Host "===== Summary ====="
Write-Host "Checked: $total"
Write-Host "Failed:  $($failed.Count)"

if ($failed.Count -gt 0) {
    Write-Host ""
    Write-Host "Failures:" -ForegroundColor Red
    foreach ($f in $failed) {
        Write-Host "  $($f.File):"
        foreach ($err in $f.Errors) {
            Write-Host "    - $err" -ForegroundColor Yellow
        }
    }
    exit 1
}

exit 0
