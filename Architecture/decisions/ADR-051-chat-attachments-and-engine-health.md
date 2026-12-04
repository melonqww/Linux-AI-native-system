# ADR-051: Explicit chat attachments and separate antivirus engine health

Date: 2026-12-03

## Decision

The native GNOME file picker supplies explicit per-file consent for one chat
attachment. The runtime snapshots PDF, PNG/JPEG, TXT or Markdown through the
bounded document extraction worker. This uses separate private state from the
optional Settings document reader; selecting a file does not enable that reader.

Chat submits a principal-bound source ID rather than a path or claimed content.
The runtime resolves the source and answers through the currently selected local
or API text model using the existing source excerpt policy. This read-only path
does not enter action compilation or execute tools. Legacy attachment metadata
continues to mean unavailable input. Sources are revalidated before publishing an
answer, and model switching remains blocked by the active workspace run.

The composer shows extraction status, a removable attachment card and default-app
opening of the original local file. It clears the card only after successful
submission. External file drag-and-drop into a Shell actor is deferred: the GNOME
46 supported external DnD interface does not supply the complete drop/data flow
needed here. No Shell monkeypatch or clipboard interception is introduced.

ClamAV health is separate from module/rules version and scan results. A bounded,
authenticated Unix socket PING/VERSION probe reports engine availability, engine
version and signature database version/date. A recent timestamp is not proof that
the database is the latest upstream release or that every threat is detected.
Unknown, unconfigured and stale states remain explicit. Updating signatures is
outside this change.

## Verification boundaries

Controller, transport, workspace and presenter tests cover the source flow and
failure boundaries. Real GNOME rendering, portal selection, default-app opening
and a real clamd installation require a Linux desktop check. Existing published
Foundation laboratory results are not evidence for these new UI interactions.

Local verification on Windows: repository suite 955 passed, 62 skipped and 150
subtests passed; opt-in real OCR suite 53 passed, 3 skipped; the new attachment
journey passed with installed `qwen3.5:2b`. Panel static validation reports READY.
