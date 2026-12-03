# ADR-049: Commit API settings before publication and fetch catalogs outside locks

Status: accepted — 2026-12-03.

## Problem

API settings were mutated in memory before SQLite committed. A write/commit failure
could leave the running connection different from the persisted connection. Key
replacement also overwrote a URL-based vault slot before persistence succeeded.
Catalog HTTP requests held both the Workspace configuration lock and API settings
lock, making other model requests and settings reads wait for the remote service.

## Decision

Build candidate configurations without mutating the active object. Commit SQLite
first, then publish the candidate and increment an in-process configuration revision
under the settings lock. Storage failures return a redacted typed error and retain
the previous live configuration, enabled models and usable key.

Stage each connection's credential in a separate opaque vault slot. SQLite commits
the slot reference, not its secret. Failed persistence attempts remove the staged
entry; successful replacements clean up the old entry. Vault cleanup is best effort
because the OS vault and SQLite cannot form one transaction. A denied cleanup may
leave an unreferenced vault entry; it cannot become the active key. Old URL-based
slots remain readable and migrate on the next successful connection update.

Discovery uses a nonblocking single-flight gate. Capture the revision/key with a
brief Workspace readiness check, release the locks, fetch the catalog, then check
readiness and revision again before applying it. Existing-model sessions and
settings reads remain available while the service is slow. A busy Workspace or
changed configuration rejects the result without changing settings or credentials.
The gate releases on both success and failure.

This preserves the shared provider switch and generic compatible-API boundary from
[ADR-047](ADR-047-api-model-connections.md); it introduces no provider-specific routing.
The public response schema stays version 1, with additive typed error codes.

## Validation

Tests inject an SQLite failure after INSERT but before COMMIT for global settings,
individual/bulk model toggles, same-URL key rotation and URL replacement, using
both system and session credentials. They verify disk/live state, old-key inference,
restart state, cleanup and subsequent retry. Event-controlled network tests prove
that reads/model sessions complete before discovery is released, concurrent discovery
is rejected, and late responses do not overwrite intervening settings or active tasks.
Legacy credential migration is covered separately.
