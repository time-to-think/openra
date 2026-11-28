# Evaluating local OpenRA controllers

This protocol compares two implemented controllers in the actual `llm-cooperation-demo` Red Alert scenario. It evaluates the complete single-model and multi-model systems, including their prompts, models, selection structure, inference latency, and resource use. It does not isolate the causal effect of agent count. See [RUNNING.md](RUNNING.md) for installation and launch prerequisites, and [VALIDATION.md](VALIDATION.md) for earlier integration evidence. Earlier demonstration runs are not trials of this frozen protocol.

## Compared systems

| Setting | Single | Multi |
| --- | --- | --- |
| Decision models | `qwen3:4b-instruct` baseline | Economy `qwen2.5:1.5b`; production `qwen3:1.7b`; combat `llama3.2:3b`; coordinator `qwen3:4b-instruct` |
| Planning requests per attempted round | One | Three specialist requests, then one coordinator request if all specialist proposals pass validation |
| Menu access | Full shared candidate menu | Each specialist sees its role menu; the coordinator sees only the proposed candidates |
| Final action limits | At most one economic, two production, one combat; four total | The same limits |
| Conflicts and budget | Current cash, one action per production queue, no conflicting unit commands | The same checks |

Both modes use the same compact game observation, candidate generator, bridge, and outcome-feedback mechanism. Their common objective asks them to sustain income and power, replace lost mobile combat units, and avoid repeated walls or redundant buildings while the army shrinks. These instructions were fixed before the campaign and apply to both modes. No invalid response is replaced by a scripted strategic action.

The requests are local only, with temperature 0, a 4,096-token context and a 512-token output cap per request. Production's Qwen3 1.7B uses `think: false`; other roles use their model defaults. The per-request timeout is 90 seconds. Three independent specialist requests are submitted together; the coordinator follows their validated responses. They do not exchange free-form peer messages.

The comparison is **not matched for inference or token budget**: a successful multi round uses four planning requests where a single round uses one, and multi uses heterogeneous model weights and additional role prompts. Equal final action caps do not equalize compute. Actual call attempts, reported tokens, failures, and latency must accompany any outcome comparison. Warmup and local-model metadata checks are outside the controller's planning-call totals. Persistent model residency and caches are not reset between runs, so this is not a cold-start or isolated-memory benchmark.

## Game conditions and observations

Both modes control England against the normal built-in Russia bot on the same established-base map. Both players start with $10,000, a construction yard, two power plants, a refinery, a barracks, a vehicle factory, one harvester, and the map's fixed initial force. Fog is disabled, the map is explored, and crates are disabled. This does not test hidden-information play or a normal MCV opening.

The LLM player's strategic bot modules are disabled. The engine still performs pathfinding, harvesting, targeting and combat execution. A mechanical helper places a completed, LLM-selected building using normal placement rules within a 16-cell base search. The helper does not choose what to build.

The raw bridge snapshot has actor positions and health, but model input is smaller: cash, power, bounds, owned type counts, production queue status, and at most 12 visible enemy actors. Combat candidates use at most six visible enemy targets and the first 30 eligible owned combat actors. These caps follow actor-ID order, not threat ranking. The specialist menu contains candidate IDs, descriptions and costs; the coordinator additionally receives the proposed action objects. Models do not receive a terrain grid, resource-distribution map, screen image, or complete individual allied-unit state. Fog being off does not mean the entire map representation is transmitted.

## Feedback and repeated failure handling

Before the next decision, `feedback.mjs` compares the previous command's raw baseline snapshot with the latest current-session state and bounded evidence records. Matching requires session and sequence, a compatible observation tick, and the requested action for order events. The evidence loader reads at most 4 MiB and retains at most 256 relevant complete records; incomplete appends, unrelated sessions and malformed lines are ignored. Missing or truncated evidence is not treated as proof of successful execution.

`feedback_recorded` preserves detailed audit data. Both modes receive the reduced form through `previous.feedback`, including action status/reason, observed-change counts, cash and power changes, army/unit/building count changes, newly owned and missing actor counts, and at most 20 changed actor types. The failed model/plan error is included in the next request's notes. This gives the models information to revise a rejected or unproductive plan; it does not force them to use that information well.

| Feedback state | Meaning |
| --- | --- |
| `pending` | No matching action-processing evidence is available yet. |
| `issued` | The bridge queued an eligible order. Completion is unverified. |
| `queued` | The requested production item appears in a matching queue. |
| `production_ready` | The queue item is marked done; spawning or building placement is not yet verified. |
| `observed` | A relevant later state change was observed. Inspect its kind. |
| `rejected` | The command or action was rejected; its reason is retained. |

