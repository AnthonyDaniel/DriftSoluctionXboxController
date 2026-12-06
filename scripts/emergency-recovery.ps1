$ErrorActionPreference = "Continue"
$taskName = "ThonyControllerFix"
$stateFile = Join-Path $env:LOCALAPPDATA "ThonyControllerFix\hidhide_state.json"
$hidCli = "C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"

schtasks /End /TN $taskName 2>$null | Out-Null
Get-Process ThonyControllerFix -ErrorAction SilentlyContinue | Stop-Process -Force

if (Test-Path $hidCli) {
    & $hidCli --cloak-off 2>$null | Out-Null
    if (Test-Path $stateFile) {
        $state = Get-Content $stateFile -Raw | ConvertFrom-Json
        foreach ($path in $state.paths) { & $hidCli --dev-unhide $path 2>$null | Out-Null }
    }
}
Remove-Item -Path $stateFile -Force -ErrorAction SilentlyContinue

Write-Host "Recovery complete: the application is stopped and the physical controller is accessible."
Write-Host "The logon task remains configured; run .\scripts\disable-startup.ps1 to remove it."
try {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show(
        "Thony Controller Fix is stopped.`nThe physical controller is accessible again and HidHide is off.",
        "Thony Controller Fix",
        "OK",
        "Information"
    ) | Out-Null
} catch {
    # No desktop session; the console message above is enough.
}
