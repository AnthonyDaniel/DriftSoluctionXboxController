param(
    [switch]$Hardware
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run .\scripts\setup.ps1 first."
}

Set-Location $root

Write-Host "== ruff =="
& $python -m ruff check .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== mypy =="
& $python -m mypy
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== pytest =="
if ($Hardware) {
    & $python -m pytest -q
} else {
    & $python -m pytest -q -m "not hardware"
}
exit $LASTEXITCODE
