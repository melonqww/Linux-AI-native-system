# Context compression experiment results

Date: 2026-12-04. Status: experimental; not connected to production.

The project default is `qwen3.5:2b`. The last supplied Ubuntu screenshots also showed Qwen 3.5 2B; the current VM selection was not remotely inspected. These experiments ran on the Windows host using installed local models, not inside Ubuntu.

## Latest no-progress experiment

The model selected source IDs; the system copied the corresponding text verbatim. A generic correction example was added after earlier failed trials. No expected fixture answers were given to the summarizer. Each row is one seed-7 exploratory run, not a statistical reliability estimate.

| Model | Window | Actual raw input | Facts | Stale claims | Accepted | Compression time |
|---|---:|---:|---:|---:|---|---:|
| qwen3.5:2b | 16K | 13254 (80.9%) | 12/12 | 0 | yes | 2.38 s |
| qwen3.5:2b | 32K | 25692 (78.4%) | 10/12 | 0 | no | 4.49 s |
| qwen3.5:2b | 64K | 52140 (79.6%) | 10/12 | 0 | no | 8.96 s |
| qwen3.5:4b | 16K | 13254 (80.9%) | 12/12 | 1 | no | 5.06 s |
| qwen3.5:4b | 32K | 25692 (78.4%) | 12/12 | 2 | no | 9.67 s |
| qwen3.5:4b | 64K | 52140 (79.6%) | 11/12 | 1 | no | 22.36 s |

The accepted 2B/16K result contained 297 raw memory tokens; all eight factual follow-up fields were correct both before and after compression. Rejected rows retained the original history. At 2B/32K ten required facts survived but ten irrelevant passages were also selected; at 2B/64K the language and project-name facts were lost. The 4B outputs retained stale statements after explicit corrections; its 64K result also lost the language preference.

The no-progress fixture had **0% mechanical removal**. This is intentional: cleanup does not delete arbitrary conversation to satisfy a 60% quota.

## Memory measurements

| Model | Window | Peak summed RAM RSS | Model VRAM allocation | Peak total GPU use |
|---|---:|---:|---:|---:|
| qwen3.5:2b | 16K | 2.22 GiB | 2.41 GiB | 4.38 GiB |
| qwen3.5:2b | 32K | 2.22 GiB | 2.62 GiB | 4.60 GiB |
| qwen3.5:2b | 64K | 3.03 GiB | 3.06 GiB | 5.04 GiB |
| qwen3.5:4b | 16K | 3.36 GiB | 3.38 GiB | 5.36 GiB |
| qwen3.5:4b | 32K | 3.85 GiB | 3.91 GiB | 5.90 GiB |
| qwen3.5:4b | 64K | 5.98 GiB | 4.97 GiB | 7.06 GiB |

RAM includes the lab, Ollama server and llama-server runners and may double-count shared pages. GPU peaks include desktop and other applications and cover calibration plus inference, not only compression. Model allocation is the separate Ollama `/api/ps` measurement. Sampling can miss transient peaks.

The models are not quantization-matched: 2B reports 2.3B parameters / Q8_0, while 4B reports 4.7B / Q4_K_M. Results cannot be attributed solely to parameter count.

## Other trials

- The event-heavy fixture allowed about two-thirds of serialized bytes to be removed by typed progress cleanup. Current Workspace already excludes those progress messages, so this is not a promised real-chat reduction.
- Initial quote extraction could retain stale statements, include irrelevant passages or produce invalid source bindings. Those outputs were rejected.
- Enabling reasoning with a 4000-token output cap did not make the process reliable. All 2B reasoning runs exhausted that cap without valid final JSON. The 4B reasoning runs succeeded on 16K and 64K but failed at 32K.

  qwen3.5:2b, 16K: 44.03 s, JSONDecodeError. Reasoning trials did not include the later follow-up QA gate.
  qwen3.5:2b, 32K: 45.61 s, JSONDecodeError. Reasoning trials did not include the later follow-up QA gate.
  qwen3.5:2b, 64K: 48.64 s, JSONDecodeError. Reasoning trials did not include the later follow-up QA gate.
  qwen3.5:4b, 16K: 42.20 s, accepted by the 12-fact oracle. Reasoning trials did not include the later follow-up QA gate.
  qwen3.5:4b, 32K: 64.93 s, JSONDecodeError. Reasoning trials did not include the later follow-up QA gate.
  qwen3.5:4b, 64K: 68.72 s, accepted by the 12-fact oracle. Reasoning trials did not include the later follow-up QA gate.

Preliminary v1/v2 resource numbers were excluded: early RAM sampling omitted llama-server, and subsequent GPU sampling was contaminated by leftover lab runners. The sampler and cleanup were corrected before v3/v4. All owned servers/runners were unloaded and stopped after the final measurements.

## Verification and limits

- 14 isolated unit tests cover the safe turn boundary, 80% threshold, user-message preservation, source evidence, corrected facts, refusal text, fake authorization, duplicate IDs, rollback, the exact 5000-token memory boundary and unverified allocation.
- The oracle knows twelve hand-authored fixture facts. Passing it is not a proof that arbitrary conversation memory is complete or semantically safe. An extra legitimate fact can fail the deliberately strict precision check.
- Token calibration is based on raw JSON; real summarizer/recall chat token counts are stored separately. Both fixtures are synthetic and bypass the production byte-estimated history projection.
- Before integration, compression must run before history is dropped, protect authoritative task/document references outside the model, handle contradiction updates explicitly, and survive more diverse/repeated conversation fixtures.

## Artifacts

[Reproduction guide](../../CONTEXT-COMPRESSION.md) and [compact metrics](metrics.json). Full synthetic raw reports remain local under `labs/ai-scenario-lab/reports/` (gitignored). No production settings, model selection or compression button were changed by this experiment.
