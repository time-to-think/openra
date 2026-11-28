param(
    [int[]]$Seeds = @(104729, 130363, 155921),
    [ValidateRange(3000, 90000)][int]$MaxTick = 9000,
    [ValidateRange(25, 2250)][int]$DecisionTicks = 250,
    [ValidateRange(120, 7200)][int]$Seconds = 900,
    [string]$CampaignDirectory
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $CampaignDirectory) {
    $CampaignDirectory = Join-Path $repoRoot ('Support/llm-live/comparisons/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
}
$CampaignDirectory = [IO.Path]::GetFullPath($CampaignDirectory)
$benchmark = Join-Path $PSScriptRoot 'benchmark.mjs'
$previousLocalUrl = $env:OLLAMA_LOCAL_URL
$previousKey = $env:OLLAMA_API_KEY
Push-Location $repoRoot
try {
    $localServer = & (Join-Path $PSScriptRoot 'Start-Local-Ollama.ps1')
    $env:OLLAMA_LOCAL_URL = $localServer.url
    $env:OLLAMA_API_KEY = $null
    & node $benchmark init $CampaignDirectory --seeds ($Seeds -join ',') --max-tick $MaxTick --decision-ticks $DecisionTicks --seconds $Seconds | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Comparison manifest preparation failed.' }
    $manifest = Get-Content -LiteralPath (Join-Path $CampaignDirectory 'manifest.json') -Raw | ConvertFrom-Json
    try {
        foreach ($entry in $manifest.runs) {
            & node $benchmark check $CampaignDirectory | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Comparison inputs changed; the remaining runs were not started.' }
            $runDirectory = [IO.Path]::GetFullPath((Join-Path $CampaignDirectory $entry.directory))
            if ((Split-Path -Parent $runDirectory) -ine (Join-Path $repoRoot 'Support/llm-live/runs')) {
                throw 'Comparison run directory must be a direct child of the normal runs directory.'
            }
            New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
            $execution = [ordered]@{
                started_at = [DateTime]::UtcNow.ToString('o')
                config_hash = $manifest.config_hash
                mode = $entry.mode
                seed = $entry.seed
                status = 'running'
            }
            Write-Output ('Running paired comparison: ' + $entry.id)
            try {
                & (Join-Path $PSScriptRoot 'Run-Cooperation.ps1') -Mode $entry.mode -Seed $entry.seed `
                    -MaxTick $MaxTick -DecisionTicks $DecisionTicks -Seconds $Seconds -RunDirectory $runDirectory -Comparison `
                    1> (Join-Path $runDirectory 'wrapper.stdout.log') 2> (Join-Path $runDirectory 'wrapper.stderr.log')
                $execution.status = 'completed'
            }
            catch {
                $execution.status = 'failed'
                $execution.error = $_.Exception.Message
                Write-Warning ($entry.id + ': ' + $_.Exception.Message)
            }
            finally {
                $execution.finished_at = [DateTime]::UtcNow.ToString('o')
                $execution | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $runDirectory 'execution.json') -Encoding UTF8
            }
        }
    }
    finally {
        & node $benchmark report $CampaignDirectory | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Comparison reporting failed; preserve the manifest and raw logs.' }
    }
    Write-Output ('Comparison report: ' + (Join-Path $CampaignDirectory 'REPORT.md'))
    Write-Output 'Time-limited unfinished runs are not draws. This small paired comparison does not establish a general win rate.'
}
finally {
    $env:OLLAMA_LOCAL_URL = $previousLocalUrl
    $env:OLLAMA_API_KEY = $previousKey
    Pop-Location
}
