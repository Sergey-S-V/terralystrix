param([string]$Api = 'http://127.0.0.1:8080/api')
$ErrorActionPreference = 'Stop'
$taskUri = [Uri]$Api
if ($taskUri.Scheme -ne 'http' -or $taskUri.Host -notin @('localhost','127.0.0.1') -or $taskUri.AbsolutePath.TrimEnd('/') -ne '/api') { throw 'Нужен локальный адрес API Bestplaces.' }
$taskRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$taskKeyBytes = [Text.Encoding]::UTF8.GetBytes($taskRoot.ToLowerInvariant()+':'+$taskUri.Port)
$taskHash = [Security.Cryptography.SHA256]::Create()
try { $taskId = ([BitConverter]::ToString($taskHash.ComputeHash($taskKeyBytes))).Replace('-','').Substring(0,16) } finally { $taskHash.Dispose() }
$taskMutex = New-Object Threading.Mutex($false, ('Local\BestplacesBrowser_'+$taskId))
if (-not $taskMutex.WaitOne(0)) { exit 0 }
try {
    $taskPython = Join-Path $taskRoot 'backend\.venv\Scripts\python.exe'
    $taskWorker = Join-Path $PSScriptRoot 'local_browser_worker.py'
    $taskLogs = Join-Path $taskRoot '.tools\browser-helper-logs'
    New-Item -ItemType Directory -Path $taskLogs -Force | Out-Null
    $env:PYTHONUTF8 = '1'
    $taskData = Join-Path $taskRoot 'data'
    $taskEnvFile = Join-Path $taskRoot '.env'
    if (Test-Path -LiteralPath $taskEnvFile) {
        $taskLine = Get-Content -LiteralPath $taskEnvFile | Where-Object { $_ -match '^DATA_PATH=' } | Select-Object -Last 1
        if ($taskLine) { $taskData = ($taskLine -split '=',2)[1].Trim('"', "'") }
    }
    $env:DATA_DIR = $taskData
    while ($true) {
        try {
            $taskHealth = Invoke-RestMethod ($Api.TrimEnd('/')+'/health') -TimeoutSec 5
            if ($taskHealth.status -ne 'ok') { Start-Sleep 15; continue }
            if (-not (Test-Path -LiteralPath $taskPython)) { throw 'Не найден Python проекта backend/.venv.' }
            $taskStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            $taskChild = Start-Process -FilePath $taskPython -ArgumentList @('-u',('"'+$taskWorker+'"'),'--api',('"'+$Api+'"')) -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs ($taskStamp+'.out.log')) -RedirectStandardError (Join-Path $taskLogs ($taskStamp+'.err.log')) -PassThru
            $taskChild.WaitForExit()
        } catch {
            Add-Content -LiteralPath (Join-Path $taskLogs 'supervisor.log') -Value ((Get-Date -Format o)+' '+$_.Exception.Message) -Encoding UTF8
        }
        Start-Sleep 30
    }
} finally { $taskMutex.ReleaseMutex();$taskMutex.Dispose() }
