param(
    [ValidateSet('Start','Stop','Status','Logs')][string]$Action = 'Start',
    [switch]$NoBrowser,
    [switch]$NoBuild,
    [string]$InstanceName = '',
    [ValidateRange(0,65535)][int]$WebPort = 0
)
$ErrorActionPreference = 'Stop'
function Invoke-DockerChecked([string[]]$Arguments) {
    # Windows PowerShell 5.1 treats native stderr as ErrorRecord. Docker writes
    # routine progress there; success is determined by the process exit code.
    $ErrorActionPreference = 'Continue'
    & docker @Arguments
    if ($LASTEXITCODE -ne 0) { throw ('Docker завершился с кодом ' + $LASTEXITCODE) }
}
function Test-DockerEngine {
    $ErrorActionPreference = 'Continue'
    docker info *> $null
    return ($LASTEXITCODE -eq 0)
}
function Assert-InstanceOwner([string]$Instance, [string]$Workspace) {
    $ids = @(& docker ps -aq --filter "label=com.docker.compose.project=$Instance")
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось проверить владельца установки Docker.' }
    foreach ($id in $ids) {
        $labelJson = & docker inspect --format '{{json .Config.Labels}}' $id
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось прочитать владельца контейнера.' }
        $labels = $labelJson | ConvertFrom-Json
        $owner = [string]$labels.'com.docker.compose.project.working_dir'
        if (-not $owner -or $owner.Replace('/', '\').TrimEnd('\') -ne $Workspace.Replace('/', '\').TrimEnd('\')) {
            throw "Установка $Instance принадлежит другой папке: $owner. Запустите её оттуда. Для независимой копии укажите -InstanceName с новым именем."
        }
    }
}
$workspacePath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Push-Location -LiteralPath $workspacePath
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Установите Docker Desktop с WSL 2.' }
    if ($InstanceName -and $InstanceName -notmatch '^[a-z0-9][a-z0-9_-]{0,39}$') { throw 'Имя установки: строчные латинские буквы, цифры, дефис, до 40 символов.' }
    $envLines = if (Test-Path -LiteralPath '.env') { @(Get-Content -LiteralPath '.env') } else { @() }
    $instanceLine = $envLines | Where-Object { $_ -match '^BESTPLACES_INSTANCE_NAME=' } | Select-Object -Last 1
    $instance = if ($InstanceName) { $InstanceName } elseif ($instanceLine) { ($instanceLine -split '=',2)[1] } else { 'terralystrix' }
    if (Test-DockerEngine) { Assert-InstanceOwner -Instance $instance -Workspace $workspacePath }
    if ($Action -eq 'Start') {
        if (-not (Test-Path -LiteralPath '.env')) {
            $randomBytes = New-Object byte[] 32
            $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
            try { $generator.GetBytes($randomBytes) } finally { $generator.Dispose() }
            $password = [BitConverter]::ToString($randomBytes).Replace('-','').ToLowerInvariant()
            [System.IO.File]::WriteAllText((Join-Path $workspacePath '.env'),"POSTGRES_PASSWORD=$password`nWEB_PORT=8080`n",(New-Object System.Text.UTF8Encoding($false)))
        }
        if (-not (Test-DockerEngine)) { Invoke-DockerChecked -Arguments @('desktop','start') }
        Assert-InstanceOwner -Instance $instance -Workspace $workspacePath
        $envLines = @(Get-Content -LiteralPath '.env')
        $dataLine = $envLines | Where-Object { $_ -match '^DATA_PATH=' } | Select-Object -Last 1
        $dataPath = if ($InstanceName -and $InstanceName -ne 'terralystrix') { Join-Path $workspacePath ('data-instances/'+$instance) } elseif ($dataLine) { ($dataLine -split '=',2)[1].Trim('"', "'") } else { Join-Path $workspacePath 'data' }
        if (-not [IO.Path]::IsPathRooted($dataPath)) { $dataPath = Join-Path $workspacePath $dataPath }
        $dataPath = [IO.Path]::GetFullPath($dataPath).Replace('\','/')
        $updates = @{ BESTPLACES_WORKSPACE=$workspacePath.Replace('\','/'); BESTPLACES_INSTANCE_NAME=$instance; DATA_PATH=$dataPath }
        if (($InstanceName -and $InstanceName -ne 'terralystrix') -or -not ($envLines | Where-Object { $_ -match '^DB_VOLUME_NAME=' })) { $updates.DB_VOLUME_NAME=$instance+'_pgdata' }
        if ($WebPort) { $updates.WEB_PORT=[string]$WebPort } elseif ($InstanceName -and $InstanceName -ne 'terralystrix') {
            foreach ($candidatePort in 8082..8999) {
                $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback,$candidatePort)
                try { $listener.Start(); $updates.WEB_PORT=[string]$candidatePort; break } catch {} finally { $listener.Stop() }
            }
            if (-not $updates.ContainsKey('WEB_PORT')) { throw 'Нет свободного локального порта для отдельной установки.' }
        }
        $envLines = @($envLines | Where-Object { -not $updates.ContainsKey(($_ -split '=',2)[0]) })
        foreach ($setting in $updates.GetEnumerator()) { $envLines += $setting.Key+'='+$setting.Value }
        [IO.File]::WriteAllText((Join-Path $workspacePath '.env'),($envLines -join "`n")+"`n",(New-Object System.Text.UTF8Encoding($false)))
        if ($NoBuild) { Invoke-DockerChecked -Arguments @('compose','up','-d') } else { Invoke-DockerChecked -Arguments @('compose','up','-d','--build') }
        $portLine = Get-Content -LiteralPath '.env' | Where-Object { $_ -match '^WEB_PORT=' } | Select-Object -Last 1
        $webPort = if ($portLine) { ($portLine -split '=',2)[1] } else { '8080' }
        $address = "http://127.0.0.1:$webPort"
        $ready = $false
        for ($attempt=0; $attempt -lt 30; $attempt++) {
            try { $health=Invoke-RestMethod -Uri "$address/api/health" -TimeoutSec 3; if ($health.status -eq 'ok') { $ready=$true; break } } catch { }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'API не готов. Проверьте логи; данные не удалены.' }
        Write-Output "Bestplaces запущен: $address"
        & (Join-Path $PSScriptRoot 'start-local-browser.ps1') -Background -NoPause -Api ($address+'/api')
        if (-not $NoBrowser) { Start-Process $address }
    } elseif ($Action -eq 'Stop') {
        Invoke-DockerChecked -Arguments @('compose','stop')
    } elseif ($Action -eq 'Status') {
        Invoke-DockerChecked -Arguments @('compose','ps')
    } elseif ($Action -eq 'Logs') {
        Invoke-DockerChecked -Arguments @('compose','logs','--tail','100')

    }
} finally { Pop-Location }
