<#
.SYNOPSIS
    Feature Locator アプリルートに NTFS ACL を設定する。

.DESCRIPTION
    アーキ doc/output/04_architecture.md §14.1 および要件 NFR-S-08 に従い、
    C:\ProgramData\FeatureLocator 配下を feature-locator-svc 排他にする。

    操作:
    - ルートに継承遮断 (icacls /inheritance:r)
    - feature-locator-svc / SYSTEM / Administrators に Full Control
    - 一般ユーザ (Authenticated Users / Users) からの相続を遮断
    - state\index.db には追加で svc / SYSTEM のみのフラット ACL を適用
    - 受入条件 #16 (NTFS による直接アクセス拒否) を検証可能な構造化結果を返す

    Test-NtfsAcl 関数を併せて公開、CI から呼び出し可能。

.PARAMETER AppRoot
    アプリルート。既定値 C:\ProgramData\FeatureLocator。

.PARAMETER ServiceAccount
    フル権限を付与するサービスアカウント。既定値 feature-locator-svc$。

.PARAMETER SkipIndexDb
    state\index.db が未生成の場合でもエラーにせず、後段の Scanner 初回起動時に
    再度本スクリプトを動かす運用を許容する。

.EXAMPLE
    PS C:\> .\configure_ntfs_acl.ps1 -WhatIf

.EXAMPLE
    PS C:\> .\configure_ntfs_acl.ps1 -ServiceAccount 'DOMAIN\feature-locator-svc$'

.NOTES
    Acceptance Criteria #16 (NFR-S-08): 一般ユーザによる state\index.db 直接 open は
    Windows レイヤで拒否されること。Test-NtfsAcl で構造化検証可能。
#>

#Requires -RunAsAdministrator
#Requires -Version 5.1

[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string]$AppRoot = 'C:\ProgramData\FeatureLocator',
    [string]$ServiceAccount = 'feature-locator-svc$',
    [switch]$SkipIndexDb
)

$ErrorActionPreference = 'Stop'

# ----------------------------------------------------------------------------
# 内部関数
# ----------------------------------------------------------------------------

function Invoke-IcaclsSafe {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [Parameter(Mandatory)] [string]$Path,
        [Parameter(Mandatory)] [string[]]$Arguments,
        [string]$Description
    )
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "ACL 設定対象が存在しない: $Path"
    }
    $desc = if ($Description) { $Description } else { ($Arguments -join ' ') }
    if ($PSCmdlet.ShouldProcess($Path, "icacls $desc")) {
        $output = & icacls $Path @Arguments 2>&1
        $exit = $LASTEXITCODE
        Write-Verbose ($output -join [Environment]::NewLine)
        if ($exit -ne 0) {
            throw "icacls failed (exit=$exit) on $Path : $output"
        }
        return $output
    }
}

function Set-RootAcl {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Root, [string]$Account)

    Write-Host "[NtfsAcl] Root inheritance removal: $Root"
    Invoke-IcaclsSafe -Path $Root -Arguments @('/inheritance:r') -Description 'inheritance:r'

    # Service account / SYSTEM / Administrators に再帰 Full
    $grantArgs = @(
        '/grant:r',
        "${Account}:(OI)(CI)F",
        'SYSTEM:(OI)(CI)F',
        'Administrators:(OI)(CI)F'
    )
    Write-Host "[NtfsAcl] Granting Full Control to $Account / SYSTEM / Administrators"
    Invoke-IcaclsSafe -Path $Root -Arguments $grantArgs -Description "grant $Account/SYSTEM/Administrators F"

    # Authenticated Users / Users が継承で残っていれば明示的に削除
    foreach ($principal in @('Authenticated Users', 'Users', 'Everyone')) {
        try {
            Invoke-IcaclsSafe -Path $Root -Arguments @('/remove:g', $principal) -Description "remove $principal"
        } catch {
            # 元から不在なら継続
            Write-Verbose "remove $principal skipped: $_"
        }
    }
}

function Set-IndexDbAcl {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Root, [string]$Account)

    $indexDb = Join-Path $Root 'state\index.db'
    if (-not (Test-Path -LiteralPath $indexDb)) {
        if ($SkipIndexDb) {
            Write-Warning "[NtfsAcl] state\index.db 未生成、SkipIndexDb 指定によりスキップ"
            return
        }
        # PoC 初期は空ファイルを placeholder として作成 (Scanner 起動時に SQLite が初期化)
        if ($PSCmdlet.ShouldProcess($indexDb, 'Create placeholder file for ACL')) {
            New-Item -ItemType File -Path $indexDb -Force | Out-Null
        }
    }

    Write-Host "[NtfsAcl] Hardening index.db ACL: $indexDb"
    Invoke-IcaclsSafe -Path $indexDb -Arguments @('/inheritance:r') -Description 'index.db inheritance:r'
    Invoke-IcaclsSafe -Path $indexDb -Arguments @(
        '/grant:r',
        "${Account}:F",
        'SYSTEM:F'
    ) -Description "index.db grant svc/SYSTEM only"

    # state\secrets, state\audit はさらに厳格化 (svc のみ、Administrators 継承も遮断)
    foreach ($subPath in @('state\secrets', 'state\audit')) {
        $abs = Join-Path $Root $subPath
        if (Test-Path -LiteralPath $abs) {
            Write-Host "[NtfsAcl] Hardening $subPath"
            Invoke-IcaclsSafe -Path $abs -Arguments @('/inheritance:r') -Description "$subPath inheritance:r"
            Invoke-IcaclsSafe -Path $abs -Arguments @(
                '/grant:r',
                "${Account}:(OI)(CI)F",
                'SYSTEM:(OI)(CI)F'
            ) -Description "$subPath grant svc/SYSTEM (OI)(CI)"
        }
    }
}

