# OpenRA ONNX Arena Contract

A submission is a single self-contained `.onnx` file evaluated on the CPU. An ONNX graph supplies scores and a macro embedding to the selected Red Alert controller.

## Graph interface

Export a model with ONNX IR version 8 and opset 17 in the default domain. Set the following string entries in the model metadata.

| Key | Value |
| --- | --- |
| `openra.format_version` | `1` |
| `openra.architecture` | `ra-g8-v1`, `ra-g8-postcontact-v1`, `ra-g8-postcontact-reinforce8-v1`, `ra-g8-postcontact-floor-ppo-v1`, `ra-g8-postcontact-floor-ppo-endgame-v2`, `ra-g8-postcontact-floor-ppo-mixed-v1`, `ra-g8-postcontact-floor-ppo-mechanized-v1`, `ra-g8-postcontact-floor-ppo-vehicle-floor-v1`, or `ra-g8-postcontact-floor-ppo-exit-ore-scout-v1` |

Use the following input and output names. Each tensor is float32 with a fixed shape `[1, width]`, including the batch dimension. Every head listed for the chosen architecture is required. The post-contact profiles share the `postcontact` head. The floor PPO profiles add the floor head.

| Head | Input (width) | Output (width) | Logit order |
| --- | --- | --- | --- |
| Macro | `macro_obs` (31) | `macro_logits` (10) | Produce `e1`, `e2`, `e3`, `harv`, `apc`, `ftrk`, then wait, target army, target barracks, target factory |
| Tactics | `tactics_obs` (72) | `tactics_logits` (3) | Attack, defend, regroup |
| Factory | `factory_obs` (69) | `factory_logits` (2) | Army, factory |
| Terrain | `terrain_obs` (69) | `terrain_logits` (3) | Skip, near, approach |
| Fog | `fog_obs` (70) | `fog_logits` (3) | Keep, scout, investigate |
| Post-contact | `postcontact_obs` (12) | `postcontact_logits` (3) | Attack, regroup, rescout |

Provide `macro_embedding` with width 64 as another output of `macro_obs`. The controller prepends that embedding to the local feature vectors for tactics, factory, terrain, and fog. Each output must structurally depend on its own head's input only. The graph receives the complete `*_obs` vector for each head, so the controller does the embedding handoff between calls. An optional `<head>_value` output has shape `[1, 1]` and may carry a critic prediction. Play uses the logits and picks the first maximal legal action.

Use the source feature builders as the reference for encodings, normalization, and feature order. The macro head follows [`features`](../model_arena/policy/macro.py), tactics and factory follow [`tactical_options` and `factory_option`](../model_arena/policy/tactics.py), terrain follows [`Fortification.orders`](../model_arena/policy/fortification.py), fog follows [`FrontierMemory.options`](../model_arena/policy/frontier.py), and post-contact follows [`PostContact.decide`](../model_arena/policy/postcontact.py).

## Reinforcement profile

The ONNX-only `ra-g8-postcontact-reinforce8-v1` architecture runs the stock post-contact controller, then applies the [fixed reinforcement rule](../model_arena/policy/reinforcement.py). The first visible non-air enemy actor enables the rule for that side until the match ends. With fewer than eight armed ground units and at least 100 credits in cash plus resources, the controller can append one rifle infantry (`e1`) production order. The packet must have fewer than 64 orders. The rule selects the lowest actor ID among idle Infantry queues that can build `e1` and whose actor has no outgoing order. Any existing `e1` production order on an otherwise eligible Infantry queue suppresses the addition.

The profile is selected by the architecture metadata and requires a runner that recognizes that identifier. Older arena versions reject it as unsupported.

## Learned reinforcement floor profile

The ONNX-only `ra-g8-postcontact-floor-ppo-v1` profile runs the stock post-contact controller with a learned reinforcement target. At the first playable observation with a visible non-air enemy, it passes four float32 features to `floor_obs` (width 4). In order, these are the armed ground unit count divided by 8, cash plus resources divided by 2000, observed tick divided by 12000, and the number of Infantry queues that can build `e1` divided by 3. Each feature is clipped to [0, 1]. The queue feature includes busy queues.

