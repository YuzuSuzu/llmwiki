$paths = @(
    'C:\work\llmwiki\src\feature_locator\acl',
    'C:\work\llmwiki\src\feature_locator\application\acl_service.py',
    'C:\work\llmwiki\src\feature_locator\domain\models\acl.py',
    'C:\work\llmwiki\src\feature_locator\domain\ports\acl_provider.py',
    'C:\work\llmwiki\src\feature_locator\infrastructure\acl',
    'C:\work\llmwiki\src\feature_locator\infrastructure\cache',
    'C:\work\llmwiki\src\feature_locator\scanner\acl_sync.py',
    'C:\work\llmwiki\src\feature_locator\db\raw\acl_repo.py',
    'C:\work\llmwiki\tests\unit\acl',
    'C:\work\llmwiki\tests\integration\test_acl_e2e.py'
)
$files = Get-ChildItem -Path $paths -File -Recurse | Where-Object { $_.Extension -eq '.py' -and $_.Name -notlike '*pyc' }
$total = 0
foreach ($f in $files) {
    $lines = (Get-Content $f.FullName).Count
    $total += $lines
    Write-Host ("{0,5} {1}" -f $lines, $f.FullName)
}
Write-Host '---'
Write-Host ("FILES: {0}  TOTAL LINES: {1}" -f $files.Count, $total)
