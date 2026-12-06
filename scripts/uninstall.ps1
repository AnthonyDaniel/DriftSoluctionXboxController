$ErrorActionPreference = "Continue"
$installDir = Join-Path $env:LOCALAPPDATA "Programs\ThonyControllerFix"
$installedExe = Join-Path $installDir "ThonyControllerFix.exe"
$taskName = "ThonyControllerFix"
$watchdogName = "ThonyControllerFixWatchdog"
$hidCli = "C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"
$stateFile = Join-Path $env:LOCALAPPDATA "ThonyControllerFix\hidhide_state.json"

schtasks /End /TN $taskName 2>$null | Out-Null
schtasks /Delete /F /TN $taskName 2>$null | Out-Null
schtasks /End /TN $watchdogName 2>$null | Out-Null
schtasks /Delete /F /TN $watchdogName 2>$null | Out-Null

Get-Process ThonyControllerFix -ErrorAction SilentlyContinue | Stop-Process -Force

if (Test-Path $hidCli) {
    & $hidCli --cloak-off 2>$null | Out-Null
    if (Test-Path $stateFile) {
        $state = Get-Content $stateFile -Raw | ConvertFrom-Json
        foreach ($path in $state.paths) { & $hidCli --dev-unhide $path 2>$null | Out-Null }
    }
    if (Test-Path $installedExe) { & $hidCli --app-unreg $installedExe 2>$null | Out-Null }
}
Remove-Item -Path $stateFile -Force -ErrorAction SilentlyContinue

$startMenu = [Environment]::GetFolderPath("StartMenu")
Remove-Item -Path (Join-Path $startMenu "Programs\Thony Controller Fix.lnk") -Force -ErrorAction SilentlyContinue
Remove-Item -Path $installDir -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "Uninstalled. HidHide itself is shared and was left installed."
Write-Host "To remove it, use Apps > Installed apps > Nefarius HidHide."
