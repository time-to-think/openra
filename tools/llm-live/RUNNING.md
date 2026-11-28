# Running the live OpenRA arena

This scenario uses the real Red Alert simulation and unmodified Desert Rats terrain. `Llm` is an England map player controlled by the LLM bridge; `Enemy` is the normal built-in Russia bot. Both have a construction yard, two power plants, a refinery, a barracks, a vehicle factory, one harvester, and a small army. Each starts with $10,000. The two initial refineries have their free-unit spawn disabled because their initial harvesters are explicitly placed; newly constructed refineries retain their normal behavior.

Only `LlmBotModule` is enabled for `Llm`. The ordinary base builder, unit builder, squad manager, and harvester bot modules are disabled for that player. In the default multi mode, four different installed local models make the planning decisions: Qwen2.5 1.5B for economy, Qwen3 1.7B for production, Llama3.2 3B for combat, and Qwen3 4B Instruct for coordination. They are distinct model weights: three Qwen models and one Llama model. Specialists receive the same game observation and propose menu actions; the coordinator accepts a subset after resolving shared-resource conflicts. Normal unit pathfinding, automatic harvesting, combat targeting, and mechanical placement of an LLM-selected completed building remain engine/helper behavior.

Candidate menus use the engine's localized `display_name` when available and retain the internal actor type as the stable action identity. Buildable items also include `placement_possible`, checked mechanically with OpenRA's normal terrain, footprint, and base-proximity rules. For buildings, this check searches only within 16 cells of the player's existing base providers; it does not establish that a structure can be placed anywhere on the map. The same search places completed buildings, and menus omit structures without a currently valid site. A site can become blocked before construction finishes, so this snapshot check is not a placement guarantee.

The required human slot `Observer` starts without units and is defeated immediately. Canonical OpenRA then changes the interface to spectator mode while the bots keep playing. Fog is disabled and the map is explored for a visible demonstration. Crates are disabled. The scenario fixes the starting bases and forces, while model choices during play remain live. It tests cooperation from established bases with fog off; it does not test a normal opening from an MCV, hidden-information play, or general performance across maps. A finite run can finish with neither side victorious, so completion is not a win claim or evidence that multiple models outperform a single model.

## Prerequisites and local models

Use PowerShell from the repository root. A .NET 10 SDK, Node.js, Ollama, and the following local model tags must be available. The examples use a task-local SDK under `Support/dotnet`; substitute your installed `dotnet` command on another machine.

| Role | Local Ollama tag | Thinking setting |
| --- | --- | --- |
| Economy | `qwen2.5:1.5b` | Model default |
| Production | `qwen3:1.7b` | `false` |
| Combat | `llama3.2:3b` | Model default |
| Coordinator | `qwen3:4b-instruct` | Model default |

The initial candidate profile used Qwen3.5 4B as coordinator. It repeatedly exceeded the 90-second response timeout during actual OpenRA runs and coincided with game slowdown, despite fast small checks outside the game. The underlying cause was not established. The active profile instead uses Qwen3 4B Instruct for coordination and Llama3.2 3B for combat, reducing the combined model memory requirement. This change does not by itself establish better strategy or guarantee a successful full run.

All four active tags are already installed for this checkout's operator, so no further model download is needed here. The launchers never pull models automatically. On another machine, install these tags with `ollama pull qwen2.5:1.5b`, `ollama pull qwen3:1.7b`, `ollama pull llama3.2:3b`, and `ollama pull qwen3:4b-instruct` before starting the demonstration.

`Run-Cooperation.ps1` starts or reuses the dedicated server through `Start-Local-Ollama.ps1`. This hidden process listens only at `http://127.0.0.1:11435`, with Ollama cloud features disabled by `OLLAMA_NO_CLOUD=1`. It shares the existing model cache, using `OLLAMA_MODELS` if configured or the normal user model directory otherwise. It does not change the normal Ollama service on port 11434 or global Ollama settings. An unrelated listener on port 11435 is not stopped or reused.

