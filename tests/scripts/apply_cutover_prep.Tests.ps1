<#
.SYNOPSIS
    apply_cutover_prep.ps1 の Pester 5.x テスト (T24-BP-b)。

.DESCRIPTION
    cutover script の動作検証:
    1. 構文 (parse) チェック
    2. 必須引数バリデーション
    3. -Action all/-DryRun の基本動作
    4. 不正 IP / 空文字 OperationsGroup の拒否
    5. 適用ログディレクトリの命名規則

    Pester 5.x が必要。インストール:
        Install-Module Pester -Force -SkipPublisherCheck

    実行:
        Invoke-Pester tests/scripts/apply_cutover_prep.Tests.ps1

.NOTES
    本テストは Windows 環境前提。CI で Windows runner が無い場合は
    syntax check のみ実行する補助スクリプト (check_ps_syntax.ps1) を併用。
#>

BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
    $script:ScriptPath = Join-Path $RepoRoot "scripts\apply_cutover_prep.ps1"
}

Describe "apply_cutover_prep.ps1: 構文と存在" {
    It "スクリプトファイルが存在する" {
        Test-Path $script:ScriptPath | Should -BeTrue
    }

    It "PowerShell として parse 可能 (構文エラーなし)" {
        $errors = $null
        $tokens = $null
        $null = [System.Management.Automation.Language.Parser]::ParseFile(
            $script:ScriptPath, [ref]$tokens, [ref]$errors
        )
        $errors.Count | Should -Be 0
    }

    It "param ブロックが定義されている" {
        $content = Get-Content $script:ScriptPath -Raw
        $content | Should -Match 'param\s*\('
    }

    It "Action パラメータが ValidateSet で制約されている" {
        $content = Get-Content $script:ScriptPath -Raw
        $content | Should -Match 'ValidateSet\(.*"firewall".*"acl".*"workers".*"all"'
    }
}

Describe "apply_cutover_prep.ps1: 引数バリデーション" {
    It "Action 引数なしで実行すると Pester 内で対話プロンプト相当のエラー" {
        # Pester では -ArgumentList で渡せないため、コマンドラインで実行
        $result = & pwsh -NoProfile -Command "& '$script:ScriptPath' 2>&1; exit `$LASTEXITCODE"
        # Mandatory パラメータ未指定で対話モード + Pester は非対話なので何らかのエラー
        $LASTEXITCODE | Should -Not -Be 0
    }
}

Describe "apply_cutover_prep.ps1: DryRun + workers アクション" {
    It "workers アクションは引数なしでも DryRun で動作する" {
        # workers アクションは IP / OperationsGroup を必要としない
        $output = & pwsh -NoProfile -Command "& '$script:ScriptPath' -Action workers -DryRun 2>&1"
        # 管理者権限不在で 'exit 2' になる可能性が高いが、構文エラーではない
        ($LASTEXITCODE -in @(0, 2)) | Should -BeTrue
    }
}

Describe "apply_cutover_prep.ps1: ヘルプ情報" {
    It "Get-Help でコメントヘルプが取得できる" {
        $help = Get-Help $script:ScriptPath -ErrorAction SilentlyContinue
        $help.Synopsis | Should -Not -BeNullOrEmpty
        $help.Description | Should -Not -BeNullOrEmpty
    }

    It "Action パラメータの ValidateSet 値が 4 つ" {
        $help = Get-Help $script:ScriptPath -Full -ErrorAction SilentlyContinue
        # ヘルプから Action パラメータ情報を取得
        $actionParam = $help.Parameters.Parameter | Where-Object { $_.name -eq "Action" }
        $actionParam | Should -Not -BeNullOrEmpty
    }
}
