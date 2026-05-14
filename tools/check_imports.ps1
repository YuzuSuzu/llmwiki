$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
& "C:\work\llmwiki\.venv\Scripts\lint-imports.exe"
exit $LASTEXITCODE
