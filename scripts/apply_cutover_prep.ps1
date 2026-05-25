<#
.SYNOPSIS
    本番投入直前の GO 条件 3 つを自動適用する (T24-BO-b)。

.DESCRIPTION
    doc/runbooks/go_decision_2026_05.md §2 に記載された 3 つの GO 前条件を
    本スクリプトで自動適用 + 適用ログを残す。

    GO 条件:
      1. firewall   — /metrics 用 Windows Defender Firewall ルール追加
      2. acl        — log/alert/ への NTFS ACL 厳格化
      3. workers    — uvicorn --workers 1 起動定義の確認 (手動修正前提)

    全 GO 条件を一括適用するには -Action all を指定する。
    本スクリプトは管理者権限の PowerShell から実行すること。

.PARAMETER Action
    実行アクション: firewall / acl / workers / all

.PARAMETER PrometheusServerIP
    Prometheus サーバの IP アドレス (firewall アクションで必須)

.PARAMETER OperationsGroup
    NTFS ACL を付与する operations グループ名 (既定: 環境依存、要指定)
    例: "DOMAIN\OperationsGroup" or "BUILTIN\Administrators"

.PARAMETER RepoRoot
    リポジトリルート (既定はスクリプト所在から推定)

.PARAMETER DryRun
    実際には適用せず、適用予定の内容のみ表示

.EXAMPLE
    # 全 GO 条件適用 (dry-run で確認)
    .\scripts\apply_cutover_prep.ps1 -Action all `
        -PrometheusServerIP "192.168.1.50" `
        -OperationsGroup "BUILTIN\Administrators" -DryRun

.EXAMPLE
    # WDF ルールのみ本番適用
    .\scripts\apply_cutover_prep.ps1 -Action firewall `
        -PrometheusServerIP "192.168.1.50"

.EXAMPLE
    # NTFS ACL のみ
    .\scripts\apply_cutover_prep.ps1 -Action acl `
        -OperationsGroup "DOMAIN\FeatureLocatorOps"

.NOTES
    - 管理者権限の PowerShell が必須
    - 適用ログは state/cutover_logs/<timestamp>/ に保存される
    - workers アクションは検査のみ (手動で起動定義を編集する必要あり)
    - 関連: doc/runbooks/go_decision_2026_05.md
#>
[CmdletBinding()]
param(
    [ValidateSet("firewall", "acl", "workers", "all")]
    [Parameter(Mandatory = $true)]
    [string]$Action,

    [string]$PrometheusServerIP,
    [string]$OperationsGroup,
    [string]$RepoRoot,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

# --- リポジトリルート解決 ----------------------------------------------------
if (-not $RepoRoot) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
    $RepoRoot = (Resolve-Path (Join-Path $scriptDir "..")).Path
}

# --- ログディレクトリ準備 ----------------------------------------------------
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
$logDir = Join-Path $RepoRoot "state\cutover_logs\$ts"
if (-not $DryRun) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}
$logFile = Join-Path $logDir "cutover.log"

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $line = "$(Get-Date -Format 'o') [$Level] $Message"
    Write-Host $line
    if (-not $DryRun) {
        Add-Content -Path $logFile -Value $line -Encoding utf8
    }
}

