$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root "dist\ThonyControllerFix"
$distExe = Join-Path $dist "ThonyControllerFix.exe"
$installDir = Join-Path $env:LOCALAPPDATA "Programs\ThonyControllerFix"
$installedExe = Join-Path $installDir "ThonyControllerFix.exe"
$taskName = "ThonyControllerFix"
$watchdogName = "ThonyControllerFixWatchdog"

if (-not (Test-Path $distExe)) {
    throw "Build not found. Run .\scripts\build.ps1 first."
}

Write-Host "Installing to $installDir ..."
New-Item -ItemType Directory -Force -Path $installDir | Out-Null
Copy-Item -Path (Join-Path $dist "*") -Destination $installDir -Recurse -Force

# Per-user logon task. No administrator rights are required for this task.
$taskCommand = '"' + $installedExe + '" --background'
schtasks /Create /F /RL LIMITED /SC ONLOGON /TN $taskName /TR $taskCommand | Out-Null
if ($LASTEXITCODE -ne 0) {
    # Fallback for systems that deny task creation even to the user: a per-user
    # Startup shortcut is equivalent for login autostart.
    $startupFolder = [Environment]::GetFolderPath("Startup")
    $fallback = Join-Path $startupFolder "Thony Controller Fix.lnk"
    $shellFallback = New-Object -ComObject WScript.Shell
    $link = $shellFallback.CreateShortcut($fallback)
    $link.TargetPath = $installedExe
    $link.Arguments = "--background"
    $link.WorkingDirectory = $installDir
    $link.Save()
    Write-Host "Task Scheduler denied; installed a Startup folder shortcut instead."
}

# Independent watchdog: if the app dies while a HidHide state file exists, the
# watchdog unhides the physical controller even though the app cannot.
$watchdog = Join-Path $PSScriptRoot "watchdog.ps1"
$watchdogCommand = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $watchdog + '"'
schtasks /Create /F /RL LIMITED /SC MINUTE /MO 1 /TN $watchdogName /TR $watchdogCommand | Out-Null

# Start Menu shortcut.
$startMenu = [Environment]::GetFolderPath("StartMenu")
$shortcutPath = Join-Path $startMenu "Programs\Thony Controller Fix.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $installedExe
$shortcut.Arguments = "--background"
$shortcut.WorkingDirectory = $installDir
$shortcut.Description = "Thony Controller Fix"
$shortcut.Save()

# HidHide: use the installed driver, or install the bundled signed package.
$hidCli = "C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"
if (-not (Test-Path $hidCli)) {
    $hidInstaller = Join-Path $root "installer\HidHide_1.5.230_x64.exe"
    if (Test-Path $hidInstaller) {
        Write-Host "Installing the signed HidHide driver (UAC prompt)..."
        Start-Process -FilePath $hidInstaller -ArgumentList "/quiet", "/norestart" -Verb RunAs -Wait
        Start-Sleep -Seconds 2
    }
}
if (Test-Path $hidCli) {
    & $hidCli --app-reg $installedExe | Out-Null
    Write-Host "HidHide whitelist updated for the installed application."
} else {
    Write-Host "HidHide is not installed; XInput duplicate handling uses controller order only."
}

schtasks /Run /TN $taskName 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Start-Process -FilePath $installedExe -ArgumentList "--background" -WorkingDirectory $installDir
}
Write-Host "Installed. The application starts at logon and runs in the system tray."
Write-Host "Task: $taskName | Watchdog: $watchdogName | Logs: $env:LOCALAPPDATA\ThonyControllerFix\logs"
