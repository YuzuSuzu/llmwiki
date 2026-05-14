<#
.SYNOPSIS
    Feature Locator PoC 環境構築オーケストレータ。

.DESCRIPTION
    Windows Server 2022 / AD 環境上に Feature Locator の PoC 実行環境を構築する。
    - 前提チェック (OS バージョン / ドメイン参加 / Python 3.11+)
    - ディレクトリ階層作成 (C:\ProgramData\FeatureLocator 配下)
    - NTFS ACL 設定 (configure_ntfs_acl.ps1 委譲)
    - WFP ルール配備 (configure_wfp.ps1 委譲)
    - gMSA 確認 (configure_gmsa.ps1 委譲、AD 権限不足時は手動手順を案内)
    - 完了レポート出力 (state/run_logs/setup_*.jsonl)

    参照:
    - doc/output/01_requirements.md v0.9 (NFR-S-02 WFP, NFR-S-08 NTFS ACL)
    - doc/output/04_architecture.md v0.3 (§13 プロセスモデル, §14 ファイルシステム)
    - doc/output/12_poc_env_setup_guide.md (実施手順書)

.PARAMETER Phase
    実行フェーズ。Directories / NtfsAcl / Wfp / Gmsa / All のいずれか。
    既定値は All (全フェーズ順次実行)。

.PARAMETER AppRoot
    Feature Locator アプリルート。既定値は C:\ProgramData\FeatureLocator。

.PARAMETER ServiceAccount
    サービスアカウント (gMSA) のサMアカウント名。既定値は feature-locator-svc$。

.PARAMETER LogPath
    セットアップログ出力先。既定値は <AppRoot>\state\run_logs\setup_<timestamp>.jsonl。

.EXAMPLE
    PS C:\> .\setup_poc_env.ps1 -Phase Directories -WhatIf

    ディレクトリ作成のみをドライランで確認。

.EXAMPLE
    PS C:\> .\setup_poc_env.ps1 -Phase All

    全フェーズを実行 (gMSA はチェックのみ)。

.NOTES
    管理者権限必須。AD 環境必須。
    破壊的操作はすべて -WhatIf / -Confirm をサポート。
#>

#Requires -RunAsAdministrator
#Requires -Version 5.1

[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [ValidateSet('Directories', 'NtfsAcl', 'Wfp', 'Gmsa', 'All')]
    [string]$Phase = 'All',

    [string]$AppRoot = 'C:\ProgramData\FeatureLocator',

    [string]$ServiceAccount = 'feature-locator-svc$',

    [string]$LogPath
)

# ----------------------------------------------------------------------------
# 共通ユーティリティ
# ----------------------------------------------------------------------------

$ErrorActionPreference = 'Stop'
$script:StartedAt = Get-Date
$script:ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$script:Report = @{
    started_at     = $script:StartedAt.ToString('o')
    phase          = $Phase
    app_root       = $AppRoot
    service_account= $ServiceAccount
    steps          = New-Object System.Collections.ArrayList
    errors         = New-Object System.Collections.ArrayList
}

function Write-StructuredLog {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)] [ValidateSet('INFO', 'WARN', 'ERROR')] [string]$Level,
        [Parameter(Mandatory)] [string]$Event,
        [hashtable]$Data = @{}
    )
    $entry = @{
        ts    = (Get-Date).ToString('o')
        level = $Level
        event = $Event
        phase = $Phase
    } + $Data
    $json = $entry | ConvertTo-Json -Compress -Depth 6
    Write-Host "[$Level] $Event $($Data | ConvertTo-Json -Compress -Depth 3)"
    if ($script:LogFile) {
        try {
            Add-Content -Path $script:LogFile -Value $json -Encoding UTF8 -ErrorAction SilentlyContinue
        } catch {
            # ログ書込失敗は標準出力のみで継続
        }
    }
}

function Add-Step {
    param([string]$Name, [string]$Status, [hashtable]$Detail = @{})
    [void]$script:Report.steps.Add(@{
        name   = $Name
        status = $Status
        detail = $Detail
        at     = (Get-Date).ToString('o')
    })
}

function Add-ErrorEntry {
    param([string]$Step, [string]$Message)
    [void]$script:Report.errors.Add(@{
        step    = $Step
        message = $Message
        at      = (Get-Date).ToString('o')
    })
}

# ----------------------------------------------------------------------------
# 前提チェック
# ----------------------------------------------------------------------------

