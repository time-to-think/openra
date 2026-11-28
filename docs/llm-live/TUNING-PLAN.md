# Fine-tuning readiness for the local OpenRA team

## Current decision

Do not start fine-tuning from the present model outputs or update all four models together. The completed pilot separates functioning cooperation from unresolved queue-selection and strategy questions. First improve the baseline queue-choice structure and review economic and tactical decisions on additional held-out games. Fine-tuning remains an optional later step, not a requirement for demonstrating cooperation.

The active roles are economy `qwen2.5:1.5b`, production `qwen3:1.7b`, combat `llama3.2:3b`, and coordinator `qwen3:4b-instruct`. This plan does not launch training, inference, downloads, or cloud services. The completed six-run campaign is summarized below. It does not supply reviewed training targets or establish a general performance advantage.

## Completed feedback campaign (2026-11-29)

The experiment ran from commit `225081328e6125fbe522da6b71d094e56e3ac231`, with configuration SHA-256 `b218e1c4559428cf0228c0c6c580d9fddcf1da88a9fc97186ddc02960a11fd17`. The source report is `Support/llm-live/comparisons/local-feedback-20261129/report.json`. It compares three paired seeds on the same map against the normal opponent, with a 9,000-tick horizon and decision opportunities every 250 ticks.

| Seed | Multi-model endpoint | Observed new army / walls | Economy abstentions / rounds with choices | Production choices |
| --- | --- | ---: | ---: | --- |
| 104729 | Loss at tick 8,126 | 1 / 27 | 29 / 29 | Wall in 28 of 33 rounds; one tank choice. |
| 130363 | Unfinished at tick 9,001 | 33 / 0 | 36 / 36 | Infantry in 34 of 36 rounds; one jeep and one barracks choice. |
| 155921 | Loss at tick 7,376 | 25 / 1 | 29 / 29 | Infantry in 26 of 30 rounds; one jeep, one wall, and one barracks choice. |

The new-actor counts use the benchmark's common endpoint rules. A chosen unit need not have completed production, so proposal counts differ from observed new actors. The audit's latest state can occur after the benchmark endpoint and must not replace it in a paired comparison.

All three multi-model runs pass the four-role cooperation verifier. Across 99 multi-model rounds there were zero controller planning failures, 160 issued engine orders, and four engine order rejections. Across 51 single-model rounds there were 14 shared-production-queue conflicts and 79 issued orders. Two single-model runs stopped at the accumulated-failure limit before the common horizon; only seed 130363 has both modes pass the protocol checks. No model call failed, and no response-format rejection was recorded among the 447 calls.

The feedback mechanism is demonstrated, but successful correction is not guaranteed: the first baseline retained the queue-conflict error in later input and stopped after failures accumulated to three. A pending result does not reset this counter; observed progress without a failure resets it. Repeated feedback records are not additional unique failures.

Role-level interpretation:

- **Economy:** all 99 responses abstained, including 94 rounds with available choices and five empty menus. Availability does not establish that a purchase or deployment was necessary. Power, income, storage, and harvester adequacy require review before labeling an abstention wrong. The economy role's useful contribution remains unproven in this pilot.
- **Production:** wall preference is not universal. The first seed repeatedly chose walls while producing only one new combat unit and losing, whereas the other two seeds mostly chose infantry. Walls can be legitimate. Review the surrounding army, resources, and threat before assigning a negative strategic label.
- **Combat:** the role selected attack-move in all 70 rounds with a combat choice and abstained in the other 29 empty-menu rounds. The observed movement establishes execution. It does not show that the chosen target or timing was tactically good.
- **Coordinator:** it accepted the full set of offered specialist choices in all 99 rounds. This establishes communication and command execution, but does not demonstrate added value from rejecting, prioritizing, or resolving competing proposals.
- **Single baseline:** all 14 rejected plans conflicted on a production queue. The schema controls JSON and IDs but does not encode this cross-choice constraint. Improve menu structure or queue-aware choice validation/context before attributing this failure to a need for fine-tuning.

The pilot does not establish that four agents play better. The team used mixed model weights and more calls than the single Qwen baseline, two paired endpoints were incomplete, and no win was observed. Historical runs used different prompts and cannot serve as a controlled before/after estimate.

