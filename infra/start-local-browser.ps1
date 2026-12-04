param([switch]$Once, [switch]$NoPause, [switch]$Background, [string]$Api = 'http://127.0.0.1:8080/api')
$ErrorActionPreference = 'Stop'
$taskFailed = $false
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRoot 'backend\.venv\Scripts\python.exe'
try {
    if ($Background) {
        $taskSupervisor = Join-Path $PSScriptRoot 'local-browser-supervisor.ps1'
        Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+$taskSupervisor+'"'),'-Api',('"'+$Api+'"')) -WorkingDirectory $taskRoot -WindowStyle Hidden
        Write-Output 'Браузерный помощник запущен в фоне. Логи: .tools/browser-helper-logs.'
        return
    }
    if (-not (Test-Path -LiteralPath $taskPython)) {
        throw 'Нужен Python проекта: backend\.venv. См. docs/BROWSER_COLLECTION.md.'
    }
    $taskScript = Join-Path $PSScriptRoot 'local_browser_worker.py'
    if ($Once) { & $taskPython $taskScript --api $Api --once }
    else { & $taskPython $taskScript --api $Api }
    if ($LASTEXITCODE -ne 0) { throw "Локальный сборщик завершился с кодом $LASTEXITCODE" }
} catch { $taskFailed = $true; Write-Host $_ -ForegroundColor Red }
finally {
    if (-not $Background -and -not $Once -and -not $NoPause) { Read-Host 'Нажмите Enter, чтобы закрыть окно' }
}
if ($taskFailed) { exit 1 }
