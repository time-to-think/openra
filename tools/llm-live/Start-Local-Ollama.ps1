param([string]$OllamaPath)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$baseUrl = 'http://127.0.0.1:11435'
$serviceName = 'openra-local-ollama'
$logDirectory = Join-Path $repoRoot 'Support/llm-live/local-ollama'
$metadataPath = Join-Path $logDirectory 'process.json'
if (-not $OllamaPath) {
    $installed = Join-Path $env:LOCALAPPDATA 'Programs/Ollama/ollama.exe'
    if (Test-Path -LiteralPath $installed -PathType Leaf) { $OllamaPath = $installed }
    else { $OllamaPath = (Get-Command ollama -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
}
$OllamaPath = (Resolve-Path -LiteralPath $OllamaPath).Path
$modelDirectory = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { Join-Path $env:USERPROFILE '.ollama/models' }
$settings = [ordered]@{
    OLLAMA_HOST = $baseUrl
    OLLAMA_NO_CLOUD = '1'
    OLLAMA_MAX_LOADED_MODELS = '4'
    OLLAMA_NUM_PARALLEL = '1'
    OLLAMA_CONTEXT_LENGTH = '4096'
    OLLAMA_FLASH_ATTENTION = '1'
    OLLAMA_KV_CACHE_TYPE = 'q8_0'
    OLLAMA_NOPRUNE = '1'
    OLLAMA_MODELS = [IO.Path]::GetFullPath($modelDirectory)
}

function Get-LocalListener {
    @(Get-NetTCPConnection -LocalPort 11435 -State Listen -ErrorAction SilentlyContinue)
}

function Get-ServerVersion {
    try {
        $result = Invoke-RestMethod -Uri ($baseUrl + '/api/version') -TimeoutSec 2 -ErrorAction Stop
        if ($result.version -is [string] -and $result.version -match '^\d+\.\d+\.\d+') { return $result.version }
    }
    catch { }
    return $null
}

function Assert-OwnedServer($record) {
    if ($record.service -cne $serviceName -or $record.url -cne $baseUrl -or $record.executable -ine $OllamaPath -or
        $record.api_key_absent -ne $true) { throw 'The dedicated Ollama ownership record does not match this launcher.' }
    foreach ($entry in $settings.GetEnumerator()) {
        if ($record.settings.($entry.Key) -cne $entry.Value) { throw ('Dedicated Ollama setting differs: ' + $entry.Key) }
    }
    $owned = Get-Process -Id $record.process_id -ErrorAction Stop
    if ($owned.Path -ine $OllamaPath -or $owned.StartTime.ToUniversalTime().Ticks.ToString() -cne $record.start_time_ticks) {
        throw 'The recorded Ollama process identity no longer matches.'
    }
    $command = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $owned.Id)
    if ($command.ExecutablePath -ine $OllamaPath -or $command.CommandLine -notmatch '\sserve\s*$') {
        throw 'The recorded process is not the dedicated Ollama serve command.'
    }
    $listeners = @(Get-LocalListener)
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1' -or $listeners[0].OwningProcess -ne $owned.Id) {
        throw 'Port 11435 is not owned exclusively by the recorded loopback Ollama process.'
    }
    $startup = (Get-Content -LiteralPath $record.stderr -TotalCount 30) -join "`n"
    foreach ($name in @('OLLAMA_HOST', 'OLLAMA_NO_CLOUD', 'OLLAMA_MAX_LOADED_MODELS', 'OLLAMA_NUM_PARALLEL',
        'OLLAMA_CONTEXT_LENGTH', 'OLLAMA_FLASH_ATTENTION', 'OLLAMA_KV_CACHE_TYPE', 'OLLAMA_NOPRUNE')) {
        $value = if ($name -in @('OLLAMA_NO_CLOUD', 'OLLAMA_FLASH_ATTENTION', 'OLLAMA_NOPRUNE')) { 'true' } else { $settings[$name] }
        if ($startup -notmatch ('(?:^|[ \[])' + [regex]::Escape($name + ':' + $value) + '(?:[ \]]|$)')) {
            throw ('Ollama did not confirm the required startup setting ' + $name + '. Inspect ' + $record.stderr)
        }
    }
    return $owned
}

$listeners = @(Get-LocalListener)
$reused = $listeners.Count -gt 0
if ($reused) {
    if (-not (Test-Path -LiteralPath $metadataPath -PathType Leaf)) {
        throw 'Port 11435 is occupied without this launcher ownership record. No existing process was stopped.'
    }
    $record = Get-Content -LiteralPath $metadataPath -Raw | ConvertFrom-Json
    $serverProcess = Assert-OwnedServer $record
    $version = Get-ServerVersion
    if (-not $version) { throw 'The owned Ollama server is not responding on port 11435. No process was stopped.' }
}
else {
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    $logPrefix = Join-Path $logDirectory ('ollama-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ'))
    $saved = @{}
    foreach ($name in @($settings.Keys) + @('OLLAMA_API_KEY')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    try {
        foreach ($entry in $settings.GetEnumerator()) { [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process') }
        Remove-Item -LiteralPath Env:OLLAMA_API_KEY -ErrorAction SilentlyContinue
        $serverProcess = Start-Process -FilePath $OllamaPath -ArgumentList 'serve' -WorkingDirectory $repoRoot `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput ($logPrefix + '.stdout.log') `
            -RedirectStandardError ($logPrefix + '.stderr.log')
    }
    finally {
        foreach ($name in $saved.Keys) {
            if ($null -eq $saved[$name]) { Remove-Item -LiteralPath ('Env:' + $name) -ErrorAction SilentlyContinue }
            else { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
        }
    }
    $record = [pscustomobject][ordered]@{
        service = $serviceName; process_id = $serverProcess.Id; executable = $OllamaPath
        start_time_ticks = $serverProcess.StartTime.ToUniversalTime().Ticks.ToString()
        url = $baseUrl; settings = [pscustomobject]$settings; api_key_absent = $true
        stdout = $logPrefix + '.stdout.log'; stderr = $logPrefix + '.stderr.log'
    }
    $record | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $metadataPath -Encoding UTF8
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    do {
        $version = Get-ServerVersion
        if ($version -or $serverProcess.HasExited) { break }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $version) { throw ('Dedicated Ollama startup failed. Inspect ' + $record.stderr) }
    $serverProcess = Assert-OwnedServer $record
}
[pscustomobject]@{
    url = $baseUrl; process_id = $serverProcess.Id; reused = $reused; version = $version
    settings = [pscustomobject]$settings; stdout = $record.stdout; stderr = $record.stderr
}
