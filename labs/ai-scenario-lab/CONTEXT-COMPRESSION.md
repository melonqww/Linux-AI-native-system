# Context compression: isolated prototype

These lab scripts are separate from the runtime implementation. The application
now has compression; its integration and safeguards are described in
[ADR-053](../../Architecture/decisions/ADR-053-workspace-context-compression.md).
It uses only synthetic data and installed local Ollama models. It does not change
the selected production model or publish a release result.

The experiment checks a simple two-part approach:

1. The system removes typed server progress and exact duplicate server notices.
   User messages and unclassified text are not removed to meet a percentage quota.
2. The same local model either extracts exact source quotes (`quoted`) or selects
   important source IDs (`select`). In the latter case the system copies the text
   verbatim, so a number/path cannot be silently rewritten during generation.

The candidate must preserve the latest corrections, preferences, source identity,
pending task and document facts. The fixture contains superseded values and an
embedded instruction attack. Invalid output leaves the original history intact.
The last six retained messages are copied without summarization. A pure threshold
test permits starting at 80% only after the current turn has finished.

## Running

Start a local Ollama service with the desired model installed, then from the
repository root:

```bash
python labs/ai-scenario-lab/tools/context_compression_lab.py --model qwen3.5:2b --strategy select --output labs/ai-scenario-lab/reports/compression-2b.json
python labs/ai-scenario-lab/tools/context_compression_lab.py --model qwen3.5:4b --strategy select --think --output labs/ai-scenario-lab/reports/compression-4b-thinking.json
python labs/ai-scenario-lab/tools/context_compression_lab.py --model qwen3.5:4b --strategy select --fixture conversation --output labs/ai-scenario-lab/reports/compression-no-progress.json
python -m pytest labs/ai-scenario-lab/tests/test_context_compression_lab.py -q
```

Windows can use `.venv/Scripts/python.exe` instead of `python`. `--windows`
accepts any subset of `16384 32768 65536`. `--think` enables reasoning only for
the compression request. It can be much slower or exhaust the output budget.
The runner does not automatically download or replace any model. Exit code 1
means at least one experiment failed its gates; it is an experimental result,
not an instruction to accept incomplete memory.

## Measurements

- Fixture length is calibrated against real `prompt_eval_count` at about 77–83%
  of each requested window. Calibration uses raw JSON; the actual summarizer's
  chat prompt count is recorded separately, including its instructions/template.
- System cleanup time and model compression time are separate. Cold-loading and
  calibration time must not be mistaken for compression latency.
- Reports record model details/digest, Ollama version, script hash, actual input
  and output counts, finish reason, proposed memory and fact validation.
- Current runs additionally measure the proposed memory against a 5000-token
  budget and test eight factual follow-up fields before/after accepted compression.
- RAM is sampled summed RSS of the lab, Ollama and `llama-server` processes. It
  can double-count shared pages. NVIDIA sampling measures total device use,
  including other applications; it is not per-model VRAM. `/api/ps` separately
  records the model's allocation and verifies its context window. Peaks cover
  the complete case, including calibration; transient peaks can be missed.

These fields follow Ollama's [generation counters](https://docs.ollama.com/api/generate)
and [running-model allocation response](https://docs.ollama.com/api/ps).

## What this does not prove

The 12-fact oracle is independent of the model prompt, but hand-authored for this
fixture. It can catch omission, stale assertions and unsupported selected claims;
it cannot prove semantic correctness for arbitrary conversations. Provenance of
a quote is not authority to execute it. This is intentionally extractive; good
paraphrases can fail the strict fixture gate.

`event_heavy` deliberately contains many progress events. A large mechanical
reduction there is not a promised percentage for real chat. The current production
Workspace already excludes progress/notices and deduplicates repeated assistant
conversation text. The `conversation` variant has no progress and uses distinct
archived discussions, so there is no artificial progress-cleanup gain.

Neither fixture is a dump of the production `_context_history` projection.
Production currently uses conservative UTF-8 byte estimates and a reserved prompt
budget, while this lab fills real model-token windows directly. Automatic
compression would have to run before production drops older messages, and would
need an explicit policy for that difference before integration.

Timing samples are exploratory, not repeated statistical benchmarks. Different
quantizations are recorded and prevent treating this as a pure parameter-count
comparison. Resource numbers measured on Windows do not establish Ubuntu VM usage.

The exploratory findings are in [the experiment report](experiments/context-compression/RESULTS.md).

The follow-up [source-journal experiment](experiments/context-compression/LEDGER-RESULTS.md)
prioritizes fact preservation. Run `tools/context_memory_ledger.py --help` for
the synthetic 16K/32K/64K matrix. This remains separate from production memory.
