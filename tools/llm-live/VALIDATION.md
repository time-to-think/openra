# Live cooperation validation

## Current local-only validation: 2026-11-29 KST

The final local profile was exercised in the actual OpenRA Red Alert arena in `Support/llm-live/runs/local-only-02`. Its four different models all used `http://127.0.0.1:11435`; recorded controller and response events identify `execution_mode: local_only`. The dedicated Ollama 0.40.18 process disables cloud features, and the wrapper neither requires an API key nor reads the old credential file. See [RUNNING.md](RUNNING.md) for launch instructions. The older mixed local/cloud experiments below are historical records, not the current configuration.

| Role | Current model | Runtime |
| --- | --- | --- |
| Economy | qwen2.5:1.5b | Dedicated local Ollama |
| Production | qwen3:1.7b | Dedicated local Ollama |
| Combat | llama3.2:3b | Dedicated local Ollama |
| Coordinator | qwen3:4b-instruct | Dedicated local Ollama |

### Actual game result

The controller ran for 120 seconds after its first live observation, with an 8-second delay between rounds. It connected at `2026-11-28T15:18:00.146Z` and finished at `15:20:00.149Z` (00:18-00:20 on November 29 in Korea). Session `e65f391cbcd845edad9c9abceee69a68` was closed through the normal session-bound shutdown path at tick 3002. The saved verification was independently recomputed from `decisions.jsonl` and `Llm/evidence.jsonl`; all summarized evidence fields agreed.

| Evidence | Final result |
| --- | ---: |
| Successful / attempted rounds | 12 / 12 |
| Specialist responses / coordinator responses | 36 / 12 |
| Correlated sequences received by the game | 12 |
| Rounds issuing actions from multiple specialist roles | 6 |
| Correlated issued orders | 18: 12 wall-production, 6 attack-move |
| Building placement orders issued | 12 |
| Matching new actors observed | 11 concrete walls (`brik`) |
| Commanded combat actors observed moving / taking damage | 7 / 7 |
| Rejected game orders / failed controller rounds | 0 / 0 |
| Full game observations | 26, ticks 1 through 3002 |
| Cooperation check / final win state | Passed / `Undefined` |

Round 1 provides a concrete chain. The production model proposed a concrete wall, the combat model proposed moving the seven initial combat actors toward (36,36), and the economy model selected no action. Qwen3 4B Instruct accepted both nonempty proposals. The game issued production and attack-move orders at tick 52. Tank 171 moved from (28,20) at tick 1 to (29,23) at tick 126 and (33,27) at tick 251. A matching new wall, actor 191, was observed at tick 251. Thus the record connects independent model responses, a coordinator selection, engine orders, and later game effects.

This is an integration success with limited strategic behavior. Economy selected no action in all 12 rounds; production repeatedly selected walls. No new infantry or vehicles were observed. The initial combat force had no surviving movable combat actors in the final observation, while the match's win state remained undefined. The twelfth wall placement was issued at tick 3001 but was not counted as a newly observed actor before shutdown. These results do not establish victory, good strategy, improvement over one model, or successful economic development. The same established-base, fog-disabled arena and normal engine movement, harvesting, targeting, and placement helpers remain in use.

### Recorded response times and GPU residency

These are measured API response durations from this run, with 12 responses per model. They are not a cold-start benchmark or a training-memory estimate.

| Role | Minimum | Median | Maximum |
| --- | ---: | ---: | ---: |
| Economy | 0.603 s | 0.825 s | 1.336 s |
| Production | 0.723 s | 1.061 s | 1.234 s |
| Combat | 0.770 s | 1.067 s | 1.202 s |
| Coordinator | 0.625 s | 1.143 s | 1.584 s |

The measured interval from round start to writing its command was 1.555-2.756 seconds, median 2.223 seconds, before the configured 8-second inter-round delay. Specialist requests run independently and the coordinator follows their responses, so summing all four individual durations does not give a round's elapsed time.

On the RTX 4070 SUPER 12GB, Ollama `/api/ps` reported all four final models loaded with `size == size_vram`, totaling 7,848,706,696 bytes (7.31 GiB), at context length 4096. A device-wide observation was 9,552 MiB used; this includes other GPU allocations and is not a measured peak or a guaranteed future budget. The dedicated server confirmed maximum loaded models 4, parallel requests per model 1, Flash Attention enabled, and `q8_0` KV cache. Its runner logs also confirmed Flash Attention and the quantized KV cache in use.

### Failed predecessor and checks

`local-only-01` used Qwen3.5 4B as coordinator and Qwen3 4B Instruct for combat. It failed: two coordinator requests timed out, no coordinator decision or game order was issued, and `cooperation_verified` was false. Its six specialist responses alone do not establish cooperation. That failure is preserved separately from the successful final profile; no fallback action was substituted for a missing model response.

After the final configuration, 29 Node tests passed. Dedicated-server launcher checks verified Windows PowerShell startup, ownership and setting validation before reuse, refusal to replace an unrelated port listener, preservation of the existing port 11434 process, and exact environment restoration after startup failure. The local monitor was browser-checked against the final roster, local-execution badge, and actual issued-order cards. Historical `live-05` still showed its recorded GLM/DeepSeek identities and did not acquire a local-only badge. The older build and test counts in the following section describe their original validation dates.

## Historical mixed local/cloud validation: 2026-11-13