The dedicated process requests up to four loaded models, one parallel request per model, a 4,096-token context, Flash Attention, and a `q8_0` KV cache. Each model request also explicitly selects the 4,096-token context and keeps the model loaded for 15 minutes. The target machine has a 12 GB GPU, also used by the desktop and game. These settings limit memory use; they do not guarantee that all four models fit entirely in GPU memory on every machine. Check actual model residency and response latency during play rather than inferring available memory from model download sizes. `Run-Cooperation.ps1` sends a real readiness request to every configured model before starting a game, unless `-SkipWarmup` is explicitly supplied. A failed warmup stops the launch before the game starts.

No API key, cloud account, or cloud credit is required for this workflow. Existing credential files from the older cloud experiments are left untouched and are not read by the current launcher. Model requests use only loopback endpoints, reject cloud model tags and remote model aliases, and send no authorization header. The wrapper clears inherited cloud credentials for its child processes and restores the caller's environment afterward.

The current model profile is defined in `config.mjs`, whose default endpoint is `http://127.0.0.1:11435`. Direct controller invocations may use `OLLAMA_LOCAL_URL` only for another loopback endpoint; the standard wrapper always selects its dedicated server. Dedicated-server diagnostics and ownership metadata are stored under `Support/llm-live/local-ollama/`.

```powershell
# One-time: official RA package, pinned checksum, manifest-only extraction.
./tools/llm-live/Download-Content.ps1

# Build after source changes, with no game process holding these assemblies open.
./Support/dotnet/dotnet.exe build OpenRA.slnx -c Release --nologo -p:TargetPlatform=win-x64

# Full five-minute unattended run: four models, actual game, verification, graceful close.
$runDirectory = Join-Path $PWD ('Support/llm-live/runs/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
./tools/llm-live/Run-Cooperation.ps1 -Seconds 300 -RunDirectory $runDirectory
```

The default run is hidden for unattended execution. To explicitly request an interactive, visible game, run `./tools/llm-live/Run-Cooperation.ps1 -Seconds 300 -ShowGame`. The game-only launcher also accepts `-ShowGame`. Always use a fresh run directory for a separate experiment. The same root holds the controller trace and the `Llm` file bridge, whose session identifier rejects stale commands. `-Interval` controls the delay between model rounds, defaulting to 12 seconds. Actual response times add to that delay. `-KeepGameOpen` leaves the game running after the coordinator stops; without it, the wrapper enables session-bound shutdown requests and uses the normal OpenRA exit lifecycle to finalize its replay. The coordinator duration starts after it receives the first live observation, and model warmup is additional time. Normal runs verify finalized evidence after closing the game. With `-KeepGameOpen`, verification is a snapshot; re-run the verifier after closing the game for final counts.

## Single-model checks and paired evaluation

`Run-Cooperation.ps1 -Mode single` uses one `qwen3:4b-instruct` call per round to select from the full shared menu. The default `-Mode multi` uses three specialist calls followed by a coordinator call. Both modes share the objective, feedback, cash/conflict checks and limits of one economic, two production and one combat action, at most four total. This compares complete systems; the inference budgets are not matched.

The wrapper also accepts `-Seed`, `-MaxTick` and `-DecisionTicks`. A positive decision-tick setting gates rounds by simulation progress instead of the `-Interval` delay; inference and the game run concurrently. `-Seed` opts into initialization of both the shared simulation seed and the derived normal-bot seed, which the controller checks before planning. Single mode and `-Comparison` use execution-oriented inspection, since the historical cooperation verifier requires four role responses.

Bot-stream seeding is limited to the active local game: the server must be started, the connection must not be a replay, and the server/world game identifiers must match. Closed-server state cannot carry the override into a later remote game or replay. This lifecycle guard was added after experiment commit `225081328e6125fbe522da6b71d094e56e3ac231`; its six-run campaign used fresh processes and the original manifest/reports are preserved. See [EVALUATION.md](EVALUATION.md) for that distinction.

For the frozen six-run evaluation, use `Run-Comparison.ps1` with seeds `104729, 130363, 155921`, a 9,000-tick horizon, 250-tick decision gate and 900-second controller watchdog. It records source/binary/model fingerprints and checks for drift between trials. The exact command, seed-hook rationale, report fields, failure treatment and limits are documented in [EVALUATION.md](EVALUATION.md). Use a fresh campaign directory and do not change the frozen runtime between paired trials. An unfinished or aborted run is not automatically a draw or a loss.

