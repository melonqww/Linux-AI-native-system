# Main-chat attachments v1

The authenticated local transport exposes `POST /v1/attachments/prepare`,
`/status` and `/cancel`. The loopback HTTP bridge cannot ingest files.

`prepare` accepts `{"path":"/home/user/Documents/example.pdf"}` after explicit
native file selection. It stages and starts a bounded extraction job and returns
its snapshot, including `job_id`, `source_name` and `size_bytes`. Poll `status`
with `{"job_id":"..."}` until completed, partial or failed; a readable result
includes `source_id`. `cancel` accepts the same job ID.

The production runtime permits regular files under the home directory and rejects
symlinks, escaped roots, binary text and unsupported content. PDF, PNG/JPEG, UTF-8
TXT/Markdown and BOM-marked UTF-16 text share the existing worker bounds. OCR
requires installed tools/language packs; native PDF and plain text do not.

Submit `{"text":"Summarize this file", "attachments":[{"source_id":"..."}]}`
to `/v1/workspace/submit`. One resolved source per message is supported. The server
derives its filename, checks authenticated ownership, capability availability and
expiry, and rechecks the source after inference. Source IDs expire after 24 hours;
they are not a substitute for authentication. File content is data and cannot
grant tool or filesystem permissions. Legacy `{kind,name}` metadata alone remains
unreadable. The answer uses the selected local/API provider and source excerpts.

The original path stays in the frontend for default-application opening; it is not
passed as a semantic model argument. The composer retains failed submissions and
only clears accepted ones. External drag-and-drop is deferred.


## Active document and follow-up questions

`POST /v1/attachments/active` with `{}` returns `schema_version`, `source_id`
and `source_name` (null when none). `/v1/attachments/clear` with `{}` clears
only the caller's active reference and document history. A successfully accepted
source submission selects it as active. References survive runtime restarts but
remain principal-bound and expire with the source.

The panel shows an explicit document mode. While enabled, follow-ups send the
same `attachments:[{source_id}]`; while disabled, they use the ordinary chat/action
path. The server never guesses document mode from hardcoded action words.
Document question/answer history is bounded and isolated by source and principal;
the previous question informs retrieval, while prior answers are not evidence.