function Test-Admin {
    $currentUser = [Security.Principal.WindowsPrincipal]::new(
        [Security.Principal.WindowsIdentity]::GetCurrent()
    )
    return $currentUser.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# --- 管理者権限チェック ------------------------------------------------------
if (-not (Test-Admin)) {
    Write-Log "管理者権限が必要です。PowerShell を管理者として実行してください" -Level "ERROR"
    exit 2
}

Write-Log "===== Feature Locator Cutover Prep 開始 ====="
Write-Log "Action: $Action / DryRun: $DryRun / RepoRoot: $RepoRoot"

# ============================================================
# Action 1: Firewall (WDF rule)
# ============================================================
function Invoke-FirewallAction {
    if (-not $PrometheusServerIP) {
        Write-Log "PrometheusServerIP が未指定です (firewall アクションに必須)" -Level "ERROR"
        return 1
    }
    $ruleName = "Feature Locator Metrics ($PrometheusServerIP)"
    Write-Log "Firewall ルール作成: $ruleName"
    Write-Log "  - LocalPort=8000 Inbound TCP"
    Write-Log "  - RemoteAddress=$PrometheusServerIP"

    if ($DryRun) {
        Write-Log "[DryRun] New-NetFirewallRule をスキップ" -Level "WARN"
        return 0
    }

    # 既存ルールがあれば削除して再作成 (冪等)
    $existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Log "既存ルール $ruleName を削除"
        Remove-NetFirewallRule -DisplayName $ruleName
    }

    New-NetFirewallRule `
        -DisplayName $ruleName `
        -Direction Inbound `
        -LocalPort 8000 `
        -Protocol TCP `
        -Action Allow `
        -RemoteAddress $PrometheusServerIP `
        | Out-Null
    Write-Log "Firewall ルール適用完了"

    # 適用結果を証跡として保存
    Get-NetFirewallRule -DisplayName $ruleName |
        Format-List | Out-File (Join-Path $logDir "firewall_rule.txt") -Encoding utf8
    return 0
}

# ============================================================
# Action 2: NTFS ACL (log/alert/)
# ============================================================
function Invoke-AclAction {
    if (-not $OperationsGroup) {
        Write-Log "OperationsGroup が未指定です (acl アクションに必須)" -Level "ERROR"
        return 1
    }
    $target = Join-Path $RepoRoot "log\alert"
    if (-not (Test-Path $target)) {
        Write-Log "log\alert/ ディレクトリを作成"
        if (-not $DryRun) {
            New-Item -ItemType Directory -Path $target -Force | Out-Null
        }
    }

    Write-Log "NTFS ACL 適用: $target"
    Write-Log "  - Grant: $OperationsGroup (Modify)"
    Write-Log "  - Grant: SYSTEM (FullControl)"
    Write-Log "  - Deny:  Authenticated Users (Read)"

    if ($DryRun) {
        Write-Log "[DryRun] icacls をスキップ" -Level "WARN"
        return 0
    }

    & icacls $target /grant:r "${OperationsGroup}:(OI)(CI)M" /T
    & icacls $target /grant:r "SYSTEM:(OI)(CI)F" /T
    & icacls $target /deny "Authenticated Users:(OI)(CI)R" /T

    # 適用結果を証跡として保存
    & icacls $target | Out-File (Join-Path $logDir "acl_result.txt") -Encoding utf8
    Write-Log "NTFS ACL 適用完了"
    return 0
}

# ============================================================
# Action 3: Workers (--workers 1 確認、手動修正前提)
# ============================================================
function Invoke-WorkersAction {
    Write-Log "起動定義 (--workers) を確認します (検査のみ、自動修正なし)"
    $checked = @()

    # Makefile 確認
    $makefile = Join-Path $RepoRoot "Makefile"
    if (Test-Path $makefile) {
        $content = Get-Content $makefile -Raw
        if ($content -match "uvicorn") {
            $checked += $makefile
            if ($content -match "--workers\s+[2-9]") {
                Write-Log "  WARNING: Makefile に --workers が 2 以上で指定されている可能性" -Level "WARN"
            } elseif ($content -match "--workers\s+1") {
                Write-Log "  OK: Makefile に --workers 1 が明示されている"
            } else {
                Write-Log "  NOTE: Makefile に --workers 指定なし (uvicorn 既定 = 1)" -Level "WARN"
            }
        }
    }

    # サービス定義候補をスキャン
    $serviceFiles = @(
        "scripts\register_*.ps1",
        "scripts\*service*.ps1",
        "deploy\*.service",
        ".env*"
    )
    foreach ($pattern in $serviceFiles) {
        $files = Get-ChildItem (Join-Path $RepoRoot $pattern) -ErrorAction SilentlyContinue
        foreach ($f in $files) {
            $content = Get-Content $f.FullName -Raw -ErrorAction SilentlyContinue
            if ($content -match "uvicorn|workers") {
                $checked += $f.FullName
                Write-Log "  発見: $($f.FullName) (uvicorn / workers キーワード)"
            }
        }
    }

    if ($checked.Count -eq 0) {
        Write-Log "  起動定義ファイルが見つかりません (.service / register_*.ps1 / Makefile 等)" -Level "WARN"
        Write-Log "  本番環境の起動方法を変更管理ログに明記してください"
    }

    if (-not $DryRun) {
        $checked | Out-File (Join-Path $logDir "workers_check.txt") -Encoding utf8
    }
    Write-Log "起動定義確認完了 ($($checked.Count) 件のファイルを発見)"
    Write-Log "  手動確認項目: 本番起動コマンドに ' --workers 1' が含まれているか" -Level "WARN"
    return 0
}

# ============================================================
# Main dispatch
# ============================================================
$exitCode = 0
switch ($Action) {
    "firewall" { $exitCode = Invoke-FirewallAction }
    "acl"      { $exitCode = Invoke-AclAction }
    "workers"  { $exitCode = Invoke-WorkersAction }
    "all" {
        $r1 = Invoke-FirewallAction
        $r2 = Invoke-AclAction
        $r3 = Invoke-WorkersAction
        $exitCode = if ($r1 -eq 0 -and $r2 -eq 0 -and $r3 -eq 0) { 0 } else { 1 }
    }
}

Write-Log "===== Cutover Prep 完了 (exit=$exitCode) ====="
if (-not $DryRun) {
    Write-Log "適用ログ: $logFile"
    Write-Log "go_decision_2026_05.md §2 の各 GO 条件を変更管理ログに転記してください"
}
exit $exitCode
