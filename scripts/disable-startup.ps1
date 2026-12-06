$ErrorActionPreference = "Continue"
schtasks /Delete /F /TN "ThonyControllerFix" 2>$null | Out-Null
Write-Host "Startup disabled (the task was removed)."
