# ADR-047: User-managed API models and a shared semantic provider

Status: accepted — 2026-11-30.

Users need URL/key connections, selective model visibility and a single chat model
picker. OCR and page questions must follow the same model selection as actions.

Extract the existing semantic stages into a common provider core. Keep Ollama and
OpenAI-compatible chat-completions as independent transports. A stable shared
provider switch is passed to compiler, turn router and Workspace, preventing a
chat-only provider change that leaves action interpretation on Ollama.

Persist connection metadata and enabled IDs locally, with credentials in OS keyring
or explicitly session-only memory. Never persist keys in GSettings/SQLite. Model
identities bind to the connection URL. API lifecycle readiness is independent of
local Ollama; catalog access is not represented as verified generation access.
Block configuration during active tasks and source questions, with no automatic
provider fallback. Catalogs are paginated to respect authenticated IPC frame limits.

The first implementation is one connection to an OpenAI-compatible API. Additional
native protocols and multi-profile management can be added behind this boundary.
See [the contract](../api/api-model-connections-v1.md) for endpoints and limits.
