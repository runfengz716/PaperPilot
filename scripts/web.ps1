param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$triageRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $triageRoot
$triageUrl = 'http://127.0.0.1:8765/'
function Test-PaperPilot {
    try {
        $result = Invoke-RestMethod -Uri ($triageUrl + 'api/health') -TimeoutSec 2
        return $result.service -eq 'paper-triage-react'
    } catch { return $false }
}
if (-not (Test-PaperPilot)) {
    $logFolder = Join-Path $triageRoot '.local'
    [System.IO.Directory]::CreateDirectory($logFolder) | Out-Null
    $service = Start-Process -FilePath (Join-Path $triageRoot '.venv\Scripts\python.exe') -ArgumentList '-X','utf8','-u','-m','paper_triage.webapp' -WindowStyle Hidden -WorkingDirectory $triageRoot -PassThru -RedirectStandardOutput (Join-Path $logFolder 'web.log') -RedirectStandardError (Join-Path $logFolder 'web-error.log')
    $service.Id | Set-Content (Join-Path $logFolder 'web.pid')
    for ($attempt = 0; $attempt -lt 12; $attempt++) {
        if (Test-PaperPilot) { break }
        if ($service.HasExited) { throw 'PaperPilot failed to start. Check .local\web-error.log' }
        Start-Sleep -Milliseconds 500
    }
}
if (-not (Test-PaperPilot)) { throw 'PaperPilot is not available on port 8765.' }
if (-not $NoBrowser) { Start-Process -FilePath $triageUrl }
