$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run .\scripts\setup.ps1 first."
}

Set-Location $root

Write-Host "== tests =="
& $python -m pytest -q -m "not hardware"
if ($LASTEXITCODE -ne 0) { throw "Tests failed; refusing to build." }

Write-Host "== pyinstaller =="
& $python -m pip install --upgrade pyinstaller
& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --windowed `
    --name ThonyControllerFix `
    --paths src `
    --collect-all vgamepad `
    scripts\entrypoint.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$zip = Join-Path $root "dist\ThonyControllerFix-windows-x64.zip"
$attempt = 0
while ($true) {
    try {
        Compress-Archive -Path (Join-Path $root "dist\ThonyControllerFix\*") `
            -DestinationPath $zip -Force -ErrorAction Stop
        break
    } catch {
        # Antivirus can briefly lock base_library.zip right after linking.
        $attempt++
        if ($attempt -ge 3) { throw }
        Start-Sleep -Seconds 2
    }
}
Write-Host ""
Write-Host "Build complete:"
Write-Host "  dist\ThonyControllerFix\"
Write-Host "  $zip"
Write-Host "Drivers are not installed by this script."
