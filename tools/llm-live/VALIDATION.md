# Live cooperation validation

The integration was exercised in actual OpenRA Red Alert matches on 2026-11-13. Four model responses were correlated through specialist proposals, GLM coordination, command envelopes, issued engine orders, and later simulation observations. The controlled arena uses established bases, fog off, and a normal built-in opponent. See [RUNNING.md](RUNNING.md) for reproduction and interpretation.

## Model roles

| Role | Model | Runtime |
| --- | --- | --- |
| Economy | qwen3:1.7b | Local Ollama |
| Production | qwen3:4b-instruct | Local Ollama |
| Combat | deepseek-v4.1-flash | Ollama cloud |
| Coordinator | glm-5.3 | Ollama cloud |

## Development runs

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

## Automated validation

- Debug solution build: zero warnings and zero errors.
- LLM bridge C# tests: 34 passed (including session-bound shutdown and opt-in transport).
- Controller, evidence verifier, and local monitor Node tests: 25 passed.
- OpenRA map YAML validation: passed with `ENGINE_DIR` set to the checkout root.

Logs, API credentials, downloaded assets, and replays remain under ignored `Support/`; credentials are never part of the change. The run wrapper verifies finalized evidence after closing its own game. With `-KeepGameOpen`, its result is a snapshot and can be recomputed after closing the game.

## Limits

This establishes multi-model coordination with observed effects in the actual engine. It does not establish a victory, better win rate than one model, competent full-game strategy, normal MCV openings, hidden-information play, or generality across maps. The action space is a bounded menu. Normal pathfinding, weapon targeting, harvesting, and legal placement are engine/helper behavior. Model prose is not authoritative evidence; accepted action IDs and subsequent game state are. Correlation is sufficient for this integration check, but is not a causal performance comparison.

## Live monitor validation

The local read-only monitor was checked in the browser against real game records: specialist proposals, coordinator selections, rejected orders, and their actual issue ticks. Historical live-01 shows all 50 issued orders; round 3 preserves the competing harvester/ranger proposals and GLM's selection. New coordinator responses are logged before plan validation so rejected plans remain inspectable.

A new 60-second actual game (`monitor-live-01`) completed 6 of 6 rounds with all four models, 16 correlated issued orders, 7 matching new actors, and 12 commanded combat actors observed moving. No controller failures or game-order rejections occurred. This run verifies integration after adding the response event; it does not measure strategic improvement.

Monitor tests cover partial JSONL writes, newly appended events, run traversal and junction escapes, local Host/Origin checks, methods and static-route allowlisting, and bounded-log truncation. The browser identifies truncated histories and read errors, and distinguishes rejected commands from pending game execution. Launcher smoke checks cover PowerShell parsing, service reuse, refusal to replace another listener, and exclusion of the provider key from monitor/browser environments.
A 45-second browser observation run (`monitor-live-02`) visibly advanced from round 1 to round 4 without reloading. Round 2 correctly showed a coordinator response rejected for competing infantry queues, with no game execution card claiming success. The final accepted rounds issued 8 correlated orders. A malformed local warmup response discovered before this run was fixed by applying the same supported constrained-JSON path to the readiness check; both local models and the full four-model startup then passed. Browser console inspection found no warnings or errors.