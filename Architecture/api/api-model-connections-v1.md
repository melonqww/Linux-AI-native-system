# API model connections v1

One opt-in connection is configured in **Settings → Models** using a base URL and
API key. The URL must expose OpenAI-compatible `GET /models` and
`POST /chat/completions`; an arbitrary vendor key alone does not identify a protocol.
HTTPS is required except for HTTP on loopback. TLS verification stays enabled,
environment proxies and redirects are disabled, responses are bounded to 2 MiB.
The runtime sends the key only in the Authorization header. Error bodies and
credentials are never forwarded to the panel.

The authenticated IPC routes below reject loopback HTTP with
`403 secure_transport_required`:

| POST path | Body | Result |
|---|---|---|
| `/v1/api/settings` | `{}` or `{"enabled":true}` | Connection state, base URL, key-presence flag, storage mode and counts; never the key |
| `/v1/api/connect` | `{"base_url":"https://service.example/v1","api_key":"..."}` | Validates/fetches the catalog and saves confirmed configuration |
| `/v1/api/models` | `{"search":"text","offset":0}` | Page of 50 entries with per-model enabled flags, total/filtered counts and next offset |
| `/v1/api/models` | `{"name":"model-id","enabled":true}` | Updates one model, returns the requested catalog page |
| `/v1/api/models` | `{"all":true,"enabled":false}` | Updates all models, independent of current search |

An empty key on reconnect reuses an existing key only for the current connection's
exact normalized base URL. Switching URLs requires entering the key again, even if
an older OS-vault entry exists for that URL. Changing URL starts a new model selection; model IDs from the previous
URL are not enabled automatically. Fetching a catalog does not enable every model.
No model discovery requests are made until the user connects or refreshes explicitly.
Catalog size is bounded to 2,000 distinct IDs of at most 200 characters.

Secrets use an OS-backed keyring (Windows Credential Vault, Linux Secret Service,
or macOS Keychain). Unavailable/locked keyrings fall back to session memory, with
an explicit notice in Settings. There is no plaintext fallback in SQLite or
GSettings. After a session-key restart the connection remains configured but
unavailable until the user re-enters the key. The SQLite file contains only URL,
catalog, enabled IDs, global enabled flag, storage mode and an opaque credential
reference. Existing URL-based credential references remain readable on upgrade.

Settings are published in memory only after SQLite commits. Reconnecting stages
a new credential reference instead of overwriting the active key; a failed save
retains the old configuration/key and attempts to remove the staged credential.
Cleanup of obsolete vault entries is best effort; unreferenced entries are never
selected by the runtime. `503 api_settings_save_failed` reports persistence failure.

Catalog HTTP requests run outside both the Workspace and settings locks. The
current connection remains usable while discovery runs. Only one discovery runs
at a time (`409 api_connection_busy` for another). Before applying a response,
the runtime checks Workspace readiness again and compares the configuration
revision. Intervening settings changes cause `409 api_settings_changed`, so a late
response cannot overwrite them. An active task/source session causes the existing
`409 workspace_model_busy`. No key or catalog is published in either case.

Enabled API models join installed Ollama completion models in
[`/v1/workspace/models`](workspace-model-selection-v1.md). API identities include
a hash of the connection URL, so equal model names at different endpoints cannot
reuse a previous selection. The chat picker paginates and displays provider labels;
`active_model_display_name` is distinct from the stable selection identity.

A shared provider switch serves classification, routing, argument checks, compile,
chat, summaries and read-only OCR/page questions. Ollama and API transports use
the same semantic core. An API selection does not require Ollama readiness.
Changing settings, key, enabled models or active model is blocked during a
Workspace task/approval or a reserved source-question session. Disabling an active
model makes it unavailable; there is no implicit fallback to another model/provider.

Successful catalog access means the configuration can attempt inference. It does
not verify billing, model-level permissions, tool support or JSON support. Generation
errors remain errors, including incompatible request parameters and incomplete
responses. This version supports text chat-completions, not every native vendor
protocol, vision, embeddings or streaming. Laboratory Foundation results remain
specific to the previously tested local model.

Validation uses deterministic compatible-API responses for the complete semantic
stages, settings, selection and source questions. Public OpenCode catalog probing
returned HTTP 403 in the development environment; no successful public inference
is claimed. Actual GNOME rendering and live authenticated provider checks remain
separate verification steps.
