# ADR-052: Active documents and configurable request context

Date: 2026-12-04

Compression availability is superseded by [ADR-053](ADR-053-workspace-context-compression.md).

## Decision

Persist one active attachment source per authenticated principal. The panel exposes
an explicit document-question mode; follow-ups submit its source ID through the
existing read-only attachment path. Turning the mode off sends ordinary workspace
requests. There is no language-specific verb heuristic that silently interprets
system commands as document questions. Clearing and expiry remove the reference;
history is isolated by source and principal. A clear during inference cannot
recreate cleared history.

Document questions retain bounded question/answer pairs in the private attachment
database. The previous question helps retrieve excerpts for a follow-up. Previous
answers provide conversation context, not source evidence; current excerpts remain
authoritative. Source ownership, expiry and availability are revalidated after
inference. The model still receives no document-derived execution authority.

Settings offers 16,384, 32,768 and 65,536 tokens, with 32,768 as the initial default.
The persisted choice takes precedence over the CLI initial value. Local inference
receives the selected `options.num_ctx`; history assembly expands with this budget.
API inference uses the same setting as a local request budget. It cannot change a
remote provider's actual context window or override provider/model limits.

Usage is a conservative UTF-8 byte-based estimate with framing/headroom, explicitly
marked as an estimate rather than an exact tokenizer count. The shrink guard uses
current history/source estimates and recent persisted request measurements plus
output reservation. It rejects a smaller window that cannot hold known usage.
Changing the setting is atomic and blocked while a model task is active. It takes
effect without restarting the runtime; an already-running generation is not
resized. When the local size changes, a bounded empty-prompt preload reconfigures
Ollama immediately before the new setting is committed. Failure preserves the
previous persisted setting. API changes update the local budget without a paid
generation or preload request.

Before transport, the fully assembled request is checked, including system/date
instructions, history, source data and schemas. Capacity errors do not cause a
retry with silently discarded history. No summarization or semantic compression
is introduced; ordinary bounded recent-window selection remains explicit. The
compression button is disabled and says that compression is not available yet.

## Verification

Tests cover persistence, principal/source isolation, clear/expiry races, follow-up
history, secure-only settings routes, busy/shrink guards, actual local request
options, API budget enforcement and extended history. An opt-in live test compares
Ollama `/api/ps` context allocation after 16K, 32K and 64K requests. Native GNOME
layout and interaction remain a separate Ubuntu desktop check.