# ----------------------------------------------------------------------------
# 検証関数 (CI / 受入テストから呼出可能)
# ----------------------------------------------------------------------------

function Test-NtfsAcl {
    <#
    .SYNOPSIS
        Feature Locator アプリルートの NTFS ACL が AC-16 を満たすことを検証。
    .OUTPUTS
        PSCustomObject:
          - root_ok: bool      ルートが継承遮断 + svc/SYSTEM/Administrators のみ
          - index_db_ok: bool  index.db が svc/SYSTEM のみ (Administrators 不在)
          - secrets_ok: bool   state\secrets が svc/SYSTEM のみ
          - issues: string[]   違反項目
    #>
    [CmdletBinding()]
    param(
        [string]$AppRoot = 'C:\ProgramData\FeatureLocator',
        [string]$ServiceAccount = 'feature-locator-svc$'
    )

    $result = [pscustomobject]@{
        root_ok      = $false
        index_db_ok  = $false
        secrets_ok   = $false
        issues       = New-Object System.Collections.ArrayList
    }

    if (-not (Test-Path -LiteralPath $AppRoot)) {
        [void]$result.issues.Add("AppRoot 不在: $AppRoot")
        return $result
    }

    # ルート ACL 確認
    $rootAcl = (& icacls $AppRoot) -join [Environment]::NewLine
    $svcLeaf = $ServiceAccount.TrimEnd('$').Split('\')[-1]
    $hasInheritanceDisabled = $rootAcl -match 'Disabled' -or -not ($rootAcl -match '\(I\)')
    $hasSvc = $rootAcl -match [regex]::Escape($svcLeaf)
    $hasUsers = $rootAcl -match 'BUILTIN\\Users' -or $rootAcl -match 'Authenticated Users' -or $rootAcl -match 'Everyone'

    if ($hasInheritanceDisabled -and $hasSvc -and -not $hasUsers) {
        $result.root_ok = $true
    } else {
        if (-not $hasInheritanceDisabled) { [void]$result.issues.Add('root: 継承が遮断されていない') }
        if (-not $hasSvc) { [void]$result.issues.Add("root: ${ServiceAccount} の ACE 不在") }
        if ($hasUsers) { [void]$result.issues.Add('root: Users/Authenticated Users/Everyone が残存') }
    }

    # index.db ACL 確認
    $indexDb = Join-Path $AppRoot 'state\index.db'
    if (Test-Path -LiteralPath $indexDb) {
        $dbAcl = (& icacls $indexDb) -join [Environment]::NewLine
        $dbHasAdmin = $dbAcl -match 'BUILTIN\\Administrators'
        $dbHasSvc = $dbAcl -match [regex]::Escape($svcLeaf)
        if ($dbHasSvc -and -not $dbHasAdmin) {
            $result.index_db_ok = $true
        } else {
            if (-not $dbHasSvc) { [void]$result.issues.Add('index.db: svc 不在') }
            if ($dbHasAdmin)    { [void]$result.issues.Add('index.db: Administrators が残存 (NFR-S-16 違反)') }
        }
    } else {
        [void]$result.issues.Add('index.db 未生成 (Scanner 起動前ならOK、本番判定時はNG)')
    }

    # state\secrets ACL 確認
    $secrets = Join-Path $AppRoot 'state\secrets'
    if (Test-Path -LiteralPath $secrets) {
        $sAcl = (& icacls $secrets) -join [Environment]::NewLine
        $sHasUsers = $sAcl -match 'BUILTIN\\Users' -or $sAcl -match 'Authenticated Users' -or $sAcl -match 'Everyone'
        $sHasSvc = $sAcl -match [regex]::Escape($svcLeaf)
        $result.secrets_ok = ($sHasSvc -and -not $sHasUsers)
        if (-not $result.secrets_ok) {
            [void]$result.issues.Add('state\secrets: ACL 不正')
        }
    } else {
        [void]$result.issues.Add('state\secrets 未作成')
    }

    return $result
}

# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

try {
    if (-not (Test-Path -LiteralPath $AppRoot)) {
        throw "AppRoot が存在しない: $AppRoot (setup_poc_env.ps1 -Phase Directories を先に実行してください)"
    }

    Write-Host "[NtfsAcl] AppRoot=$AppRoot ServiceAccount=$ServiceAccount"

    # サービスアカウント解決チェック
    # gMSA は末尾 '$' を持つ。ローカルテスト時は通常アカウントでも可。
    Set-RootAcl -Root $AppRoot -Account $ServiceAccount
    Set-IndexDbAcl -Root $AppRoot -Account $ServiceAccount

    # 検証
    if (-not $WhatIfPreference) {
        $verify = Test-NtfsAcl -AppRoot $AppRoot -ServiceAccount $ServiceAccount
        Write-Host ""
        Write-Host "=== NTFS ACL Verification ==="
        Write-Host "root_ok     : $($verify.root_ok)"
        Write-Host "index_db_ok : $($verify.index_db_ok)"
        Write-Host "secrets_ok  : $($verify.secrets_ok)"
        if ($verify.issues.Count -gt 0) {
            Write-Warning "Issues:"
            foreach ($i in $verify.issues) { Write-Warning "  - $i" }
        }
        Write-Host "============================="
    }

    exit 0

} catch {
    Write-Error "NTFS ACL 設定失敗: $_"
    exit 1
}
