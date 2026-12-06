$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$outputDir = Join-Path $root "diagnostics"
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = Join-Path $outputDir "diagnostics-$stamp.txt"

Set-Location $root
"Thony Controller Fix diagnostics - $stamp" | Out-File -Encoding utf8 $file
"Repository: $root" | Out-File -Append -Encoding utf8 $file
"" | Out-File -Append -Encoding utf8 $file

"== Python ==" | Out-File -Append -Encoding utf8 $file
if (Test-Path $python) {
    & $python --version 2>&1 | Out-File -Append -Encoding utf8 $file
    & $python -m pip list 2>&1 | Select-String -Pattern "pyside6|vgamepad|pyusb|libusb|pytest|ruff|mypy" |
        Out-File -Append -Encoding utf8 $file
} else {
    "Virtual environment missing" | Out-File -Append -Encoding utf8 $file
}
"" | Out-File -Append -Encoding utf8 $file

"== Microsoft USB devices ==" | Out-File -Append -Encoding utf8 $file
Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object { $_.InstanceId -match "VID_045E" } |
    Select-Object Status, Class, FriendlyName, InstanceId |
    Format-Table -AutoSize |
    Out-File -Append -Encoding utf8 $file
"" | Out-File -Append -Encoding utf8 $file

"== ViGEmBus ==" | Out-File -Append -Encoding utf8 $file
Get-Service -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match "ViGEm" } |
    Format-Table -AutoSize |
    Out-File -Append -Encoding utf8 $file
"" | Out-File -Append -Encoding utf8 $file

if (Test-Path $python) {
    "== controller_fix devices ==" | Out-File -Append -Encoding utf8 $file
    & $python -m controller_fix devices 2>&1 | Out-File -Append -Encoding utf8 $file
    "" | Out-File -Append -Encoding utf8 $file
    "== controller_fix hardware ==" | Out-File -Append -Encoding utf8 $file
    & $python -m controller_fix hardware 2>&1 | Out-File -Append -Encoding utf8 $file
}

Write-Host "Diagnostics written to $file"