function Test-Prerequisites {
    [CmdletBinding()]
    param()

    $issues = New-Object System.Collections.ArrayList

    # OS バージョン (Windows Server 2022 = 10.0.20348+ / Windows 11 開発機もOK)
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $caption = $os.Caption
    $build = [int]$os.BuildNumber
    Write-StructuredLog -Level INFO -Event 'os_detected' -Data @{ caption = $caption; build = $build }
    if ($build -lt 20348 -and -not ($caption -match 'Windows 11')) {
        [void]$issues.Add("OS Build $build は Server 2022 (20348) 未満。Server 2022 もしくは Windows 11 を推奨。")
    }

    # AD 参加確認
    $cs = Get-CimInstance -ClassName Win32_ComputerSystem
    if (-not $cs.PartOfDomain) {
        [void]$issues.Add("マシンが AD ドメインに未参加 (NFR-S-08 / gMSA 要件)。")
    } else {
        Write-StructuredLog -Level INFO -Event 'domain_joined' -Data @{ domain = $cs.Domain }
    }

    # Python 3.11+ 確認
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) {
        [void]$issues.Add("python が PATH に見つからない。Python 3.11+ をインストールしてください。")
    } else {
        try {
            $versionOutput = & python --version 2>&1
            if ($versionOutput -match 'Python (\d+)\.(\d+)\.(\d+)') {
                $major = [int]$Matches[1]; $minor = [int]$Matches[2]
                if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 11)) {
                    [void]$issues.Add("Python $versionOutput < 3.11。アップグレードしてください。")
                } else {
                    Write-StructuredLog -Level INFO -Event 'python_ok' -Data @{ version = "$major.$minor" }
                }
            }
        } catch {
            [void]$issues.Add("python --version 実行失敗: $_")
        }
    }

    # ActiveDirectory PowerShell モジュール (gMSA 操作用、無くてもチェック可)
    $adModule = Get-Module -ListAvailable -Name ActiveDirectory
    if (-not $adModule) {
        Write-StructuredLog -Level WARN -Event 'ad_module_missing' -Data @{
            hint = 'RSAT-AD-PowerShell を追加すると gMSA 確認が可能になります'
        }
    }

    if ($issues.Count -gt 0) {
        foreach ($i in $issues) {
            Write-StructuredLog -Level ERROR -Event 'prereq_failure' -Data @{ issue = $i }
            Add-ErrorEntry -Step 'Prerequisites' -Message $i
        }
        throw "前提チェック失敗: $($issues -join ' / ')"
    }

    Add-Step -Name 'Prerequisites' -Status 'ok'
}

# ----------------------------------------------------------------------------
# Phase: Directories
# ----------------------------------------------------------------------------

function Invoke-PhaseDirectories {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Root)

    # アーキ §14 のレイアウトに準拠
    $dirs = @(
        'config',
        'config\overrides',
        'state',
        'state\dict',
        'state\audit',
        'state\secrets',
        'state\run_logs',
        'state\vector',
        'raw',
        'raw\converted',
        'wiki',
        'wiki\features',
        'wiki\folders',
        'wiki\indexes',
        'backup'
    )

    $created = New-Object System.Collections.ArrayList
    $existed = New-Object System.Collections.ArrayList

    foreach ($rel in @('') + $dirs) {
        $target = if ($rel) { Join-Path $Root $rel } else { $Root }
        if (Test-Path -LiteralPath $target) {
            [void]$existed.Add($target)
            continue
        }
        if ($PSCmdlet.ShouldProcess($target, 'Create directory')) {
            try {
                New-Item -ItemType Directory -Path $target -Force | Out-Null
                [void]$created.Add($target)
                Write-StructuredLog -Level INFO -Event 'dir_created' -Data @{ path = $target }
            } catch {
                Add-ErrorEntry -Step 'Directories' -Message "$target : $_"
                Write-StructuredLog -Level ERROR -Event 'dir_create_failed' -Data @{
                    path  = $target
                    error = $_.ToString()
                }
                throw
            }
        }
    }

    Add-Step -Name 'Directories' -Status 'ok' -Detail @{
        created = $created
        existed = $existed
    }
}

# ----------------------------------------------------------------------------
# Phase: NTFS ACL (configure_ntfs_acl.ps1 委譲)
# ----------------------------------------------------------------------------

function Invoke-PhaseNtfsAcl {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Root, [string]$Account)

    $aclScript = Join-Path $script:ScriptDir 'configure_ntfs_acl.ps1'
    if (-not (Test-Path -LiteralPath $aclScript)) {
        throw "configure_ntfs_acl.ps1 が見つからない: $aclScript"
    }

    if ($PSCmdlet.ShouldProcess($Root, "Apply NTFS ACL (account=$Account)")) {
        $whatIf = $WhatIfPreference
        & $aclScript -AppRoot $Root -ServiceAccount $Account -WhatIf:$whatIf -Verbose:$VerbosePreference
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
            Add-ErrorEntry -Step 'NtfsAcl' -Message "configure_ntfs_acl.ps1 exit $LASTEXITCODE"
            throw "NTFS ACL 設定失敗 (exit $LASTEXITCODE)"
        }
    }

    Add-Step -Name 'NtfsAcl' -Status 'ok'
}

# ----------------------------------------------------------------------------
# Phase: WFP (configure_wfp.ps1 委譲)
# ----------------------------------------------------------------------------