The final offline audit is `Support/llm-live/tuning-audit-campaign-20261129/`: **295 review candidates, zero gold examples**, from 447 distinct role/baseline responses. It excludes 14 illegal queue-conflict outputs, 94 empty responses with choices, and 44 empty-menu responses. Its 2,201,051-byte candidate file is below the 8 MiB cap, with no output-limit exclusions. Empty responses are excluded from this candidate set, not automatically judged wrong. Single-model effects remain outside the four-role verifier's scope.

## Historical evidence before the feedback campaign

| Recorded run | Decision rounds | Specialist responses | Coordinator plans written | Main observation | Last recorded result |
| --- | ---: | ---: | ---: | --- | --- |
| `local-only-02` | 12 | 36 | 12 | Production proposed concrete walls in all 12 rounds; economy abstained in all 12 despite available legal choices. | Unfinished; $10,600 remaining. |
| `local-only-demo-20261129` | 19 | 57 | 18 | Production proposed walls in 16 rounds; economy abstained in all 19 despite available legal choices. One round failed the shared-queue check. | `Lost`; $9,541 remaining. |

Both runs passed the existing cooperation verifier, which establishes correlated model responses, game commands, and observed effects. It does not rate strategy. The first run's observed new production was 11 walls. The second produced 15 walls, one barracks, one infantry unit, and one tank in the correlated evidence. Training these choices as automatically correct would risk reinforcing the same behavior.

The repeated wall selections were not simply the first menu entry: production selected the first entry in 0/12 rounds in `local-only-02` and 1/19 in the demonstration. A wall choice can be legitimate in context; the repeated pattern and lack of army replacement require review, not an automatic per-action negative label.

## Separate the failure classes

- **Format and menu compliance:** the local response schema restricts JSON fields, action IDs, and selection counts. These two runs contain no `model_response_rejected` events. The six-run feedback campaign also recorded no format rejection. There is currently no evidence that fine-tuning is needed merely to emit the required JSON.
- **Legality and live-state changes:** the demonstration's first production proposal and coordinator response competed for one building queue, and the game recorded one rejected order elsewhere. These cases belong in validation/error analysis, not positive targets. Stale actors or cash changes do not automatically imply poor strategy.
- **Strategy:** economy repeatedly chose no action even with choices available; production often selected walls instead of replacing combat losses. The recorded explanation can also misstate a unit's purpose. These are candidates for prompt clarification, better decision context, and expert correction.
- **Runtime:** earlier Qwen3.5 coordinator timeouts motivated the current model replacement. Latency, memory residency, and transport failures must be diagnosed separately. Training an output format does not establish a remedy for a runtime stall.

## Offline audit and candidate export

Run from the repository root, using a new output directory:

```powershell
node ./tools/llm-live/tuning-audit.mjs `
  --run ./Support/llm-live/runs/local-only-02 `
  --run ./Support/llm-live/runs/local-only-demo-20261129 `
  --out ./Support/llm-live/tuning-audit-review `
  --limit 200
```

`summary.json` separates menu/format exclusions, legality failures, runtime/freshness failures, per-role abstention, selected actions, observed outcomes, and response latency. `candidates.jsonl` contains bounded review candidates with the recorded observation, current role menu or specialist proposals, reconstructed previous decision, model choice, and separately stored execution evidence.

The initial audit output is `Support/llm-live/tuning-audit-initial-20261129/`. It contains 72 review candidates and **zero gold examples**. Empty responses are excluded: 31 economy responses had legal options, while 19 combat responses had no available action menu. The invalid production proposal and corresponding invalid coordinator plan are also excluded. Valid waiting behavior can be added later only after review; exclusion here does not mean waiting is always wrong.

Each exported candidate has `quality.gold: false`, `strategy_quality: "unreviewed"`, and `training_use: "human_review_only"`. `execution_label` means only:

- `verified_execution`: a correlated issued action has a subsequent matching production or combat observation.
- `unverified`: that execution/effect chain is not established, including proposals that the coordinator did not accept.
- `rejected`: the matching command or action was rejected by the game.

The single-model baseline is also exported for review. Its full menu and recorded prior feedback are retained. The existing cooperation verifier requires four roles, so baseline effects stay unverified by that verifier and `cooperation_verified` is null. The separate benchmark still counts actual baseline orders and game outcomes.

These are evidence labels, not strategy scores. Even a wall that was successfully built remains an unreviewed choice. Effects are matched by session, sequence, action, and recorded witnesses; they do not prove that the action caused a win.

