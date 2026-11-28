param(
    [string]$BridgeDirectory,
    [string]$RunDirectory,
    [string]$DotnetPath,
    [switch]$Build,
    [switch]$ShowGame,
    [Nullable[int]]$Seed
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$supportDirectory = Join-Path $repoRoot 'Support'
if (-not $DotnetPath) { $DotnetPath = Join-Path $supportDirectory 'dotnet/dotnet.exe' }
if (-not (Test-Path -LiteralPath $DotnetPath)) {
    $DotnetPath = (Get-Command dotnet -ErrorAction Stop).Source
}
if (-not $BridgeDirectory) { $BridgeDirectory = Join-Path $supportDirectory 'llm-live/bridge' }
if (-not $RunDirectory) {
    $RunDirectory = Join-Path $supportDirectory ('llm-live/runs/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
}
$BridgeDirectory = [IO.Path]::GetFullPath($BridgeDirectory)
$RunDirectory = [IO.Path]::GetFullPath($RunDirectory)
New-Item -ItemType Directory -Path $BridgeDirectory, $RunDirectory -Force | Out-Null
if ($Build) {
    Push-Location $repoRoot
    try {
        & $DotnetPath build OpenRA.slnx -c Release --nologo -p:TargetPlatform=win-x64
        if ($LASTEXITCODE -ne 0) { throw "OpenRA build failed with exit code $LASTEXITCODE." }
    }
    finally { Pop-Location }
}
$gameAssembly = Join-Path $repoRoot 'bin/OpenRA.dll'
if (-not (Test-Path -LiteralPath $gameAssembly)) { throw 'Build OpenRA first, or use -Build.' }
$contentManifest = Get-Content -LiteralPath (Join-Path $repoRoot 'mods/ra-content/installer/downloads.yaml') -Raw
$quickInstall = ($contentManifest -split '(?m)^basefiles:', 2)[0]
$contentFiles = [regex]::Matches($quickInstall, '(?m)^\t\t\^SupportDir\|([^:\r\n]+):')
$missing = @($contentFiles | ForEach-Object { $_.Groups[1].Value.Trim() } |
    Where-Object { -not (Test-Path -LiteralPath (Join-Path $supportDirectory $_)) })
if ($missing.Count -gt 0) { throw 'Install official RA assets using Download-Content.ps1 before launching.' }
$env:OPENRA_LLM_DIR = $BridgeDirectory
$env:DOTNET_ROOT = [IO.Path]::GetDirectoryName($DotnetPath)
$arguments = @(
    ('"' + $gameAssembly + '"'),
    ('"Engine.EngineDir=' + $repoRoot + '"'),
    ('"Engine.SupportDir=' + $supportDirectory + '"'),
    'Game.Mod=ra',
    'Launch.Map=llm-cooperation-demo',
    'Player.Name=Observer',
    'Graphics.Mode=Windowed',
    'Graphics.WindowedSize=1280,800',
    'Graphics.CapFramerate=True',
    'Graphics.MaxFramerate=30',
    'Sound.Mute=True',
    'Debug.CheckVersion=False',
    'Debug.SendSystemInformation=False',
    'Debug.SystemInformationVersionPrompt=1',
    'Debug.SyncCheckBotModuleCode=True'
)
$windowStyle = if ($ShowGame) { 'Normal' } else { 'Hidden' }
$previousSeed = $env:OPENRA_LLM_SEED
try {
    $env:OPENRA_LLM_SEED = if ($null -ne $Seed) { $Seed.ToString([Globalization.CultureInfo]::InvariantCulture) } else { $null }
    $process = Start-Process -FilePath $DotnetPath -ArgumentList $arguments -WorkingDirectory $repoRoot `
        -WindowStyle $windowStyle -PassThru -RedirectStandardOutput (Join-Path $RunDirectory 'game.stdout.log') `
        -RedirectStandardError (Join-Path $RunDirectory 'game.stderr.log')
}
finally { $env:OPENRA_LLM_SEED = $previousSeed }
$metadata = [ordered]@{
    started_at = [DateTime]::UtcNow.ToString('o')
    game_pid = $process.Id
    show_game = [bool]$ShowGame
    map = 'llm-cooperation-demo'
    requested_seed = $Seed
    requested_bot_seed = $(if ($null -ne $Seed) { [int]($Seed -bxor 0x5EED1234) } else { $null })
    llm_player = 'Llm'
    bridge_directory = $BridgeDirectory
    run_directory = $RunDirectory
    game_stdout = Join-Path $RunDirectory 'game.stdout.log'
    game_stderr = Join-Path $RunDirectory 'game.stderr.log'
    replay_directory = Join-Path $supportDirectory 'Replays/ra'
}
$metadata | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $RunDirectory 'game-process.json') -Encoding utf8
[pscustomobject]$metadata