The controller latches the first maximum of `floor_logits` (width 3), ordered as targets 8, 4, and stock dispatch. For targets 8 and 4, the dispatch rule above uses the chosen target as its armed ground unit threshold. The stock choice and games without visible ground contact use stock dispatch.

The graph must implement the floor head as one `Gemm` with `transB=1`, input `floor_obs`, inline float32 weights of shape [3, 4], and inline float32 bias of shape [3]. The floor head parameters and output are exclusive to the floor head. The profile has no floor value port.

## Endgame search profile

Selecting `ra-g8-postcontact-floor-ppo-endgame-v2` applies [endgame search](../model_arena/policy/endgame.py) to the same floor PPO graph. A copy of a floor PPO model can opt in by changing only its `openra.architecture` metadata value. The existing architecture retains its behavior.

At or after tick 4800, with at least four armed ground units, one available scout checks last-known enemy structures and enemy-side terrain that is overdue for another look. Eight armed units allow a second separated scout. Both use locally observed passable terrain and stay under the original controller while near an armed enemy or assigned an attack. At or after tick 6000, up to two nearby idle units can attack a visible unarmed structure or construction vehicle if its health has held steady for 144 ticks and the baseline army has no attack assigned to it. The controller retains production and harvesting orders and uses the normal match tick limit, victory rules, and fog-limited observations.

## Experimental mixed infantry profile

Selecting `ra-g8-postcontact-floor-ppo-mixed-v1` uses the same floor PPO graph and retains its original macro orders. When the reinforcement floor appends an E1 rifle infantry order, the profile substitutes one E2 grenadier if the selected queue can build E2, the side has at least 150 credits in cash plus resources, and it owns at least four E1 and fewer than four E2. A copy of a floor PPO model can opt in by changing its `openra.architecture` metadata. This experimental profile requires a compatible arena launcher.

## Experimental mechanized infantry profile

Selecting `ra-g8-postcontact-floor-ppo-mechanized-v1` uses the same graph and the mixed infantry rules above with two additional conditions. The side must have seen a visible enemy construction yard, barracks, war factory, refinery, power plant, advanced power plant, service depot, or radar dome at least once. Each substitution also requires an armed Mobile Flak or tank that the side owns and that can move and attack. The sighting persists for that match even after the building leaves visibility.

## Experimental vehicle floor profile

Selecting `ra-g8-postcontact-floor-ppo-vehicle-floor-v1` uses the same floor PPO graph. The controller remembers the largest number of armed enemy armored vehicles visible together during the match. Its target is that count plus two. Once the side owns a war factory and has a Vehicle queue, a supplemental reinforcement goes toward Mobile Flak while the side has fewer armed, mobile Mobile Flak units than the target. The controller needs at least 600 credits and an idle Vehicle queue that offers Mobile Flak. It chooses the lowest eligible actor ID among those without a primary order. If none qualifies, it withholds the supplement. Without an operational factory or once the target is met, the mixed infantry rules apply. Primary orders retain their original priority.

## Experimental exit clearing and ore scouting profile

Selecting `ra-g8-postcontact-floor-ppo-exit-ore-scout-v1` uses the vehicle floor profile as its base. When a completed vehicle has waited 96 ticks and a movable harvester blocks an observed factory exit, the controller can send the harvester to a nearby reachable cell. After 512 ticks with no visible harvestable ore, it can send one available armed ground unit toward locally observed frontier terrain. It retains active attacks on visible targets and avoids nearby armed enemies. If the scout exposes ore, it can direct an idle or stationary harvester there unless it already has an order or occupies a factory exit.

## Supported graphs

Use `Gemm`, `MatMul`, `Add`, `Tanh`, `Relu`, and `Identity` with finite float32 parameters embedded in the file. The runtime validates fixed tensor shapes and graph operations before inference. The file limit is 4 MiB, with at most 128 nodes, a maximum tensor width of 512, and a budget of 2 million scalar operations. The graph can vary its hidden widths, layer counts, or allowed activations while preserving the declared interface. For example, the [native smoke test](../model_arena/tests/arena_smoke.py) uses a ReLU macro embedding with `MatMul` and `Add` heads.

Follow the [arena setup and match instructions](model-arena.md) to install support and try an exported model.
