# Runs the daily internship search once per day without Windows Task Scheduler.
# Started hidden at logon (Startup folder). Every 30 minutes it checks: if it is
# 08:00 or later and today's run has not happened yet, it runs run_daily.ps1.
$ErrorActionPreference = "Continue"
$root  = $PSScriptRoot
$stamp = Join-Path $root "output\last_daily_run.txt"
$lock  = Join-Path $root "output\daily_loop.lock"
New-Item -ItemType Directory -Force -Path (Join-Path $root "output") | Out-Null

# One loop per user session: exit if another copy is already running.
try { $fs = [System.IO.File]::Open($lock, 'OpenOrCreate', 'ReadWrite', 'None') } catch { exit }

while ($true) {
    $today = (Get-Date).ToString("yyyy-MM-dd")
    $last  = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { "" }
    if ($last -ne $today -and (Get-Date).Hour -ge 8) {
        Set-Content -Path $stamp -Value $today -Encoding ascii
        & (Join-Path $root "run_daily.ps1")
    }
    Start-Sleep -Seconds 1800
}