Pending, issued, queued and production-ready states are **not success or completion**. A new owned actor of the requested type, movement of a commanded actor, or a previously active actor becoming idle after a stop command can count as observed progress. Damage alone and disappearance alone do not count as successful actions. A missing actor can reflect destruction, sale, transformation, or ownership change; it is not a confirmed kill. Even matched changes are temporal observations, not proof that this command alone caused the change or won a battle.

The default failure limit is three distinct failed rounds/commands without intervening successful observed progress. Counted failures include model/plan errors, an unresolved 15-second acknowledgement timeout, a rejected command, or rejection of all its actions. A partly rejected plan with other pending or issued actions is not automatically a failed round. Re-reading the same failure does not increment the streak. Pending/issued/queued states neither increment nor clear it; qualifying observed progress clears it when the feedback itself is not a failure. This is not a general inactivity detector: three quiet rounds or repeated legal empty plans do not themselves trigger the failure limit.

At the limit, the controller records `stop_reason: failure_limit`, exits unsuccessfully and stops issuing new decisions. The normal wrapper requests graceful game shutdown unless `-KeepGameOpen` was requested. A controller abort is a runtime outcome, not a game loss.

## Frozen six-run campaign

The recorded `local-feedback-20261129` campaign uses exactly these settings. Its `manifest.json` is the authoritative artifact for the exact hashes and model digests; this document specifies the protocol rather than asserting that all six runs completed successfully.

| Condition | Value |
| --- | --- |
| Seeds | `104729`, `130363`, `155921` |
| Game horizon | 9,000 simulation ticks: nominally 360 seconds at 25 ticks/second |
| Decision gate | 250 simulation ticks: nominally 10 seconds |
| Controller wall-clock limit | 900 seconds after the first live observation |
| Failure limit | Three distinct failures without observed progress |
| Map / opponent | `llm-cooperation-demo` / normal built-in bot |
| Seed 104729 order | Single, then multi |
| Seed 130363 order | Multi, then single |
| Seed 155921 order | Single, then multi |

The map continues simulating during inference. The gate checks the next 250-tick boundary after a round's starting observation; snapshot polling and inference latency can delay decisions or skip windows. The two modes need not act at identical ticks or complete the same number of rounds. A tick horizon is a shared simulation budget, not a fixed number of model calls. The 900-second limit is a watchdog, not a target match length; a request already in flight can finish after that wall-clock deadline. Warmup, game launch and shutdown add time outside it. Three pairs cannot exactly balance which mode runs first.

Use a fresh campaign directory, after building the code and installing the models:

```powershell
$campaignDirectory = Join-Path $PWD ('Support/llm-live/comparisons/evaluation-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
./tools/llm-live/Run-Comparison.ps1 -Seeds @(104729, 130363, 155921) `
    -MaxTick 9000 -DecisionTicks 250 -Seconds 900 -CampaignDirectory $campaignDirectory
```

The runner creates six fresh run directories under `Support/llm-live/runs`. It alternates pair order and writes a manifest before the first run. The manifest fingerprints the relevant controller/launcher files, RA/common mod files and built OpenRA assemblies, plus Node/Ollama versions and installed model digests. Inputs are checked before each run and again when reporting. A source, binary, model or recorded runtime change stops remaining launches or marks reported runs invalid. Do not tune prompts, rebuild binaries, or replace models between paired trials; start a separate campaign for a changed system.

For a standalone seeded baseline check, use a fresh directory and the same limits:

```powershell
$runDirectory = Join-Path $PWD ('Support/llm-live/runs/single-check-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ'))
./tools/llm-live/Run-Cooperation.ps1 -Mode single -Seed 104729 `
    -MaxTick 9000 -DecisionTicks 250 -Seconds 900 -Comparison -RunDirectory $runDirectory
```

`-Mode multi` selects the four-role controller. `-Comparison` selects execution-oriented inspection after closing the game; it does not itself create a paired manifest or establish fairness. A single-model run cannot satisfy the older four-role cooperation verifier, so it also uses execution inspection. Default demonstration runs remain multi mode, with `MaxTick=0` and `DecisionTicks=0`; their `-Interval` is a wall-clock delay between completed rounds.

For direct controller development, the equivalent flags are `--mode`, `--seed`, `--max-tick`, `--decision-ticks`, and `--seconds`; `--failure-limit` and `--timeout` additionally expose the controller thresholds. `--seed` validates the already-running game's seed; it does not reseed an existing world. Launch that game with `Launch-Demo.ps1 -Seed` first. The standard comparison wrapper retains the default failure limit and timeout.

## Why the seed hooks are narrow engine changes

Fixing only the shared simulation seed is insufficient: the normal enemy bot uses the world's local random stream, which otherwise starts independently. The canonical lifecycle is retained with small, opt-in initialization hooks:

