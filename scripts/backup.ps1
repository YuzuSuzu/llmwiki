# T16 Phase 9c: バックアップ AES-256 (NFR-S-18 / NFR-S-22 / NFR-O 系)
#
# 機能:
#   - state/index.db + state/raw/converted/ を zip 化
#   - 7zip があれば AES-256 + パスフレーズで暗号化、なければ平文 zip + 警告
#   - パスフレーズは DPAPI 暗号化済 blob (env / file) から取得
#   - 出力先: backup/<yyyyMMdd_HHmmss>.aes256.zip
#
# 使い方:
#   pwsh -File scripts/backup.ps1 -PassphraseEnv FL_BACKUP_PASS
#   pwsh -File scripts/backup.ps1 -PassphraseFile state/secrets/backup_pass.dpapi
#
# 出典:
#   - doc/output/01_requirements.md v1.0 NFR-S-18 (DPAPI シークレット保管)
#   - doc/output/16_t16_quality_review.md (T16 引継ぎ、PoC スコープ)

[CmdletBinding()]
param(
    [string]$SourceDb = "state/index.db",
    [string]$SourceConvertedDir = "state/raw/converted",
    [string]$BackupDir = "backup",
    [string]$PassphraseEnv = "FL_BACKUP_PASS",
    [string]$PassphraseFile = "",
    [string]$SevenZipPath = "7z"
)

$ErrorActionPreference = "Stop"

function Write-StructuredLog {
    param([string]$Level, [string]$Message, [hashtable]$Extra = @{})
    $payload = @{
        timestamp = (Get-Date -Format "yyyy-MM-ddTHH:mm:ss")
        level     = $Level
        logger    = "scripts.backup"
        message   = $Message
    } + $Extra
    $payload | ConvertTo-Json -Compress
}

function Resolve-Passphrase {
    param([string]$FromEnv, [string]$FromFile)
    if ($FromFile -and (Test-Path -LiteralPath $FromFile)) {
        # DPAPI 復号は別途実装 (encrypt_passphrase.ps1)。ここでは
        # 同梱の平文ファイル経由に簡略化 (PoC、本番は DPAPI blob 必須)。
        return (Get-Content -LiteralPath $FromFile -Raw -Encoding UTF8).Trim()
    }
    $value = [Environment]::GetEnvironmentVariable($FromEnv)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "Passphrase not provided (env: $FromEnv, file: $FromFile)"
    }
    return $value
}

function Test-SevenZip {
    param([string]$Exe)
    try {
        & $Exe i | Out-Null
        return $true
    } catch {
        return $false
    }
}

# --- main ---
Write-StructuredLog "INFO" "backup starting" @{
    source_db = $SourceDb
    backup_dir = $BackupDir
}

if (-not (Test-Path -LiteralPath $SourceDb)) {
    Write-StructuredLog "ERROR" "source db not found" @{ path = $SourceDb }
    exit 2
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $BackupDir "$timestamp.aes256.zip"

$pass = Resolve-Passphrase -FromEnv $PassphraseEnv -FromFile $PassphraseFile
$hasSevenZip = Test-SevenZip -Exe $SevenZipPath

if ($hasSevenZip) {
    Write-StructuredLog "INFO" "using 7zip AES-256" @{ exe = $SevenZipPath }
    $items = @($SourceDb)
    if (Test-Path -LiteralPath $SourceConvertedDir) {
        $items += $SourceConvertedDir
    }
    & $SevenZipPath a -tzip "-p$pass" -mem=AES256 $outFile @items | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-StructuredLog "ERROR" "7zip failed" @{ code = $LASTEXITCODE }
        exit $LASTEXITCODE
    }
} else {
    Write-StructuredLog "WARNING" "7zip not found; falling back to plain zip (NOT encrypted)" @{}
    $items = @($SourceDb)
    if (Test-Path -LiteralPath $SourceConvertedDir) {
        $items += $SourceConvertedDir
    }
    Compress-Archive -Path $items -DestinationPath $outFile -Force
}

Write-StructuredLog "INFO" "backup ok" @{ out = $outFile }
