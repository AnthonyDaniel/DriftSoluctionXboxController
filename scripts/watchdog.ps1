$ErrorActionPreference = "Continue"
$stateFile = Join-Path $env:LOCALAPPDATA "ThonyControllerFix\hidhide_state.json"
if (-not (Test-Path $stateFile)) { exit 0 }
if (Get-Process ThonyControllerFix -ErrorAction SilentlyContinue) { exit 0 }

$hidCli = "C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"
if (Test-Path $hidCli) {
    & $hidCli --cloak-off 2>$null | Out-Null
    $state = Get-Content $stateFile -Raw | ConvertFrom-Json
    foreach ($path in $state.paths) { & $hidCli --dev-unhide $path 2>$null | Out-Null }
}
Remove-Item -Path $stateFile -Force -ErrorAction SilentlyContinue
