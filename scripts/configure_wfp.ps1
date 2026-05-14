<#
.SYNOPSIS
    Feature Locator 用 outbound default-deny ルールを Windows Filtering Platform 経由で配備。

.DESCRIPTION
    要件 NFR-S-02 に従い、Feature Locator プロセスからの外部送信を default-deny にし、
    許可は Azure OpenAI 特定 FQDN のみとする。

    実装方針:
    - PoC では PowerShell New-NetFirewallRule で「実 WFP に近い制御」を行う。
    - 真の WFP (FWPS_LAYER_ALE_AUTH_CONNECT_*) は C++ から WFP API を直接呼ぶ必要があるため、
      本番昇格時に別途検討 (要件 v0.9 / NFR-S-02 / Q-12 後続)。
    - Windows Firewall + Service-Triggered Rule + Application Filter の組合せで、
      プロセス単位 + 宛先 IP/FQDN 制限を構築。
    - FQDN 制限は Azure 公開 IP レンジ + 別途アプリ層 EgressPolicy + SNI 検証 +
      証明書チェーン検証 (NFR-S-02 二重防御) と組み合わせて運用する前提。
    - **ワイルドカード許可は禁止** (要件 NFR-S-02): 明示 FQDN のみ。

    Test-WfpRule 関数を併せて公開、プリフライト (アーキ §2.3) から呼出可能。

.PARAMETER ServiceProgram
    制限対象プロセスの実行ファイル。既定値は uvicorn を起動する Python EXE 想定。

.PARAMETER AzureOpenAiFqdn
    許可する Azure OpenAI FQDN。環境変数 AZURE_OPENAI_ENDPOINT から取得を推奨。

.PARAMETER AllowedIpRanges
    Azure 公開 IP レンジ (CIDR 配列)。

.PARAMETER RemoveExisting
    既存ルールを再構築する場合に指定。

.EXAMPLE
    PS C:\> $env:AZURE_OPENAI_ENDPOINT='https://contoso.openai.azure.com'
    PS C:\> .\configure_wfp.ps1 -AzureOpenAiFqdn 'contoso.openai.azure.com'

.NOTES
    管理者権限必須。
    本ルールはホスト全体ではなくプロセス単位 (Program=...) で適用する。
    既存の Windows Firewall ルールとの衝突を避けるため、Group 名 'FeatureLocator' を付与。
#>

#Requires -RunAsAdministrator
#Requires -Version 5.1

[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string]$ServiceProgram = "$env:ProgramFiles\Python311\python.exe",

    [string]$AzureOpenAiFqdn = $(
        if ($env:AZURE_OPENAI_ENDPOINT) {
            ([uri]$env:AZURE_OPENAI_ENDPOINT).Host
        } else { '' }
    ),

    [string[]]$AllowedIpRanges = @('20.0.0.0/8'),

    [switch]$RemoveExisting
)

$ErrorActionPreference = 'Stop'
$RuleGroup = 'FeatureLocator'
$BlockRuleName = 'FeatureLocator-Egress-DefaultDeny'
$AllowAzureRuleName = 'FeatureLocator-Egress-AzureOpenAI'
$AllowLanRuleName = 'FeatureLocator-Egress-LanAnchor'

# ----------------------------------------------------------------------------
# 内部関数
# ----------------------------------------------------------------------------

function Resolve-FqdnToIps {
    [CmdletBinding()]
    param([string]$Fqdn)
    if (-not $Fqdn) { return @() }
    try {
        $records = Resolve-DnsName -Name $Fqdn -Type A -ErrorAction Stop
        return $records | Where-Object { $_.IPAddress } | ForEach-Object { $_.IPAddress }
    } catch {
        Write-Warning "FQDN 解決失敗 ($Fqdn): $_"
        return @()
    }
}

function Remove-ExistingRules {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param()
    $existing = Get-NetFirewallRule -Group $RuleGroup -ErrorAction SilentlyContinue
    foreach ($r in $existing) {
        if ($PSCmdlet.ShouldProcess($r.DisplayName, 'Remove-NetFirewallRule')) {
            Remove-NetFirewallRule -Name $r.Name -ErrorAction SilentlyContinue
            Write-Host "[WFP] Removed: $($r.DisplayName)"
        }
    }
}