function Invoke-PhaseWfp {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()

    $wfpScript = Join-Path $script:ScriptDir 'configure_wfp.ps1'
    if (-not (Test-Path -LiteralPath $wfpScript)) {
        throw "configure_wfp.ps1 が見つからない: $wfpScript"
    }

    if ($PSCmdlet.ShouldProcess('Windows Firewall', 'Apply egress default-deny rules')) {
        $whatIf = $WhatIfPreference
        & $wfpScript -WhatIf:$whatIf -Verbose:$VerbosePreference
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
            Add-ErrorEntry -Step 'Wfp' -Message "configure_wfp.ps1 exit $LASTEXITCODE"
            throw "WFP ルール配備失敗 (exit $LASTEXITCODE)"
        }
    }

    Add-Step -Name 'Wfp' -Status 'ok'
}

# ----------------------------------------------------------------------------
# Phase: gMSA (configure_gmsa.ps1 委譲、確認のみ)
# ----------------------------------------------------------------------------

function Invoke-PhaseGmsa {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Account)

    $gmsaScript = Join-Path $script:ScriptDir 'configure_gmsa.ps1'
    if (-not (Test-Path -LiteralPath $gmsaScript)) {
        throw "configure_gmsa.ps1 が見つからない: $gmsaScript"
    }

    # gMSA は AD 管理権限が無いマシンでは検証のみ
    try {
        & $gmsaScript -ServiceAccount $Account -Verbose:$VerbosePreference
        Add-Step -Name 'Gmsa' -Status 'ok'
    } catch {
        Write-StructuredLog -Level WARN -Event 'gmsa_check_warn' -Data @{
            account = $Account
            error   = $_.ToString()
            hint    = 'AD 管理者が手動で gMSA を作成する必要があります。doc/output/12_poc_env_setup_guide.md §3.1 を参照。'
        }
        Add-Step -Name 'Gmsa' -Status 'manual_required' -Detail @{
            account = $Account
            reason  = $_.ToString()
        }
        Add-ErrorEntry -Step 'Gmsa' -Message $_.ToString()
        # gMSA は実行ホスト以外に作成された場合の警告であり致命ではない。継続する。
    }
}

# ----------------------------------------------------------------------------
# 完了レポート
# ----------------------------------------------------------------------------

function Write-CompletionReport {
    [CmdletBinding()]
    param()

    $script:Report.finished_at = (Get-Date).ToString('o')
    $script:Report.duration_seconds = [int]((Get-Date) - $script:StartedAt).TotalSeconds
    $script:Report.success = ($script:Report.errors.Count -eq 0)

    $reportPath = Join-Path $AppRoot ("state\run_logs\setup_report_{0}.json" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
    if (Test-Path -LiteralPath (Split-Path -Parent $reportPath)) {
        $script:Report | ConvertTo-Json -Depth 8 | Set-Content -Path $reportPath -Encoding UTF8
        Write-Host ""
        Write-Host "=== Setup Report ==="
        Write-Host "Phase     : $Phase"
        Write-Host "Success   : $($script:Report.success)"
        Write-Host "Duration  : $($script:Report.duration_seconds)s"
        Write-Host "Steps     : $($script:Report.steps.Count)"
        Write-Host "Errors    : $($script:Report.errors.Count)"
        Write-Host "Report    : $reportPath"
        Write-Host "===================="
    } else {
        Write-Warning "ログディレクトリが存在しないためレポートを標準出力のみに出力: "
        $script:Report | ConvertTo-Json -Depth 8 | Write-Host
    }
}

# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

try {
    # ログ出力先決定 (Directories フェーズ完了後にファイルログ有効化)
    if (-not $LogPath) {
        $LogPath = Join-Path $AppRoot ("state\run_logs\setup_{0}.jsonl" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
    }
    $script:LogFile = $null  # Directories フェーズ後に有効化

    Write-StructuredLog -Level INFO -Event 'setup_started' -Data @{
        phase           = $Phase
        app_root        = $AppRoot
        service_account = $ServiceAccount
        whatif          = $WhatIfPreference.IsPresent
    }

    Test-Prerequisites

    if ($Phase -in @('Directories', 'All')) {
        Invoke-PhaseDirectories -Root $AppRoot
        # ディレクトリ作成後にファイルログを有効化
        if (Test-Path -LiteralPath (Split-Path -Parent $LogPath)) {
            $script:LogFile = $LogPath
            Write-StructuredLog -Level INFO -Event 'logfile_attached' -Data @{ path = $LogPath }
        }
    }

    if ($Phase -in @('NtfsAcl', 'All')) {
        Invoke-PhaseNtfsAcl -Root $AppRoot -Account $ServiceAccount
    }

    if ($Phase -in @('Wfp', 'All')) {
        Invoke-PhaseWfp
    }

    if ($Phase -in @('Gmsa', 'All')) {
        Invoke-PhaseGmsa -Account $ServiceAccount
    }

    Write-StructuredLog -Level INFO -Event 'setup_completed' -Data @{ errors = $script:Report.errors.Count }

} catch {
    Add-ErrorEntry -Step 'Main' -Message $_.ToString()
    Write-StructuredLog -Level ERROR -Event 'setup_failed' -Data @{ error = $_.ToString() }
    Write-CompletionReport
    exit 1
} finally {
    Write-CompletionReport
}

exit 0
