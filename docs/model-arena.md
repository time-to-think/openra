# OpenRA Model Arena

Run two pretrained models in a local Red Alert match from this OpenRA checkout. You need two submitted models, a native engine build, and the Red Alert assets installed through OpenRA. Legacy `.oramdl` matches need only Python 3.10 or newer and its standard library. Matches involving an `.onnx` file also need the optional ONNX dependencies.

## Tokenplay matches

After building the engine, installing the Red Alert assets and installing `model_arena/requirements-onnx.txt`, run from this checkout:

```sh
python -m model_arena "player one.onnx" "player two.onnx" --profile tokenplay --headless --swap-sides --seed 1
```

One host runs both submissions locally. Pass the same file twice for a smoke test. Omit `--headless` for the spectator window. This does not start a network lobby or add a bot to normal skirmishes.

For registered arena maps both participants must use the same Tokenplay contract. A generic ONNX export, the default arena graph and a training checkpoint are not interchangeable. The profile applies to both seats and opts the engine into token observations for this match only. The arena creates fresh controllers for the return leg and keeps the seed fixed. Keep both result lines with the model digests and seat assignments. Never accept Python scripts or training checkpoints as submissions.

The `ra-tokenplay-v1` profile uses 4 ticks per observation, a 28,800-tick cap and up to 512 orders per response. Both seats see the same public map spawn list, not the hidden enemy position. Use one self-contained ONNX file (IR 8, opset 17, at most 8 MiB). The loader checks the [fixed graph contract](../model_arena/tokenplay/contract.py), not just the input and output dimensions. Participants can submit different learned weights with the same topology, constants and parameter shapes. Preserve vocabulary order, `legacy` decoding and the supported coefficient metadata. A different exporter can change the graph and cause rejection. The more flexible ONNX topology rules below apply only to the default arena profile.

### Four-start duels with separate submission contracts

With a local development build, the host can stage a trusted four-start Soviet map from a directory and pin its engine UID. Never accept maps or scripts from model submitters. Use the same visibility settings for both seats. For example:

```sh
python -m model_arena rules.onnx neural.onnx --profile tokenplay --contracts rules neural --duel-dir "$MAP_DIR" --duel-uid "$MAP_UID" --headless --swap-sides --seed 1
```

The `rules` contract accepts only the [fixed rule template](../model_arena/tokenplay/rules_template.py) up to 1,000,000 bytes. The `neural` contract is the standard Tokenplay graph. There is no fallback between loaders. Without `--slots`, the host picks distinct starts independently of the game seed. Pass the two indices explicitly (e.g. `--slots 1 3`) for reproducibility. The return leg keeps the same pair and seed and exchanges the submissions. The other starts are empty. Both policies get all four public locations, not the occupied pair. The host masks actor IDs and uses [blind observations](duel-protocol.md); remeasure baselines under these conditions instead of comparing scores to ordinary arena matches.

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

## Install ONNX support

Use native CPython 3.12 on Windows x64 or macOS 13 or newer (Apple Silicon or Intel). From the repository root, create a virtual environment and install the pinned CPU dependencies. Run these commands in PowerShell on Windows.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r model_arena/requirements-onnx.txt
.\.venv\Scripts\python.exe -m model_arena "Alice/model.onnx" "Bob/model.oramdl" --seed 37
```

Run these commands on macOS.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r model_arena/requirements-onnx.txt
.venv/bin/python -m model_arena "Alice/model.onnx" "Bob/model.oramdl" --seed 37
```

Use the virtual environment's Python for the remaining examples when playing an ONNX submission.

## Play a match

From the OpenRA repository root:

```sh
python -m model_arena "Alice/model.oramdl" "Bob/model.oramdl" --seed 37
```

Use `python3` if that is your Python command. Each seat can load an `.oramdl` or `.onnx` file, so you can mix the formats in the same match. The default launches a muted 1280 × 800 spectator window. The sidebar changes the live match's wall-clock pacing while the simulation and policy decision cadence stay fixed. The window closes when the match finishes. Use `--headless` to run without a window at unthrottled speed.

```sh
python -m model_arena "Alice/model.oramdl" "Bob/model.oramdl" --seed 37 --map economy-league-basin-fog --headless --swap-sides
```

The map defaults to `economy-league-crossroads-fog`. The launcher also accepts `economy-league-basin-fog`, `economy-league-ridge-fog`, `economy-league-fork-fog`, `economy-league-two-routes-fog`, `economy-league-four-corners-fog`, and the engine UIDs of these maps. Each map locks fog of war on and starts unexplored. Both seats use an external model and receive one decision every 16 ticks. The engine stops at conquest or at 9,600 ticks. The default seed is 1. With `--swap-sides`, a fresh match uses the same map and seed with the models assigned to the opposite slots. Each seat gets a new controller for each match. To use a compatible build in another checkout, pass its repository root with `--engine`.

Four Corners supports four seats in the native lobby. The model arena uses the two northern starts by default. Add `--pairing diagonal` to use the northwest and southeast starts. Each occupied seat receives a construction yard, power plant, barracks, refinery, and harvester. The other two corners stay empty in an arena match. Wooded chokepoints separate center and perimeter approaches, with ore near each start, along the sides, and near the center. Structures retain the Red Alert production exit orientation.

Each completed match writes one JSON object to standard output. It includes the seed, map name and UID, end reason, world tick, sync hash, and the native result for each seat. Each player carries the submission letter (`A` for the first input, `B` for the second), filename, SHA-256 checksum, architecture, slot, and normalized `result` (`win`, `loss`, or `draw`). At the tick limit, an undecided seat is reported as a draw. The checksum identifies the exact bytes the launcher validated. Progress and errors go to standard error.

## Submit a model

Send one self-contained model file per submission. Choose ONNX for a graph that meets the [ONNX arena contract](onnx-format.md), including the engine's observation and action ordering. The graph can use a different hidden network topology within that contract. Legacy exports still use the frozen G8 or G8 post-contact weight layout described in the [.oramdl format](oramdl-format.md).

The launcher validates both files before opening the game. ONNX submissions must use the `.onnx` extension. The match result identifies the exact validated bytes by SHA-256. Participants can play by exchanging only their exported model files.