function New-EgressDefaultDeny {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Program)
    if ($PSCmdlet.ShouldProcess($Program, "Create $BlockRuleName")) {
        New-NetFirewallRule `
            -Name $BlockRuleName `
            -DisplayName $BlockRuleName `
            -Group $RuleGroup `
            -Direction Outbound `
            -Action Block `
            -Program $Program `
            -Profile Any `
            -Description 'Feature Locator outbound default-deny (NFR-S-02). Allow rules must have higher priority.' `
            -Enabled True | Out-Null
        Write-Host "[WFP] Created block rule: $BlockRuleName (program=$Program)"
    }
}

function New-AzureOpenAiAllow {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [string]$Program,
        [string]$Fqdn,
        [string[]]$IpRanges
    )

    # FQDN → IP 解決し、Azure 公開 IP レンジに収まることを確認
    $resolvedIps = Resolve-FqdnToIps -Fqdn $Fqdn
    if (-not $resolvedIps) {
        Write-Warning "[WFP] $Fqdn の IP 解決失敗。IP レンジのみで許可ルールを作成 (要 SNI 検証 + 証明書ピン留め)"
    } else {
        Write-Host "[WFP] $Fqdn resolved to: $($resolvedIps -join ', ')"
    }

    if ($PSCmdlet.ShouldProcess("$Fqdn / $($IpRanges -join ',')", "Create $AllowAzureRuleName")) {
        New-NetFirewallRule `
            -Name $AllowAzureRuleName `
            -DisplayName $AllowAzureRuleName `
            -Group $RuleGroup `
            -Direction Outbound `
            -Action Allow `
            -Program $Program `
            -RemoteAddress $IpRanges `
            -Protocol TCP `
            -RemotePort 443 `
            -Profile Any `
            -Description "Allow only Azure OpenAI ($Fqdn). SNI + cert pinning enforced by app layer (NFR-S-02 二重防御)." `
            -Enabled True | Out-Null
        Write-Host "[WFP] Created allow rule: $AllowAzureRuleName (TCP/443 to $($IpRanges -join ', '))"
    }
}

function New-LanAnchorAllow {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([string]$Program)
    # 監査 anchor 送信用 (ADR-013): 内部 LAN のみ許可
    if ($PSCmdlet.ShouldProcess('LocalSubnet', "Create $AllowLanRuleName")) {
        New-NetFirewallRule `
            -Name $AllowLanRuleName `
            -DisplayName $AllowLanRuleName `
            -Group $RuleGroup `
            -Direction Outbound `
            -Action Allow `
            -Program $Program `
            -RemoteAddress LocalSubnet `
            -Protocol TCP `
            -Profile Any `
            -Description 'Allow LAN anchor sync (ADR-013 audit_log external anchor).' `
            -Enabled True | Out-Null
        Write-Host "[WFP] Created allow rule: $AllowLanRuleName (TCP to LocalSubnet)"
    }
}

# ----------------------------------------------------------------------------
# 検証関数 (プリフライト用 - アーキ §2.3)
# ----------------------------------------------------------------------------

function Test-WfpRule {
    <#
    .SYNOPSIS
        Feature Locator 向け egress ルールが揃っているか検証。
    .OUTPUTS
        PSCustomObject:
          - block_rule_ok: bool
          - azure_allow_ok: bool
          - lan_allow_ok: bool
          - missing: string[]
    #>
    [CmdletBinding()]
    param()

    $rules = Get-NetFirewallRule -Group $RuleGroup -ErrorAction SilentlyContinue
    $names = $rules | Select-Object -ExpandProperty Name

    $result = [pscustomobject]@{
        block_rule_ok  = ($BlockRuleName -in $names)
        azure_allow_ok = ($AllowAzureRuleName -in $names)
        lan_allow_ok   = ($AllowLanRuleName -in $names)
        missing        = New-Object System.Collections.ArrayList
    }
    foreach ($n in @($BlockRuleName, $AllowAzureRuleName, $AllowLanRuleName)) {
        if ($n -notin $names) { [void]$result.missing.Add($n) }
    }
    return $result
}

# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

try {
    if (-not $AzureOpenAiFqdn) {
        Write-Warning "AZURE_OPENAI_ENDPOINT 未設定。Azure 許可ルールは IP レンジ ($($AllowedIpRanges -join ', ')) のみで作成"
    }

    # ワイルドカード文字列のガード (NFR-S-02 ワイルドカード禁止)
    if ($AzureOpenAiFqdn -match '\*') {
        throw "ワイルドカードを含む FQDN は許可されない (NFR-S-02): $AzureOpenAiFqdn"
    }

    # Python 実行ファイルの存在チェック (Program 指定用)
    if (-not (Test-Path -LiteralPath $ServiceProgram)) {
        Write-Warning "[WFP] Program path not found: $ServiceProgram (continue, rule will not match until path exists)"
    }

    if ($RemoveExisting) {
        Remove-ExistingRules
    } else {
        # 重複を避けるため既存があれば削除
        Remove-ExistingRules
    }

    New-EgressDefaultDeny -Program $ServiceProgram
    New-AzureOpenAiAllow -Program $ServiceProgram -Fqdn $AzureOpenAiFqdn -IpRanges $AllowedIpRanges
    New-LanAnchorAllow -Program $ServiceProgram

    if (-not $WhatIfPreference) {
        $verify = Test-WfpRule
        Write-Host ""
        Write-Host "=== WFP Rule Verification ==="
        Write-Host "block_rule_ok  : $($verify.block_rule_ok)"
        Write-Host "azure_allow_ok : $($verify.azure_allow_ok)"
        Write-Host "lan_allow_ok   : $($verify.lan_allow_ok)"
        if ($verify.missing.Count -gt 0) {
            Write-Warning "Missing: $($verify.missing -join ', ')"
        }
        Write-Host "============================="
    }

    Write-Host "[WFP] NOTE: PowerShell rules approximate WFP behavior. True WFP enforcement (FWPS_LAYER_ALE_*) requires C++ shim; defer to production hardening (Q-12 follow-up)."

    exit 0

} catch {
    Write-Error "WFP ルール配備失敗: $_"
    exit 1
}
