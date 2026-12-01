# Personal PC only. Installs the pinned research dependencies and runs offline tests.
# No API keys, scheduled tasks, brokerage calls or orders.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path '.venv\Scripts\python.exe')) {
        & py -3.13 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 setup failed.' }
    }
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    & $python -m unittest discover -q
    if ($LASTEXITCODE -ne 0) { throw 'Offline tests failed. Do not continue.' }
    Write-Host 'Offline setup checks passed. No brokerage orders or provider calls were made by tests.' -ForegroundColor Green
} finally { Pop-Location }
