param(
    [switch]$OpenBrowser,
    [string]$RunName
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$baseUrl = 'http://127.0.0.1:18765'
$serviceName = 'openra-llm-monitor'

function Test-MonitorHealth {
    try {
        $health = Invoke-RestMethod -Uri ($baseUrl + '/api/health') -TimeoutSec 1 -ErrorAction Stop
        return ($health.ok -is [bool] -and $health.ok -and $health.service -ceq $serviceName)
    }
    catch { return $false }
}

function Test-MonitorPort {
    $connection = [Net.Sockets.TcpClient]::new()
    try {
        $pending = $connection.BeginConnect('127.0.0.1', 18765, $null, $null)
        if (-not $pending.AsyncWaitHandle.WaitOne(400)) { return $false }
        $connection.EndConnect($pending)
        return $true
    }
    catch { return $false }
    finally { $connection.Dispose() }
}

$reused = Test-MonitorHealth
$monitorProcess = $null
if (-not $reused) {
    if (Test-MonitorPort) {
        throw 'Port 18765 is occupied by another or unresponsive service. No process was stopped.'
    }
    $serverScript = Join-Path $PSScriptRoot 'monitor-server.mjs'
    if (-not (Test-Path -LiteralPath $serverScript -PathType Leaf)) {
        throw 'The monitor server is missing. Restore tools/llm-live/monitor-server.mjs first.'
    }
    $nodeExecutable = (Get-Command node -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $logDirectory = Join-Path $repoRoot 'Support/llm-live/monitor'
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    $logPrefix = Join-Path $logDirectory ('monitor-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ'))
    $savedKey = [Environment]::GetEnvironmentVariable('OLLAMA_API_KEY', 'Process')
    try {
        # The read-only monitor must not inherit the model provider credential.
        [Environment]::SetEnvironmentVariable('OLLAMA_API_KEY', $null, 'Process')
        $monitorProcess = Start-Process -FilePath $nodeExecutable -ArgumentList ('"' + $serverScript + '"') `
            -WorkingDirectory $repoRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput ($logPrefix + '.stdout.log') -RedirectStandardError ($logPrefix + '.stderr.log')
    }
    finally { [Environment]::SetEnvironmentVariable('OLLAMA_API_KEY', $savedKey, 'Process') }

    $deadline = [DateTime]::UtcNow.AddSeconds(12)
    $healthy = $false
    do {
        $healthy = Test-MonitorHealth
        if ($healthy -or $monitorProcess.HasExited) { break }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $healthy) {
        throw ('The monitor did not become ready. Inspect ' + $logPrefix + '.stderr.log')
    }
    $processMetadata = [ordered]@{
        process_id = $monitorProcess.Id
        service = $serviceName
        started_utc = [DateTime]::UtcNow.ToString('o')
        url = $baseUrl + '/'
        stdout = $logPrefix + '.stdout.log'
        stderr = $logPrefix + '.stderr.log'
    }
    $processMetadata | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $logDirectory 'process.json') -Encoding UTF8
}

$monitorUrl = $baseUrl + '/'
if ($RunName) { $monitorUrl += '?run=' + [Uri]::EscapeDataString($RunName) }
if ($OpenBrowser) {
    $browserKey = [Environment]::GetEnvironmentVariable('OLLAMA_API_KEY', 'Process')
    try {
        [Environment]::SetEnvironmentVariable('OLLAMA_API_KEY', $null, 'Process')
        Start-Process -FilePath $monitorUrl | Out-Null
    }
    finally { [Environment]::SetEnvironmentVariable('OLLAMA_API_KEY', $browserKey, 'Process') }
}
[pscustomobject]@{
    url = $monitorUrl
    service = $serviceName
    reused = $reused
    process_id = $(if ($monitorProcess) { $monitorProcess.Id } else { $null })
}
