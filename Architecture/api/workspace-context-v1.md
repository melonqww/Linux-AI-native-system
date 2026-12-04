# Workspace context settings v1

Authenticated local POST routes:

- `/v1/workspace/context/status` with `{}`;
- `/v1/workspace/context/update` with `{"context_tokens":32768}`;
- `/v1/workspace/context/compress` with `{}` (202, asynchronous).

Valid sizes are 16384, 32768 and 65536. The initial default is 32768. The response
contains `schema_version:1`, `context_tokens`, `choices`, `estimated_input_tokens`,
`reserved_output_tokens`, `required_tokens`, `estimate:true`,
`measurement:"conservative_estimate"`, `provider_scope:"local"|"api"` and `busy`.
Unmeasured values can be null. Estimates are conservative UTF-8 byte-based counts,
not tokenizer measurements. Recent measurements expire after 24 hours.

An update while a model session or workspace task is busy returns 409
`workspace_model_busy`. Shrinking below estimated input plus reserved output
returns 409 `context_too_small`; state is unchanged. Invalid choices return 400.
The loopback HTTP bridge returns 403 and does not advertise these capabilities.

Changing the local setting first preloads Ollama with an empty prompt and the new
`options.num_ctx`; subsequent requests also carry this value. A failed apply returns
503 `context_apply_failed` and preserves the previous setting. The API adapter
checks the same local budget without inventing an unsupported API context-size
field. A request that exceeds the budget fails before transport with
`context_window_exceeded`, without retrying after dropping history.

Responses also contain `compression` with `state: idle|running|completed|failed`
and a nullable stable `error` code. Successful compression reports conservative
`before_tokens` and `after_tokens`. Poll status until `running` ends; starting
while busy returns 409. No model calls run on the HTTP thread.

The shared selected local/API model selects original historical quotes. Short
user messages and constraint/correction-bearing user clauses are retained by
the server even if the model skips them. The last six eligible messages remain
uncompressed; source messages remain available in the chat under its normal TTL.
Memory is a chronological journal, not a promise that every earlier assertion is
still current. Original document contents and active-source ownership stay in
the attachment service and are not summarized into execution authority.

Automatic compression runs before a new turn's inference, never during an answer,
at approximately 80% of the conservative usable history budget, capped at 80%
of the selected window. System/current-input/output reservations can make this
earlier than 80% of the full window. Concurrent/awaiting tasks prevent a manual
start; a competing model session prevents an automatic start.

All model selection flags must be booleans of the expected length. The memory
copies quotes, source IDs, roles and kinds; it never accepts rewritten facts.
The memory cap is 5000 conservative estimated input units (UTF-8 bytes plus
framing), not 5000 measured tokenizer tokens. Overflow, invalid model output or
no reduction leaves the prior projection unchanged. Source evidence expires
under the workspace retention policy; compression cannot extend its TTL.
On successful commit old request usage measurements are invalidated. New
requests measure the compressed projection; shrinking remains subject to the
existing usage guard and any active-document context usage.
