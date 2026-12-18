# Daily internship search. Schedule it with Windows Task Scheduler (see README).
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot
$python = "$env:USERPROFILE\.venvs\ihunter\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path "$PSScriptRoot\output" | Out-Null
& $python run.py search *>> "$PSScriptRoot\output\daily.log"
