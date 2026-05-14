# T16 Phase 9c: バックアップ復元スクリプト (PoC、参考実装)
#
# 機能:
#   - backup/<timestamp>.aes256.zip を 7zip で復号展開
#   - state/ 配下に上書き展開 (上書き前に既存 state/ を state.<ts>.bak/ に退避)
#
# 出典:
#   - doc/output/01_requirements.md v1.0 NFR-O-* (運用要件)

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string]$BackupFile,
    [string]$PassphraseEnv = "FL_BACKUP_PASS",
    [string]$PassphraseFile = "",
    [string]$SevenZipPath = "7z",
    [string]$StateDir = "state"
)

$ErrorActionPreference = "Stop"

function Write-StructuredLog {
    param([string]$Level, [string]$Message, [hashtable]$Extra = @{})
    $payload = @{
        timestamp = (Get-Date -Format "yyyy-MM-ddTHH:mm:ss")
        level     = $Level
        logger    = "scripts.restore"
        message   = $Message
    } + $Extra
    $payload | ConvertTo-Json -Compress
}

function Resolve-Passphrase {
    param([string]$FromEnv, [string]$FromFile)
    if ($FromFile -and (Test-Path -LiteralPath $FromFile)) {
        return (Get-Content -LiteralPath $FromFile -Raw -Encoding UTF8).Trim()
    }
    $value = [Environment]::GetEnvironmentVariable($FromEnv)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "Passphrase not provided (env: $FromEnv, file: $FromFile)"
    }
    return $value
}

if (-not (Test-Path -LiteralPath $BackupFile)) {
    Write-StructuredLog "ERROR" "backup file not found" @{ path = $BackupFile }
    exit 2
}

if (Test-Path -LiteralPath $StateDir) {
    $bak = "$StateDir.$(Get-Date -Format 'yyyyMMdd_HHmmss').bak"
    Move-Item -LiteralPath $StateDir -Destination $bak
    Write-StructuredLog "INFO" "existing state moved" @{ to = $bak }
}

$pass = Resolve-Passphrase -FromEnv $PassphraseEnv -FromFile $PassphraseFile
& $SevenZipPath x -y "-p$pass" $BackupFile | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-StructuredLog "ERROR" "7zip restore failed" @{ code = $LASTEXITCODE }
    exit $LASTEXITCODE
}

Write-StructuredLog "INFO" "restore ok" @{ from = $BackupFile }