- `OpenRA.Game/Support/LocalBotSeed.cs` reads `OPENRA_LLM_SEED` only for a local server with `OPENRA_LLM_DIR` set. Invalid opted-in values fail explicitly.
- `Server/Server.cs` uses that value when initially choosing the lobby's shared seed. `World.SharedRandom` still initializes from the normal lobby seed.
- `Game.cs` and the regular-world constructor in `World.cs` initialize the separate local bot stream with `seed XOR 0x5EED1234`, before actor/trait construction. They do not mutate either stream from a bot tick.
- The snapshot reports `random_seed` and `bot_random_seed`; the controller checks both against the requested pair before planning.

Without the opt-in seed/bridge variables, initialization uses its default path. These hooks do not change order serialization, replay file formats, or gameplay rules. The launcher retains `Debug.SyncCheckBotModuleCode=True` to detect synchronized-state mutation in unsynchronized bot callbacks. Replay playback uses recorded orders rather than calling the LLM controller; view it in a fresh process without the seed opt-in variables.

The six-run campaign used frozen experiment commit `225081328e6125fbe522da6b71d094e56e3ac231`, before the subsequent lifecycle eligibility fix. In that build, stale local-server state could leave the local seed eligible when an opted-in local match was followed by a remote session or replay in the same process. Each campaign trial launched a fresh game process, so this session-reuse edge was not exercised. The original manifest and reports remain unchanged. The later fix requires an active local server in `GameStarted` state, a non-replay connection, and matching nonempty server/world game identifiers before initializing the bot stream. It preserves the opted-in fresh-process path; tests cover closed, waiting, replay, nonlocal and mismatched-game cases. Do not describe the frozen campaign as having run the later fix.

A trait-level reseed after world/actor initialization would be too late for earlier consumers and could violate the simulation's synchronization contract. Initializing at the existing construction points avoids that approach. Fixed seeds improve paired comparability but do not promise bit-for-bit identical LLM outputs, asynchronous order-arrival times, or opponent behavior once the two policies diverge.

## Reports and interpretation

Each campaign writes `manifest.json`, `report.json` and `REPORT.md`. Each run retains `execution.json`, controller traces, bridge evidence, final state, process logs and its replay. The paired report checks requested/observed seeds, model roles, tick limits, decision schedule, initial-state hashes and manifest binding. Endpoint metrics use the first recorded terminal state within the horizon, otherwise the first observation at/after the horizon, otherwise the last available observation. An endpoint more than 125 ticks late is invalidated; reaching the horizon is checked separately from execution.

An `execution_verified` result means a game connected and commands and issued orders were recorded. It does not prove action completion, strategy quality, or superiority. A terminal `Won` or `Lost` observation within the horizon determines win/loss. A cutoff without such a terminal state is `unfinished`, never a draw. An early failure-limit, timeout, or transport abort before the common horizon with no terminal game result is incomplete/invalid for the paired endpoint and is not converted into a loss. Keep runtime failures and actual game losses in separate columns rather than excluding failures silently.

The report includes initial/final army, harvesters, non-wall buildings, walls, cash, newly observed owned actors, command and rejection counts, per-role call failures, known input/output tokens, and latency distributions. Cash is a balance, not earned income. New owned actors may include ownership changes; missing actors are not kill statistics. Token totals cover responses that reported usage; failed requests can consume unreported tokens. Summing concurrent specialist request durations is not elapsed round time.

Model file sizes describe disk artifacts; point-in-time `/api/ps` VRAM residency describes a loaded **footprint**, not peak GPU memory. A device-wide memory sample includes the game, desktop and other allocations. The existing 7.31 GiB loaded-model observation in [VALIDATION.md](VALIDATION.md) belongs to an earlier run and is not a measured peak for this campaign. This runner does not continuously sample memory or isolate the single arm from models still resident after previous runs. Report these limitations instead of asserting a memory advantage.

Three paired seeds on one fog-disabled established-base map are a small pilot. They cannot establish a general win-rate improvement, and any observed difference remains a whole-system result confounded by model mix, role prompts, call/token budget, scheduling and resource contention. An agent-count-only claim would require additional controlled, budget-matched experiments.

Recompute reports without starting a match or making inference requests:

```powershell
node ./tools/llm-live/benchmark.mjs inspect $runDirectory
node ./tools/llm-live/benchmark.mjs report $campaignDirectory
```

`report` also checks local Ollama version/model metadata against the manifest; it makes no chat request. Preserve failures and raw logs even if report validation fails. Unit and fake-bridge integration checks can be run independently of a real game or model:

```powershell
node --test ./tools/llm-live/feedback.test.mjs ./tools/llm-live/controller.integration.test.mjs ./tools/llm-live/benchmark.test.mjs
```
