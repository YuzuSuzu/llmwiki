<#
.SYNOPSIS
    incident_rotate.py を Windows タスクスケジューラに登録する (T24-BF / TR-INC-9)。

.DESCRIPTION
    daily 指定時刻に scripts/incident_rotate.py --archive を実行するタスクを
    Register-ScheduledTask で登録する。SYSTEM 権限で動作 (log/alert/ への書込権限のため)。

    Runbook: doc/runbooks/incident_logging.md §2.1 / §9.2 TR-INC-9

.PARAMETER Time
    daily 実行時刻 (HH:mm 形式)。既定 "00:05"。

.PARAMETER TaskName
    タスク名。既定 "FeatureLocator-IncidentRotate"。

.PARAMETER RepoRoot
    リポジトリルートの絶対パス。既定はスクリプト所在から推定 (..)。

.PARAMETER Unregister
    登録解除する場合に指定。

.PARAMETER WhatIf
    実際には登録せず、登録される内容のみ表示。

.EXAMPLE
    # 既定 (毎日 00:05 実行) で登録
    .\scripts\register_rotate_task.ps1

.EXAMPLE
    # 03:30 実行で登録
    .\scripts\register_rotate_task.ps1 -Time "03:30"

.EXAMPLE
    # 登録解除
    .\scripts\register_rotate_task.ps1 -Unregister

.NOTES
    - 本スクリプトは管理者権限の PowerShell から実行すること
    - SYSTEM アカウント (LogonType=ServiceAccount) で登録するため、ユーザログオフ後も動作する
    - 既存同名タスクは自動削除されてから再登録される (冪等)
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Time = "00:05",
    [string]$TaskName = "FeatureLocator-IncidentRotate",
    [string]$RepoRoot,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

# --- リポジトリルート解決 ----------------------------------------------------
if (-not $RepoRoot) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
    $RepoRoot = (Resolve-Path (Join-Path $scriptDir "..")).Path
}
if (-not (Test-Path (Join-Path $RepoRoot "scripts/incident_rotate.py"))) {
    throw "incident_rotate.py が見つかりません: $RepoRoot/scripts/incident_rotate.py"
}

# --- 既存タスク削除 (冪等性) -------------------------------------------------
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "既存タスク '$TaskName' を削除します..."
    if ($PSCmdlet.ShouldProcess($TaskName, "Unregister-ScheduledTask")) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
}

if ($Unregister) {
    Write-Host "登録解除完了: $TaskName"
    exit 0
}

# --- 登録パラメータ準備 ------------------------------------------------------
$pythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    throw "venv の python.exe が見つかりません: $pythonExe`n先に .venv をセットアップしてください (docs/admin/01_setup.md Step 3)。"
}

$scriptPath = Join-Path $RepoRoot "scripts\incident_rotate.py"
$argument = "$scriptPath --archive"

Write-Host "===== 登録内容 ====="
Write-Host "TaskName     : $TaskName"
Write-Host "Time         : $Time (daily)"
Write-Host "WorkingDir   : $RepoRoot"
Write-Host "Python       : $pythonExe"
Write-Host "Argument     : $argument"
Write-Host "Principal    : SYSTEM (ServiceAccount, RunLevel=Highest)"
Write-Host "===================="

# --- 登録 --------------------------------------------------------------------
$action = New-ScheduledTaskAction `
    -Execute $pythonExe `
    -Argument $argument `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -Daily -At $Time

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopOnIdleEnd `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal `
    -UserId "SYSTEM" `
    -LogonType ServiceAccount `
    -RunLevel Highest

if ($PSCmdlet.ShouldProcess($TaskName, "Register-ScheduledTask")) {
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description "Feature Locator incident_rotate.py daily archive + resolved purge (T24-BF / TR-INC-9)" `
        | Out-Null

    Write-Host ""
    Write-Host "登録完了: $TaskName"
    Write-Host "次回実行は明日 $Time (タスクスケジューラ UI で確認可)"
    Write-Host ""
    Write-Host "確認コマンド:"
    Write-Host "  Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName, State, LastRunTime, NextRunTime"
}
