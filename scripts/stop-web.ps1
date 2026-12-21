$ErrorActionPreference = 'Stop'
$triageRoot = Split-Path $PSScriptRoot -Parent
$pidFile = Join-Path $triageRoot '.local\web.pid'
if (-not (Test-Path -LiteralPath $pidFile)) { exit 0 }
$launcherId = [int](Get-Content -LiteralPath $pidFile)
$launcher = Get-CimInstance Win32_Process -Filter "ProcessId=$launcherId"
if (-not $launcher) { exit 0 }
if ($launcher.ExecutablePath -ne (Join-Path $triageRoot '.venv\Scripts\python.exe') -or $launcher.CommandLine -notmatch 'paper_triage\.webapp') { throw 'Unexpected process. No service stopped.' }
$url = 'http://127.0.0.1:8765/api/'
if ((Invoke-RestMethod -Uri ($url+'health') -TimeoutSec 3).service -ne 'paper-triage-react') { throw 'Unexpected service.' }
if ((Invoke-RestMethod -Uri ($url+'state') -TimeoutSec 5).job.running) { throw 'Please wait for the active task to finish.' }
if ((Invoke-RestMethod -Uri ($url+'health') -TimeoutSec 3).studio -and (Invoke-RestMethod -Uri ($url+'research') -TimeoutSec 5).active) { throw 'Please wait for the active research to finish.' }
$workers = Get-CimInstance Win32_Process -Filter "ParentProcessId=$launcherId" | Where-Object { $_.CommandLine -match 'paper_triage\.webapp' }
if ($workers) {
    foreach ($worker in $workers) { Stop-Process -Id $worker.ProcessId -ErrorAction Stop }
} else {
    Stop-Process -Id $launcherId -ErrorAction Stop
}
Remove-Item -LiteralPath $pidFile