## Outcome feedback and failure stopping

The controller sends `previous.feedback` to the next model requests, using current-session evidence and before/after raw game state. It includes rejection/validation reasons, acknowledgement state, production queue status, observed actor changes, army counts, cash and power changes. Detailed `feedback_recorded` events remain in `decisions.jsonl`. Pending or issued orders and queued production do not count as completed actions; damage and missing actors do not establish successful attacks or confirmed kills.

The default stop threshold is three distinct failed rounds/commands without intervening qualifying observed progress. Model/plan errors, unresolved acknowledgement timeouts and wholly rejected commands count; re-reading one failure does not count twice. Pending work neither increases nor clears the streak. Observed matching production, commanded-unit movement, or a stop followed by idle can clear it; a partial rejection alone does not automatically fail the whole round. This is not an automatic inactivity timeout for legal empty plans. At `failure_limit`, decisions stop and the wrapper closes the game gracefully unless `-KeepGameOpen` is set. See [EVALUATION.md](EVALUATION.md) for precise status meanings and audit limitations.

## Local message monitor

Use the existing desktop demonstration shortcut or double-click `tools/llm-live/Start-Live-Demo.cmd` to start a visible game and open its live monitor in the default browser. The shortcut runs the models for five minutes and requests `-ShowMonitor`, `-ShowGame`, and `-KeepGameOpen`. After the controller stops, the game remains open and can continue playing without new LLM decisions. The monitor opens before model warmup and initially waits for the new run's first messages. Default unattended runs do not open a browser. The equivalent command is:

```powershell
./tools/llm-live/Run-Cooperation.ps1 -Seconds 300 -ShowGame -ShowMonitor -KeepGameOpen
```

To read existing logs without starting a game or calling any models, double-click `tools/llm-live/Open-Live-Monitor.cmd`. It opens `http://127.0.0.1:18765/`; choose a recorded run from the selector. For a specific run, use `./tools/llm-live/Start-Monitor.ps1 -OpenBrowser -RunName live-03`. Omitting `-OpenBrowser` starts or checks the service and returns its URL without opening a window. The monitor reads runs directly under `Support/llm-live/runs`, so keep monitored custom run directories there.

The interface uses Korean labels and displays model output as received, usually in English. Model names are read dynamically from each run's configuration and response records, so historical runs retain their original model identities. Each specialist message appears when that model response has completed. The display is not a token stream or a view of internal reasoning. It shows independent specialist proposals, the coordinator's selected actions, the resulting command, and recorded game evidence. The specialists do not have a free-form peer conversation; their cooperation happens through shared observations and coordinator decisions.

Selecting an older run displays its historical records. Recent game evidence alone does not mean that the models are still responding: `-KeepGameOpen` can leave the simulation active after the coordinator has finished. Check the separate run/controller status and message timestamps before describing a view as live. A waiting state before the first response is expected during warmup.

The read-only service listens only on `127.0.0.1:18765`, remains available across runs, and does not receive `OLLAMA_API_KEY` in its process environment. Launching it reuses only a service with the expected health response; an unrelated listener on that port produces an error and is never stopped. Service diagnostics and process metadata are saved under `Support/llm-live/monitor/`.

## Evidence and interpretation

Each run records:

- `decisions.jsonl`: model identities, call attempts/timing/token reports, specialist or baseline responses, choices, outcome feedback, failure streaks, stop reasons, and written command envelopes.
- `Llm/evidence.jsonl`: simulation ticks, received collaboration, issued or rejected orders, and periodic observed state.
- `Llm/state.json` and `Llm/command.json`: the latest state and command for that session.
- `verification.json`: correlated four-role model-to-command-to-game evidence for normal multi demonstrations; `execution-verification.json` provides execution-oriented inspection for single/comparison runs. Neither is a win claim.
- `game-process.json`, `game.stdout.log`, `game.stderr.log`, and controller logs: process and runtime diagnostics.

Recheck a completed four-role demonstration without calling models or launching the game. For single/comparison runs, use `node ./tools/llm-live/benchmark.mjs inspect $runDirectory` instead:

