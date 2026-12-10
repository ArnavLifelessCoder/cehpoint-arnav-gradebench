# Build the release zip on Windows: .\scripts\make_release.ps1
# Runs the tests on the unzipped copy, prints the file list and checks for API keys (see make_release.py).
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
& $python -m scripts.make_release @args
exit $LASTEXITCODE
