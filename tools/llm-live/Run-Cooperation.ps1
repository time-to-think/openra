param(
    [ValidateRange(30, 7200)][int]$Seconds = 300,
    [ValidateRange(1, 120)][int]$Interval = 12,
    [string]$RunDirectory,
    [ValidateSet('single', 'multi')][string]$Mode = 'multi',
    [ValidateRange(0, 1000000)][int]$MaxTick = 0,
    [ValidateRange(0, 10000)][int]$DecisionTicks = 0,
    [Nullable[int]]$Seed,
    [switch]$Comparison,
    [switch]$SkipWarmup,
    [switch]$KeepGameOpen,
    [switch]$ShowGame,
    [switch]$ShowMonitor
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $RunDirectory) {
    $RunDirectory = Join-Path $repoRoot ('Support/llm-live/runs/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
}
$RunDirectory = [IO.Path]::GetFullPath($RunDirectory)
New-Item -ItemType Directory -Path $RunDirectory -Force | Out-Null
if ($ShowMonitor) {
    $runName = (Get-Item -LiteralPath $RunDirectory).Name
    $monitor = & (Join-Path $PSScriptRoot 'Start-Monitor.ps1') -OpenBrowser -RunName $runName
    Write-Output ('Monitor: ' + $monitor.url)
}
$previousKey = $env:OLLAMA_API_KEY
$previousShutdown = $env:OPENRA_LLM_ALLOW_SHUTDOWN
$previousLocalUrl = $env:OLLAMA_LOCAL_URL
$previousCloudUrl = $env:OLLAMA_CLOUD_URL
$previousNoCloud = $env:OLLAMA_NO_CLOUD
$gameProcess = $null
try {
    Push-Location $repoRoot
    try {
        $env:OLLAMA_API_KEY = $null
        $env:OLLAMA_CLOUD_URL = $null
        $env:OLLAMA_NO_CLOUD = '1'
        $localServer = & (Join-Path $PSScriptRoot 'Start-Local-Ollama.ps1')
        $env:OLLAMA_LOCAL_URL = $localServer.url
        Write-Output ('Local model server: ' + $localServer.url + ' (PID ' + $localServer.process_id + ')')
        if (-not $SkipWarmup) {
            & node (Join-Path $PSScriptRoot 'warmup.mjs') --dir $RunDirectory --mode $Mode
            if ($LASTEXITCODE -ne 0) { throw 'Model warmup failed; no game was started.' }
        }
        $env:OPENRA_LLM_ALLOW_SHUTDOWN = if ($KeepGameOpen) { $null } else { '1' }
        $launchOptions = @{ BridgeDirectory = $RunDirectory; RunDirectory = $RunDirectory; ShowGame = $ShowGame }
        if ($null -ne $Seed) { $launchOptions.Seed = $Seed }
        $metadata = & (Join-Path $PSScriptRoot 'Launch-Demo.ps1') @launchOptions
        $gameProcess = Get-Process -Id $metadata.game_pid
        Write-Output ('Live game PID: ' + $metadata.game_pid)
        Write-Output ('Evidence: ' + $RunDirectory)
        $controllerArguments = @('--dir', $RunDirectory, '--seconds', $Seconds, '--interval', $Interval, '--mode', $Mode, '--max-tick', $MaxTick, '--decision-ticks', $DecisionTicks)
        if ($null -ne $Seed) { $controllerArguments += @('--seed', $Seed) }
        & node (Join-Path $PSScriptRoot 'coordinator.mjs') @controllerArguments 1> (Join-Path $RunDirectory 'controller.stdout.log') 2> (Join-Path $RunDirectory 'controller.stderr.log')
        $controllerExit = $LASTEXITCODE
    }
    finally {
        if ($gameProcess -and -not $KeepGameOpen -and -not $gameProcess.HasExited) {
            try {
                $playerDirectory = Join-Path $RunDirectory 'Llm'
                $state = Get-Content -LiteralPath (Join-Path $playerDirectory 'state.json') -Raw | ConvertFrom-Json
                $request = @{ version = 1; session_id = $state.session_id; operation = 'exit' } | ConvertTo-Json -Compress
                $pending = Join-Path $playerDirectory 'shutdown.pending.json'
                [IO.File]::WriteAllText($pending, $request, [Text.UTF8Encoding]::new($false))
                Move-Item -LiteralPath $pending -Destination (Join-Path $playerDirectory 'shutdown.json') -Force
            }
            catch { Write-Warning ('Could not request graceful game shutdown: ' + $_.Exception.Message) }
            if (-not $gameProcess.WaitForExit(15000)) {
                $gameProcess.CloseMainWindow() | Out-Null
                if (-not $gameProcess.WaitForExit(5000)) {
                    Stop-Process -Id $gameProcess.Id
                    Write-Warning 'Game required forced termination; its replay may be incomplete.'
                }
            }
        }
        Pop-Location
    }
    # The normal run verifies finalized evidence after the game has closed.
    # With KeepGameOpen, verification is a snapshot of the still-running game.
    if ($Mode -eq 'single' -or $Comparison) {
        & node (Join-Path $PSScriptRoot 'benchmark.mjs') inspect $RunDirectory 1> (Join-Path $RunDirectory 'execution-verification.json')
    }
    else { & node (Join-Path $PSScriptRoot 'verify.mjs') $RunDirectory }
    $verificationExit = $LASTEXITCODE
    if ($controllerExit -ne 0 -or $verificationExit -ne 0) {
        throw 'The run did not meet all live cooperation evidence checks. Inspect the recorded logs.'
    }
}
finally {
    $env:OLLAMA_API_KEY = $previousKey
    $env:OLLAMA_LOCAL_URL = $previousLocalUrl
    $env:OLLAMA_CLOUD_URL = $previousCloudUrl
    $env:OLLAMA_NO_CLOUD = $previousNoCloud
    $env:OPENRA_LLM_ALLOW_SHUTDOWN = $previousShutdown
}
