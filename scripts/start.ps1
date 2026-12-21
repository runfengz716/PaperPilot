$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$triageRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $triageRoot
try {
    & (Join-Path $triageRoot '.venv\Scripts\python.exe') -X utf8 -m paper_triage.cli menu
    if ($LASTEXITCODE -ne 0) { Read-Host '程序异常结束，按回车关闭' }
} catch {
    Write-Host $_.Exception.Message
    Read-Host '按回车关闭'
}