The audit reads only the named run's game/model logs and latest state. It never reads credential files or calls a model. Input files are capped at 64 MiB each, a candidate at 64 KiB, candidate count at the chosen per-run limit, and total candidate JSONL at 8 MiB. It ignores incomplete trailing JSONL records, reports malformed/missing input, and refuses to overwrite an existing output directory. The export is a review format, not a ready-to-run SFT dataset.

## Quality and leakage gates

Before promoting any example, a reviewer must judge the choice using information available at that decision, identify acceptable alternatives, and write or approve a concise target explanation. Record the reviewer, reason, source session, model revision, and prompt version. A legal choice or coordinator acceptance alone is insufficient.

Keep `audit_outcomes_not_model_input` outside the training prompt. Future observations, later casualties, and final outcomes may support review, but must not leak into the model's historical input. A specialist must not receive the same round's coordinator answer as an input feature. The coordinator may receive the specialist proposals, as it does in the actual system.

Newer logs contain the actual `round_started.previous` input, including feedback. The exporter preserves it instead of reconstructing only the prior command. Historical logs without that field remain explicitly reconstructed.

Candidate IDs are local menu references, not permanent meanings. Retain the accompanying menu and verify any rewritten target against it. Do not teach the model that a bare ID always means a particular unit.

Split training, validation, and test data by whole game session (`split_group`), keeping all roles and nearby rounds from one game in the same partition. Also group duplicate runs and repeated scenario/seed variants when evaluating generalization. Randomly splitting individual rounds would let nearly identical states leak across the boundary. Deduplicate coordinator response/decision records and copied logs.

The historical logs do not pin the full system prompt, prompt/schema revision, or immutable model weights revision. The audit therefore marks its input reconstruction as such. Add those provenance fields to future data collection before claiming exact training reproducibility; also preserve scenario, seed, starting forces, opponent configuration, and run termination reason.

## Staged experiment decision

1. Preserve the completed pilot, then test queue-choice and decision-context improvements in a new campaign. Keep the role roster, scenario conditions, and budget fixed within that comparison. Separate prompt/context changes from model changes so the result can be interpreted.
2. Report both compliance and strategy indicators: valid-choice rate, queue conflicts, actual command acceptance, economy abstention with available options, repeated wall construction, non-wall production, replacement of losses, resource use, latency, and final result where observed. A finite run that never reaches a winner is not a win-rate sample.
3. Review concrete mistakes and successful alternatives on held-out games. If prompt/context changes remove the failure, keep that simpler intervention and do not train merely because training is available.
4. If the same strategic error persists across varied held-out cases, pilot one role. Production `qwen3:1.7b` is a possible pilot only if expert review confirms a repeated error across varied games. The mixed production patterns here do not justify training it immediately. Consider economy separately only after judging when abstention was actually wrong. Do not update four models at once.
5. Promote only reviewed targets into a separate training dataset. Evaluate the tuned role against the unchanged base role on untouched games and rollback if it regresses legality, latency, or useful in-game outcomes. The 150 fresh decision rounds across six runs (plus 31 historical rounds) remain a small, closely related collection and do not establish broad generalization.

## If a later training pilot is justified

Use the matching original trainable model checkpoint and tokenizer, pin their revisions, and keep the existing Ollama models intact for comparison. On the target RTX 4070 SUPER with 12 GB VRAM, measure a single-model adapter-training configuration after inference/game workloads have stopped. Do not infer training capacity from quantized inference-file sizes or assume that four simultaneously served models can also be trained together. No memory fit, training duration, or quality improvement has been established yet.

LoRA is a reasonable pilot method because it updates a smaller set of parameters while keeping base weights frozen; it does not remove the need for good targets and held-out evaluation. See the primary [Hugging Face PEFT LoRA documentation](https://huggingface.co/docs/peft/v0.22.0/package_reference/lora).

After review, convert approved examples to a supported conversational prompt/completion format and apply the matching chat template. Keep reviewer outcomes outside the input and supervise only the intended reply. The primary [TRL SFT Trainer documentation](https://huggingface.co/docs/trl/en/sft_trainer) describes supported data formats and training options. This plan intentionally does not prescribe untested hyperparameters.

Deployment requires a separately named local model and a compatibility check before substituting that one role. Ollama documents local Safetensors and GGUF import in its [model import guide](https://docs.ollama.com/import). No upload or publication is required for the local experiment.
