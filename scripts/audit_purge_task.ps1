# AUD-C-3 (AC-30 / NFR-S-13) audit_log 90 日保持パージの日次ジョブ。
#
# Windows Task Scheduler 登録例 (管理者 PowerShell で 1 回実行):
#   $action = New-ScheduledTaskAction `
#       -Execute "pwsh.exe" `
#       -Argument "-File C:\path\to\scripts\audit_purge_task.ps1"
#   $trigger = New-ScheduledTaskTrigger -Daily -At 02:00
#   Register-ScheduledTask `
#       -TaskName "FeatureLocator-AuditPurge" `
#       -Action $action `
#       -Trigger $trigger `
#       -User "NT SERVICE\FeatureLocatorSvc" `
#       -RunLevel Highest
#
# 本スクリプトは以下を実行:
#   1. anchor 同期を最新化 (パージ前に最終 row_hash を anchor に固定)
#   2. dry-run でパージ対象件数をログ出力
#   3. --apply で実パージ実行 (アーカイブ + 削除 + split anchor)
#   4. exit code が非 0 なら Windows Event Log にエラー記録
#
# 推奨運用: gMSA 起動アカウント、ログは logs/audit_purge_YYYYMMDD.log。

param(
    [int]$Days = 90,
    [string]$DbPath,
    [string]$ArchiveDir = "state/audit/archive"
)

$ErrorActionPreference = "Stop"
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logDir = "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir | Out-Null
}
$logFile = Join-Path $logDir "audit_purge_${timestamp}.log"

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $line = "[$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ss')] [$Level] $Message"
    Add-Content -Path $logFile -Value $line -Encoding UTF8
    Write-Host $line
}

try {
    Write-Log "audit-purge job start (days=$Days)"

    # 1. anchor sync 最新化
    $syncArgs = @("-m", "feature_locator.cli", "audit-sync-anchor")
    if ($DbPath) { $syncArgs += @("--db", $DbPath) }
    $sync = & python @syncArgs
    Write-Log "anchor sync output: $sync"

    # 2. dry-run で対象件数報告
    $dryArgs = @("-m", "feature_locator.cli", "audit-purge", "--days", $Days,
        "--dry-run", "--archive-dir", $ArchiveDir)
    if ($DbPath) { $dryArgs += @("--db", $DbPath) }
    $dry = & python @dryArgs
    Write-Log "dry-run output: $dry"

    # 3. 実パージ
    $applyArgs = @("-m", "feature_locator.cli", "audit-purge", "--days", $Days,
        "--apply", "--archive-dir", $ArchiveDir)
    if ($DbPath) { $applyArgs += @("--db", $DbPath) }
    $apply = & python @applyArgs
    if ($LASTEXITCODE -ne 0) {
        throw "audit-purge --apply failed with exit code $LASTEXITCODE"
    }
    Write-Log "apply output: $apply"

    # 4. 完了
    Write-Log "audit-purge job complete"
    exit 0
}
catch {
    Write-Log "audit-purge job failed: $($_.Exception.Message)" "ERROR"
    Write-EventLog -LogName Application -Source "FeatureLocator" `
        -EventId 9001 -EntryType Error `
        -Message "audit-purge failed: $($_.Exception.Message)" `
        -ErrorAction SilentlyContinue
    exit 2
}
