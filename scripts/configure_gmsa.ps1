<#
.SYNOPSIS
    gMSA `feature-locator-svc` の存在確認と本マシンへの紐付け確認 (検証のみ)。

.DESCRIPTION
    gMSA の作成自体は AD 管理権限を必要とする。本スクリプトは:
    1. KdsRootKey の存在確認 (なければ AD 管理者に新規発行を案内)
    2. Get-ADServiceAccount で gMSA の存在確認
    3. Test-ADServiceAccount で本マシンが gMSA を利用可能か確認
    4. 不在の場合は手動作成手順を標準出力で案内

    破壊的変更は行わない (-WhatIf 不要だが互換のためサポート)。

.PARAMETER ServiceAccount
    確認対象 gMSA 名 (末尾 '$' 付き)。既定値 feature-locator-svc$。

.EXAMPLE
    PS C:\> .\configure_gmsa.ps1

.EXAMPLE
    PS C:\> .\configure_gmsa.ps1 -ServiceAccount 'feature-locator-svc$' -Verbose

.NOTES
    要件 NFR-S-08 / アーキ §13.2 参照。
    AD 管理権限を持つアカウントで一度だけ手動実行する手順を doc/output/12_poc_env_setup_guide.md §3.1 に記載。
#>

#Requires -Version 5.1
#Requires -RunAsAdministrator

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$ServiceAccount = 'feature-locator-svc$'
)

$ErrorActionPreference = 'Stop'

function Write-ManualInstructions {
    param([string]$Account)
    $accountName = $Account.TrimEnd('$')
    $hostName = $env:COMPUTERNAME
    Write-Host ""
    Write-Host "===== gMSA 手動作成手順 (AD 管理者用) ====="
    Write-Host ""
    Write-Host "# 1. KDS Root Key が無い場合 (フォレストで一度だけ。本番では -EffectiveTime に注意)"
    Write-Host "Add-KdsRootKey -EffectiveImmediately"
    Write-Host ""
    Write-Host "# 2. gMSA 作成 (DNS 名は環境に合わせて調整)"
    Write-Host "New-ADServiceAccount -Name '$accountName' ``"
    Write-Host "    -DNSHostName '$accountName.<your-domain>' ``"
    Write-Host "    -PrincipalsAllowedToRetrieveManagedPassword '$hostName$' ``"
    Write-Host "    -ServicePrincipalNames @('HOST/$accountName')"
    Write-Host ""
    Write-Host "# 3. 本マシンへのインストール"
    Write-Host "Install-ADServiceAccount -Identity '$accountName'"
    Write-Host ""
    Write-Host "# 4. 確認"
    Write-Host "Test-ADServiceAccount -Identity '$accountName'   # True であること"
    Write-Host ""
    Write-Host "=========================================="
    Write-Host ""
}

try {
    $accountName = $ServiceAccount.TrimEnd('$')
    Write-Host "[gMSA] Checking $accountName ..."

    $adModule = Get-Module -ListAvailable -Name ActiveDirectory
    if (-not $adModule) {
        Write-Warning "ActiveDirectory PowerShell モジュール未インストール。"
        Write-Warning "  RSAT-AD-PowerShell を追加してください:"
        Write-Warning "    Add-WindowsCapability -Online -Name 'Rsat.ActiveDirectory.DS-LDS.Tools~~~~0.0.1.0'"
        Write-ManualInstructions -Account $ServiceAccount
        throw "ActiveDirectory モジュール不在。手動手順を実施後に再実行してください。"
    }

    Import-Module ActiveDirectory -ErrorAction Stop

    # KdsRootKey 確認
    $kdsKeys = Get-KdsRootKey -ErrorAction SilentlyContinue
    if (-not $kdsKeys) {
        Write-Warning "[gMSA] KdsRootKey が見つからない。AD 管理者に発行を依頼してください。"
        Write-ManualInstructions -Account $ServiceAccount
        throw "KdsRootKey 不在"
    } else {
        $effectiveKeys = $kdsKeys | Where-Object { $_.EffectiveTime -lt (Get-Date) }
        Write-Host "[gMSA] KdsRootKey: $($kdsKeys.Count) 件 (Effective: $($effectiveKeys.Count) 件)"
        if (-not $effectiveKeys) {
            Write-Warning "[gMSA] 有効な KdsRootKey が無い (EffectiveTime 未到来)。"
            throw "有効な KdsRootKey 不在"
        }
    }

    # gMSA 存在確認
    $svc = Get-ADServiceAccount -Identity $accountName -ErrorAction SilentlyContinue
    if (-not $svc) {
        Write-Warning "[gMSA] $accountName が AD に存在しない。"
        Write-ManualInstructions -Account $ServiceAccount
        throw "gMSA $accountName 不在"
    }
    Write-Host "[gMSA] Found: $($svc.DistinguishedName)"

    # 本マシンの利用可否確認
    try {
        $usable = Test-ADServiceAccount -Identity $accountName
        if ($usable) {
            Write-Host "[gMSA] Test-ADServiceAccount: True (本マシンで利用可能)"
        } else {
            Write-Warning "[gMSA] Test-ADServiceAccount: False"
            Write-Warning "  本マシン ($($env:COMPUTERNAME)) を PrincipalsAllowedToRetrieveManagedPassword に追加し、"
            Write-Warning "  Install-ADServiceAccount -Identity '$accountName' を実行してください。"
            Write-ManualInstructions -Account $ServiceAccount
            throw "本マシンで利用不可"
        }
    } catch {
        Write-Warning "[gMSA] Test-ADServiceAccount 失敗: $_"
        Write-ManualInstructions -Account $ServiceAccount
        throw
    }

    # PrincipalsAllowedToRetrieveManagedPassword に本マシンが含まれるか
    $allowed = $svc.PrincipalsAllowedToRetrieveManagedPassword
    $hostMatch = $allowed | Where-Object { $_ -match $env:COMPUTERNAME }
    if (-not $hostMatch) {
        Write-Warning "[gMSA] PrincipalsAllowedToRetrieveManagedPassword に本マシンが含まれない。"
    } else {
        Write-Host "[gMSA] PrincipalsAllowedToRetrieveManagedPassword: 本マシン含む"
    }

    Write-Host "[gMSA] All checks passed."
    exit 0

} catch {
    Write-Error "[gMSA] チェック失敗: $_"
    exit 1
}
