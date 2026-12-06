$ErrorActionPreference = "Stop"
$installDir = Join-Path $env:LOCALAPPDATA "Programs\ThonyControllerFix"
$exe = Join-Path $installDir "ThonyControllerFix.exe"
if (-not (Test-Path $exe)) { throw "Application is not installed. Run .\scripts\install.ps1 first." }
schtasks /Create /F /SC ONLOGON /TN "ThonyControllerFix" /TR ('"' + $exe + '" --background') | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not enable startup." }
Write-Host "Startup enabled for $exe"
