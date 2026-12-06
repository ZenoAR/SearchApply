# One-command setup on Windows: venv + deps, daily 6am Task Scheduler job.
#
#   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1              # set up / refresh
#   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1 -Uninstall   # remove the job
#
# The job runs while you're logged in (no password stored). If the PC is asleep
# at 6am it wakes it; if it was off, the run happens as soon as you log in.
param([switch]$Uninstall, [string]$Time = "6:00AM")

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$TaskName = "SearchApply daily job search"

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed the '$TaskName' task."
    return
}

# 1. Python environment
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
    $py = Get-Command py, python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' } | Select-Object -First 1
    if (-not $py) { throw "Python not found. Install it: winget install Python.Python.3.12" }
    & $py.Source -m venv "$Root\.venv"
}
& "$Root\.venv\Scripts\python.exe" -m pip install -q -r "$Root\requirements.txt"

# 2. Scheduled task (pythonw = no console window pops up)
$action = New-ScheduledTaskAction -Execute "$Root\.venv\Scripts\pythonw.exe" `
    -Argument "`"$Root\pipeline.py`" --allow-weekends" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -RunOnlyIfNetworkAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Searches job boards, scores matches, writes the daily digest. Never submits applications." -Force | Out-Null

Write-Host ""
Write-Host "Done. '$TaskName' runs daily at $Time."
Write-Host "  Test it now:    Start-ScheduledTask -TaskName '$TaskName'   (then check pipeline.log)"
Write-Host "  Remove it:      .\setup_windows.ps1 -Uninstall"