```powershell
node ./tools/llm-live/verify.mjs $runDirectory
```

An `order_issued` event means the bridge queued a valid order; it is not by itself proof of a completed action. Verify a subsequent production queue entry, a newly spawned owned actor, a placed building, or later position/health changes in a commanded combat unit. A model's prose can disagree with its selected ID: the recorded menu action and actual game behavior are authoritative. Units can die while models are responding. Group actions skip unavailable members when valid owned members remain; wholly unavailable groups and unsafe ownership/target conditions are rejected and recorded rather than treated as successful execution.

## Historical cloud-backed collaboration example

The following evidence is preserved from the earlier mixed local/cloud experiment. It used local Qwen models with cloud-hosted DeepSeek V4.1 Flash and GLM 5.3; it is not evidence for the current all-local profile. In `Support/llm-live/runs/live-01`, round 3 used observation tick 626. Economy proposed a harvester; production proposed rifle infantry plus a ranger; combat proposed an attack toward the enemy vehicle factory. GLM 5.3 explicitly resolved the competing Vehicle queue requests in favor of the harvester, and accepted the infantry and attack. The game issued all three orders at tick 727. The actual Vehicle and Infantry queues contained the requested items at tick 751; new rifle infantry actor 199 appeared by tick 876 and harvester actor 212 by tick 1501. Commanded light tank 195 moved from (23,20) at tick 626 to (25,21) at tick 751 and (36,31) at tick 876.

That chain supports collaboration with actual game effects. It does not establish improved strategy or victory: the run also contained stale combat-group rejections after units died and an earlier model explanation that misnamed its selected unit. Use action IDs and observed effects when presenting the result.

## Replay

OpenRA records a real `.orarep` in `Support/Replays/ra/<version>/`. The wrapper normally closes the game gracefully before verification, allowing replay metadata to be written. Automatic runs explicitly opt in through `OPENRA_LLM_ALLOW_SHUTDOWN=1`; a `Llm/shutdown.json` request must name the current session and the exit operation. Ordinary game-only launches and `-KeepGameOpen` runs do not enable this control. The replay records game orders and simulation behavior; it does not contain model prompts. Preserve the replay alongside that run's separate evidence. Map-owned bots may be absent from lobby-player metadata even though their units and orders are in the replay.

Locate the replay whose creation time matches `game-process.json`; when only one run was active, the latest replay is the expected file:

```powershell
$replay = Get-ChildItem ./Support/Replays/ra -Recurse -Filter '*.orarep' |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
./Support/dotnet/dotnet.exe ./bin/OpenRA.dll `
    ('Engine.EngineDir=' + $PWD.Path) `
    ('Engine.SupportDir=' + (Join-Path $PWD 'Support')) `
    Game.Mod=ra ('Launch.Replay=' + $replay.FullName)
```

Replay playback uses recorded orders and does not activate the LLM bot. Use the same compatible engine, mod, and map files. A dedicated server alone cannot perform the live experiment: an actual OpenRA client must simulate the map.

## Game-only launch

For manual controller development, `Launch-Demo.ps1` starts only the game and returns its PID and log paths:

```powershell
$game = ./tools/llm-live/Launch-Demo.ps1 -BridgeDirectory ./Support/llm-live/manual-bridge
# Close gracefully when finished; this example does not stop a separate coordinator.
$runningGame = Get-Process -Id $game.game_pid -ErrorAction SilentlyContinue
if ($runningGame) { [void]$runningGame.CloseMainWindow() }
```

The launcher accepts `-RunDirectory`, `-DotnetPath`, `-Build`, `-Seed`, and `-ShowGame`. `-Seed` is set only in the launched game environment and restored in the caller afterward. It uses `Game.Mod=ra Launch.Map=llm-cooperation-demo` at 1280 x 800, hidden by default and visible when `-ShowGame` is supplied, without lobby clicks. The coordinator reads and writes under `<BridgeDirectory>/Llm/`.

The asset installation receipt is `Support/downloads/ra-content-receipt.json`; it records the official manifest, archive checksum, and individual installed-file checksums. Downloaded dependencies and runtime artifacts remain in the ignored `Support/` directory.
