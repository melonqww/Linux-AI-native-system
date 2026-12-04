# AI-native Linux System

**A local AI assistant for Ubuntu Desktop that turns natural-language requests into controlled system actions.** A GNOME panel connects the user to a modular Python runtime. The model interprets requests; the runtime validates plans, permissions, approvals, execution, and results.

**English** · [Русский](README.ru.md)

Most architecture documents, ADRs, module guides and laboratory notes are written in **Russian**. This English README provides a self-contained overview of the design, features, setup, evidence and limitations. The short [Russian README](README.ru.md) is an entry point to the technical documentation. Some newer contracts and experiments are also available in English.

[See the tested scenarios](labs/ai-scenario-lab/README.md) · [Explore the architecture](Architecture/AI-native-Linux-v0.1-концепция.md) · [Install the GNOME panel](apps/desktop-panel/gnome-extension/README.md)

> **Project status:** portfolio MVP for Ubuntu Desktop 24.04 LTS with GNOME. The core and main user flows have been exercised on Ubuntu. The detailed 117-case AI Scenario Lab campaign was run on Windows.

**On this page:** [Workflow](#see-the-system-in-one-task) · [Features](#what-is-built) · [Architecture](#how-the-components-fit-together) · [Models and memory](#models-context-and-memory) · [Setup](#install-and-run) · [Evidence](#verification-and-evidence) · [Limits](#current-limits-and-remaining-work)

## Desktop preview

![AI-native Linux workspace panel on Ubuntu Desktop](docs/assets/screenshots/desktop-workspace.png)

The Ubuntu VM captures show the GNOME panel before a model task is completed. The full gallery also covers app management and installation. [Browse all interface screenshots](docs/SCREENSHOTS.md).

| Settings and accent colors | System monitor |
|---|---|
| ![Notification preference and accent color choices](docs/assets/screenshots/settings-accent.png) | ![System status and resource gauges](docs/assets/screenshots/system-overview.png) |

![Security Center scan controls and partial result](docs/assets/screenshots/security-scan.png)

## See the system in one task

The [copy-approved laboratory scenario](labs/ai-scenario-lab/scenarios/04-copy-approved.json) exercises this two-turn flow against the production backend inside an isolated virtual computer:

1. **“Find all PDF files on my computer.”** The system searches only enrolled, permitted storage and presents the results.
2. **“Copy them to the Mathematics folder on the Desktop.”** The system resolves “them” from the previous result, prepares a copy plan, asks for approval, and executes only after approval.

The local model proposes intent. It cannot run shell commands or approve its own actions. The runtime decides which operations exist, checks their arguments and permissions, and records the outcome.

```mermaid
flowchart LR
    U[User] --> P[GNOME panel]
    P --> W[Workspace runtime]
    W --> I[Intent Compiler]
    M[Selected Ollama or API model] --> I
    I --> G[Permission Gateway]
    G --> O[Execution Orchestrator]
    O --> D{Approval required?}
    D -- No --> X[Capability modules]
    D -- Yes --> A[Preview and approval]
    A --> X
    X --> T[Result and Task Ledger]
```

Read-only actions can proceed without the approval step. Changing actions require a preview and a one-time user decision.

## What is built

| Area | Current implementation |
|---|---|
| Desktop experience | Native [GNOME Shell extension](apps/desktop-panel/gnome-extension/README.md) with a workspace, task progress, approvals, system health, notification preferences, and selectable accent colors. |
| AI and routing | [Intent Compiler](services/intent-compiler/README.md) uses the selected Ollama or OpenAI-compatible API text model, with operations supplied by the runtime [Capability Registry](services/capability-registry/README.md). |
| Documents and files | Metadata and indexed-content search, PDF extraction, file inspection, and approved copy, move, rename, trash, and folder creation. |
| System services | Read-only [system monitoring](modules/system-monitor/README.md), bounded update checks, and on-demand module workers. |
| Security Center | Local file scans, findings, Ubuntu posture checks, reversible quarantine with separate approval, and separate ClamAV engine/database health. See its [module overview](modules/security-center/README.md). |
| App management | Snap-based catalog with confirmed install/remove, download progress, pause/resume/cancel, restart recovery and snapshot backup/restore. The [software manager](modules/software-manager/README.md) uses the snapd Unix API. |
| Accountability | [Permission Gateway](services/permission-gateway/README.md), server-owned execution plans, containment checks, and a persistent [Task Ledger](services/task-ledger/README.md). |
| OCR documents | An opt-in [local document reader](Architecture/api/document-ocr-v1.md) extracts PNG/JPEG and PDF text, including images on native-text PDF pages. Questions use selected source excerpts with page references. |
| Chat attachments | Native selection of one PDF, PNG/JPEG, TXT or Markdown file, extraction status, removal and default-app opening. An explicit active-document mode supports follow-up questions using the selected text model. |
| Public pages | An opt-in reader in Settings fetches one explicit public HTML/plain-text page and answers questions through the selected text model with a source link. No login, forms or JavaScript execution. See the [contract](Architecture/api/web-reading-v1.md). |

## How the components fit together

The project is a user-space AI layer for an existing desktop installation. Its main engineering concern is the boundary between language interpretation and execution: a model proposes intent, while services own resources, permissions, task state and side effects.

| Component | Responsibility |
|---|---|
| GNOME panel | Collect input, display progress/results and present approval decisions over authenticated local Unix IPC. |
| Workspace runtime | Keep visible conversation and run state, route chat versus actions and connect references to previous results. |
| Capability Registry | Validate module manifests, resolve dependencies, respect enable/disable settings and publish available capabilities and input contracts. |
| Intent Compiler | Turn the current request into a bounded structured proposal using the selected provider and available operation definitions. |
| Permission Gateway and Orchestrator | Validate plans and arguments, apply trusted policy, request approvals, execute steps and record outcomes. |
| Module workers | Implement specific capabilities such as search, file operations, monitoring, app management and security scans. |
| Storage and Task Ledger | Keep indexed metadata/content, result collections, execution records and safe recovery checkpoints. |

Modules declare their own capabilities and permissions. Disabling a dependency removes dependent capabilities from the catalog. Adding a model does not add filesystem permissions or new operations.

For a request such as “copy them”, the runtime resolves a server-owned result collection. It does not ask the model to reconstruct filenames from its last answer. The result can be reused while the runtime still validates access and the changing operation.

Downloads, app installs and scans have task lifecycles independent of rendering the panel. Cancellation, recovery and continuation depend on the operation and its safe checkpoints. They do not provide a general rollback mechanism for arbitrary changes.

### Reading a document or public page

Source questions follow a read-only path. The runtime prepares a bounded source, selects excerpts relevant to the question and asks the current text model to answer from those excerpts. Answers include source/page references. Source text is untrusted data and cannot become an instruction for the action executor.

File selection supplies consent for that preparation only. Active sources and their question history are scoped to the authenticated principal. Follow-ups reuse the source; turning document mode off returns to ordinary chat/tasks. Closing or expiring a source removes its active reference.

OCR runs locally and handles installed English/Russian language packs automatically. It extracts text, rather than the general visual meaning of an image. Document questions can use either the local model or the configured API provider. With an API model selected, the selected source excerpts are sent to that service for inference.

## Safety boundaries

- The model receives a published operation catalog and returns structured proposals; it has no direct shell, `sudo`, or D-Bus access.
- The server checks operation schemas, trusted context, permissions, risk, and available handlers before execution. A changing operation uses a preview and one-time approval.
- File access is limited to permitted resources. Copying rechecks sources before commit and handles failures without silently reporting success.
- The GNOME panel talks to the local runtime through authenticated Unix IPC. The loopback HTTP bridge is limited to read-only operations.

These are implementation boundaries, not a guarantee that every possible request or host configuration has been tested. Design decisions and contracts are linked in the [architecture documentation](Architecture/AI-native-Linux-v0.1-концепция.md).

## Models, context and memory

The default local text model is **`qwen3.5:2b`** through Ollama. The panel can select other installed text models; the default is not mandatory for every deployment. The selected provider is shared by chat, semantic routing, intent interpretation and source questions. Selection is persisted and blocked while a task or approval is pending.

For remote inference, Settings accepts an **OpenAI-compatible base URL and API key**. It retrieves the service's model catalog and offers search, individual switches and enable/disable all. Enabled API models appear beside local models in the chat picker. Catalog access does not establish that generation is available; an arbitrary provider key is not automatically compatible with this protocol.

Credentials use a supported OS-backed keyring when available, with a session-only fallback. Keys are not stored in the ordinary settings database. Local and API inference share the same operation and permission boundaries: selecting a more capable model does not bypass approval.

Memory has separate purposes and lifetimes:

- **Workspace history:** local SQLite storage with default 24-hour retention. Only a bounded recent selection is sent to the model; stored history is not the same as its current input window.
- **Task context:** server-owned references to active results and the last destination support follow-up operations without treating old chat as fresh authorization.
- **Document context:** an active source and bounded source-specific question/answer history support repeated questions. Relevant excerpts are selected again for each question.
- **Task Ledger:** terminal activity is retained for seven days by default. Active, approval-waiting and interrupted work has separate lifecycle handling.

Settings offers **16K, 32K and 64K** context sizes, initially 32K. A local Ollama change preloads the model with the new window and verifies its reported allocation. A failed change preserves the previous setting. For API providers this is a local request budget, not a way to enlarge a remote model's actual window.

Usage is a conservative estimate rather than an exact tokenizer count. History assembly leaves room for instructions, current input and output; shrinking below known estimated usage is blocked. The assembled request is checked before inference. Current history handling selects a recent window; it does not automatically summarize everything omitted from that window.

**Context compression is available in Settings and runs automatically between turns near the usable history limit.** It keeps recent messages intact and stores older selected quotes with provenance, while protecting short user instructions and constraint-bearing clauses. It uses the selected local/API model; original chat messages remain under their normal retention policy. Invalid or oversized candidates preserve the previous memory. Small models can still miss or misread facts: see the [compression experiments](labs/ai-scenario-lab/CONTEXT-COMPRESSION.md) and [runtime decision](Architecture/decisions/ADR-053-workspace-context-compression.md). There is no general long-term preference memory yet.

The panel supports Russian and English through discoverable translation catalogs. Model instructions stay in English, request the user's language and include the runtime's current date, time and timezone.

## Verification and evidence

The latest published Foundation campaign, run on Windows with local `qwen3.5:2b`, passed **117/117** checks across seeds 7 and 19. It includes three gates, 72 scenario attempts, and 42 multi-turn journeys. The [sanitized result](labs/ai-scenario-lab/public-evidence/foundation/20260927T153344.724638Z.json), [result table](labs/ai-scenario-lab/public-evidence/README.md), and [full history](labs/ai-scenario-lab/LAB-HISTORY.md) preserve both passing and earlier failing runs. Raw prompts and traces stay local.

The regular repository tests run on Windows and Ubuntu 24.04 in [GitHub Actions](.github/workflows/ci.yml). The Ubuntu checks cover the core and Linux-specific integrations; the full live-model campaign above was performed on Windows. Main user scenarios have also been exercised on Ubuntu, without an equivalent exhaustive campaign there.

The laboratory uses synthetic resources and isolated virtual-computer scenarios to exercise the production backend. It covers single requests, multi-turn journeys, approvals, unavailable resources and failure/recovery cases. Published outcomes include earlier unsuccessful runs, preserving evidence of both failures and improvements.

| Check | What it establishes |
|---|---|
| Unit and contract tests | Deterministic behavior of validation, policy, storage, workers and service boundaries. |
| Live-model scenarios | Whether a specific installed model completes specified tasks through the backend. |
| Real OCR and ClamAV integration | Behavior with actual local tools beyond mocked transports. |
| GNOME desktop smoke | Native panel construction, file portal, default-app opening and interaction in the target session. |

The Foundation result does not establish that every later feature, model or GNOME build passed that campaign. New API, attachment and context features have their own checks; current desktop validation and a real external API generation check remain separate work.

## Current limits and remaining work

- The primary desktop target is Ubuntu 24.04 with GNOME. Final validation of the latest native panel and a release tag remain pending.
- API support covers the OpenAI-compatible protocol, not every provider's native API. External generation requires working credentials and access to that model.
- Chat supports one active document at a time. External file drag-and-drop is deferred. OCR does not reliably reconstruct arbitrary charts, handwriting or complex table structures.
- Public-page reading requires an explicit URL. Authenticated browsing, interactive forms and JavaScript-driven site control are not implemented.
- Search covers enrolled, permitted and indexed resources. Missing or inaccessible coverage is not proof that no matching file exists. Largest-file ranking is implemented; duplicate grouping remains future work.
- Recovery is operation-specific. General undo, systemd/journal diagnostics and saved desktop workspaces are outside the current release scope.
- Security Center provides bounded scans and posture checks. It is not a complete real-time endpoint protection product; automatic ClamAV signature updates are outside its implemented scope.
- The gallery needs current model-selection screenshots and a completed model task. Existing captures do not demonstrate every recent feature.

See the [release scope and gates](Architecture/AI-native-Linux-v0.1-концепция.md) and [future capabilities](Architecture/product/future-system-capabilities.md). The [model selection contract](Architecture/api/workspace-model-selection-v1.md), [API connection contract](Architecture/api/api-model-connections-v1.md) and [attachment contract](Architecture/api/chat-attachments-v1.md) describe their implemented boundaries.

## Install and run

### Ubuntu desktop

Use Ubuntu Desktop 24.04 LTS with an active GNOME session, Python 3.12+ with `venv`, and the GNOME extension/schema tools. If Python environment creation is unavailable:

```bash
sudo apt install python3-venv
```

Clone the repository and run the panel installer:

```bash
git clone https://github.com/melonqww/Linux-AI-native-system.git
cd Linux-AI-native-system
bash apps/desktop-panel/gnome-extension/install.sh
```

The installer creates a separate runtime Python environment, installs dependencies, installs/restarts the systemd user service, copies the extension and compiles its settings schema. Panel files are validated before the extension is enabled. If the Shell session does not load updated code, sign out and back in.

The runtime runs as the desktop user, with state under `${XDG_DATA_HOME:-~/.local/share}/ai-native-linux`. It does not need a terminal to stay open. Check the service with:

```bash
systemctl --user status ai-native-linux-runtime.service
journalctl --user -u ai-native-linux-runtime.service -n 100 --no-pager
```

The [runtime guide](deployments/systemd/README.md) covers configuration and recovery; the panel's [troubleshooting guide](apps/desktop-panel/gnome-extension/TROUBLESHOOTING.md) covers GNOME-specific failures. Both are primarily in Russian.

### Choose a model and try a task

Use an existing local Ollama installation, or accept the panel's provider/model setup prompts. Downloads require the user's decision. Click the model name beside the send button to select an installed text model. For remote inference, configure the compatible URL/key in Settings and enable the models you want in the same picker.

Start with a read-only system-status request. For a file workflow, use a permitted indexed folder, ask for matching PDFs and request a copy of the returned results. Inspect and approve the changing action in the panel. Model quality and intent interpretation vary; laboratory outcomes apply to their recorded configuration.

For document questions, use **+**, wait for extraction and send a question. The active-document control keeps subsequent questions tied to that source. Turn the mode off for ordinary system tasks, or close the document to clear its active reference.

### Optional local tools

Native PDF text and plain text do not need Tesseract. For image OCR and scanned PDFs, install the system tools and Russian language data:

```bash
sudo apt install tesseract-ocr tesseract-ocr-rus poppler-utils
tesseract --list-langs
```

The reader uses installed English/Russian packs automatically and reports unavailable dependencies or partial extraction. It does not silently download OCR tools or language packs. Snap app management separately requires a working snapd service; ClamAV-backed detection requires the corresponding daemon/configuration.

### Development checks

From the repository root, use Python 3.12+ in a development environment:

```bash
python -m pip install pytest "pypdf>=5,<7" zstandard "Pillow>=12,<14" "keyring>=25,<26"
python -m pytest -q
```

Validate the extension without loading a desktop session:

```bash
python apps/desktop-panel/gnome-extension/validate_extension.py
```

Node.js enables JavaScript behavior/syntax checks. Linux IPC/GJS checks and opt-in live-model or real-tool cases have additional platform/dependency requirements; skipped checks are not equivalent to passing those integrations. The [testing guide](docs/developer/testing.md) and [laboratory overview](labs/ai-scenario-lab/README.md) document the separate test paths and opt-in commands.

## Project map

| Start here | What it contains |
|---|---|
| [`apps/desktop-panel/`](apps/desktop-panel/gnome-extension/README.md) | GNOME interface and its runtime client. |
| [`services/`](services/intent-compiler/README.md) | Intent, policy, execution, indexing, storage, and workspace services. |
| [`modules/`](modules/security-center/README.md) | First-party capabilities such as PDF, system monitoring, file operations, and Security Center. |
| [`labs/ai-scenario-lab/`](labs/ai-scenario-lab/README.md) | Real-model scenarios, journeys, evidence, and limitations. |
| [`Architecture/`](Architecture/AI-native-Linux-v0.1-концепция.md) | System concept, API contracts, and architecture decisions. |

Source code and project documentation are available under the [MIT license](LICENSE). Third-party components retain their own licenses.
