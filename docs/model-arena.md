# OpenRA Model Arena

Run two pretrained models in a local Red Alert match from this OpenRA checkout. You need Python 3.10 or newer, two `.oramdl` files, a native engine build, and the Red Alert assets installed through OpenRA. The arena uses Python's standard library for inference and match orchestration.

## Build the engine and install assets

On Windows, build from the repository root with the .NET SDK from [INSTALL.md](../INSTALL.md). In PowerShell:

```powershell
dotnet build -c Release -p:TargetPlatform=win-x64
dotnet bin/OpenRA.dll Game.Mod=ra "Engine.EngineDir=$PWD"
```

On macOS, select the native .NET SDK architecture for your machine. `make` uses the active SDK to select the corresponding native libraries. From the repository root:

```sh
make
dotnet bin/OpenRA.dll Game.Mod=ra "Engine.EngineDir=$PWD"
```

If you build directly with `dotnet build -c Release` on macOS, pass `-p:TargetPlatform=osx-arm64` with an Arm64 SDK or `-p:TargetPlatform=osx-x64` with an x64 SDK.

Use the game's quick install prompt to install the required Red Alert assets. Close the game after the installation completes. The launcher looks for `Content/ra` under the checkout's `Support` folder and under the user's OpenRA support directory. The usual per-user locations are `%APPDATA%\OpenRA` on Windows and `~/Library/Application Support/OpenRA` on macOS. Use `--content` for a custom support location, including a redirected Windows Documents folder. Pass the installed `Content/ra` directory or its `v2` subdirectory. The launcher stages the required assets into a temporary support directory for each match and cleans it up when the run ends.

## Play a match

From the OpenRA repository root:

```sh
python -m model_arena "Alice/model.oramdl" "Bob/model.oramdl" --seed 37
```

Use `python3` if that is your Python command. The default launches a muted 1280 × 800 spectator window. The sidebar changes the live match's wall-clock pacing while the simulation and policy decision cadence stay fixed. The window closes when the match finishes. Use `--headless` to run without a window at unthrottled speed.

```sh
python -m model_arena "Alice/model.oramdl" "Bob/model.oramdl" --seed 37 --map economy-league-basin-fog --headless --swap-sides
```

The map defaults to `economy-league-crossroads-fog`. The launcher also accepts `economy-league-basin-fog` and the engine UID of either map. Both seats use an external model and receive one decision every 16 ticks. The engine stops at conquest or at 9,600 ticks. The default seed is 1. With `--swap-sides`, a fresh match uses the same map and seed with the models assigned to the opposite slots. Each seat gets a new controller for each match. To use a compatible build in another checkout, pass its repository root with `--engine`.

Each completed match writes one JSON object to standard output. It includes the seed, map name and UID, end reason, world tick, sync hash, and the native result for each seat. Each player carries the submission letter (`A` for the first input, `B` for the second), filename, SHA-256 checksum, architecture, slot, and normalized `result` (`win`, `loss`, or `draw`). At the tick limit, an undecided seat is reported as a draw. The checksum identifies the exact bytes the launcher validated. Progress and errors go to standard error.

## Submit a model

Send your exported `.oramdl` file. The current inference runtime supports the G8 architecture (`ra-g8-v1`) and the G8 architecture with a learned post-contact head (`ra-g8-postcontact-v1`, including U50). The launcher validates both files before opening the game. File identity comes from the validated bytes, and submissions can use any filename. Every new architecture requires support for its tensor schema and its inference behavior in the arena runtime.

See the [model format](oramdl-format.md) for the weight schema and validation requirements. The arena reads model data and runs inference locally using its own controller. Participants only need to exchange the exported model files to play.