The integration was exercised in actual OpenRA Red Alert matches on 2026-11-13. Four model responses were correlated through specialist proposals, GLM coordination, command envelopes, issued engine orders, and later simulation observations. The controlled arena uses established bases, fog off, and a normal built-in opponent. See [RUNNING.md](RUNNING.md) for reproduction and interpretation.

### Model roles

| Role | Model | Runtime |
| --- | --- | --- |
| Economy | qwen3:1.7b | Local Ollama |
| Production | qwen3:4b-instruct | Local Ollama |
| Combat | deepseek-v4.1-flash | Ollama cloud |
| Coordinator | glm-5.3 | Ollama cloud |

### Development runs

| Run | Controller duration | Successful / attempted rounds | Multi-role issued rounds | Correlated issued orders | Matching new actors | Combat actors observed moving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| live-01 | 240 s | 20 / 20 | 14 | 50 | 37 | 28 |
| live-02 | 240 s | 15 / 17 | 15 | 38 | 20 | 16 |
| live-03 | 180 s | 7 / 12 | 7 | 19 | 12 | 14 |
| live-04 | 180 s | 11 / 12 | 11 | 28 | 17 | 22 |
| live-05 | 90 s | 6 / 6 | 6 | 16 | 9 | 14 |

All five runs passed the correlated cooperation check. In live-01 round 3, economy and production competed for the same Vehicle queue. GLM accepted the harvester proposal, rifle infantry, and combat movement, rejecting the competing ranger. Later observations contain the requested queue items, newly created infantry and harvester, and tank movement. This is an observable inter-model resource decision followed by actual game effects.

These were iterative development runs, not repeated trials of an identical policy. Live-01 exposed stale combat groups after casualties; the adapter now skips unavailable group members while rejecting unowned survivors. Live-02 exposed misleading building names and an unplaceable naval yard; menus now use game names and the adapter's current legal placement check. Live-03 exposed repeated local-model IDs outside the current menu; local outputs are now constrained to the current menu schema, including an empty choices array when no action is available. Invalid responses are recorded and never converted into invented default actions. Live-04 had one rejected coordinator plan with competing production-queue commands and no invalid-ID failures or game-order rejections. Its 11 accepted rounds produced 17 matching new military units; no victory was recorded. Separate actual local-model regressions reproduced the recorded invalid-ID trigger with a valid menu choice and confirmed an explicitly empty-menu scenario returns an empty choices array. Constrained output fixes ID validity, not strategic judgment.

Live-05 additionally verified the opt-in shutdown path: the session-bound request was accepted at tick 2277, the final observation was flushed, and the process exited normally. The official OpenRA replay-metadata command successfully read `ra-2026-11-13T112003Z.orarep` with start and end timestamps. Earlier forced-termination replay fragments are incomplete; use the live-05 replay. Those earlier simulation and model logs remain usable as evidence.

### Automated validation

- Debug solution build: zero warnings and zero errors.
- LLM bridge C# tests: 34 passed (including session-bound shutdown and opt-in transport).
- Controller, evidence verifier, and local monitor Node tests: 25 passed.
- OpenRA map YAML validation: passed with `ENGINE_DIR` set to the checkout root.

Logs, API credentials, downloaded assets, and replays remain under ignored `Support/`; credentials are never part of the change. The run wrapper verifies finalized evidence after closing its own game. With `-KeepGameOpen`, its result is a snapshot and can be recomputed after closing the game.

### Limits

This establishes multi-model coordination with observed effects in the actual engine. It does not establish a victory, better win rate than one model, competent full-game strategy, normal MCV openings, hidden-information play, or generality across maps. The action space is a bounded menu. Normal pathfinding, weapon targeting, harvesting, and legal placement are engine/helper behavior. Model prose is not authoritative evidence; accepted action IDs and subsequent game state are. Correlation is sufficient for this integration check, but is not a causal performance comparison.

### Live monitor validation

The local read-only monitor was checked in the browser against real game records: specialist proposals, coordinator selections, rejected orders, and their actual issue ticks. Historical live-01 shows all 50 issued orders; round 3 preserves the competing harvester/ranger proposals and GLM's selection. New coordinator responses are logged before plan validation so rejected plans remain inspectable.

A new 60-second actual game (`monitor-live-01`) completed 6 of 6 rounds with all four models, 16 correlated issued orders, 7 matching new actors, and 12 commanded combat actors observed moving. No controller failures or game-order rejections occurred. This run verifies integration after adding the response event; it does not measure strategic improvement.

Monitor tests cover partial JSONL writes, newly appended events, run traversal and junction escapes, local Host/Origin checks, methods and static-route allowlisting, and bounded-log truncation. The browser identifies truncated histories and read errors, and distinguishes rejected commands from pending game execution. Launcher smoke checks cover PowerShell parsing, service reuse, refusal to replace another listener, and exclusion of the provider key from monitor/browser environments.
A 45-second browser observation run (`monitor-live-02`) visibly advanced from round 1 to round 4 without reloading. Round 2 correctly showed a coordinator response rejected for competing infantry queues, with no game execution card claiming success. The final accepted rounds issued 8 correlated orders. A malformed local warmup response discovered before this run was fixed by applying the same supported constrained-JSON path to the readiness check; both local models and the full four-model startup then passed. Browser console inspection found no warnings or errors.