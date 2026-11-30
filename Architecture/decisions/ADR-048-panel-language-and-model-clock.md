# ADR-048: Panel language catalogs and English model context

Status: accepted — 2026-11-30.

The panel needs Russian/English selection and an extensible translation structure.
The model's reply language must follow the current user, independently of the panel
or prompt language. Relative search time ranges need a current runtime clock.

## Panel language

Keep a pure `i18n.js` module and a GNOME-only catalog loader. Language files are
`apps/desktop-panel/gnome-extension/locales/<code>.json`, with `code`, native `name`
and `messages`. The loader discovers regular JSON files at extension startup; the
Settings language choices come from their metadata, without a fixed language enum.
RU/EN catalogs cover the panel, presenter, model picker, API, OCR and web reader.

The `interface-language` GSettings string persists the selection, defaulting to
Russian for existing installations. Unknown codes and missing/invalid translation
entries fall back to Russian. Numbered placeholders must be preserved. Tagged
templates substitute data once; user text, model answers, paths and source excerpts
are never passed back through translation. Known built-in application descriptions
also use catalog translations; arbitrary backend/source content is preserved.
Constant label maps use lazy getters so language changes do not retain import-time
strings. The installer copies catalogs and validation checks schema/placeholders.

Changing language rebuilds panel views in the same runtime session, disconnects
old UI signals, keeps the selected tab and composer draft, and reloads persisted
task history. It does not restart the runtime, change the model or cancel backend
tasks. Future languages require a new catalog and extension reinstall/reload only.

## Model context

Keep system instructions in English. The shared semantic completion boundary
adds English rules to answer in the current user's language, regardless of interface
locale, prompt language or past conversation. Reader questions follow the Question
field's language, rather than the language of the extracted source or English wrapper.
Machine schema fields, tool identifiers and enums remain unchanged.

Every completion also receives local ISO date/time, timezone name/UTC offset and
UTC date/time, computed fresh from the runtime OS clock. Dates are not hardcoded or
cached at startup. Relative dates and requested search ranges use that clock, while
tool schemas still constrain arguments. Source dates are data; the clock does not
imply fresh internet knowledge or successful live search. Correct OS time/timezone
is required. Ollama and compatible API transports share this context.

Validation covers catalog parity and placeholders, fallback, a third language from
metadata, runtime switching and draft preservation, plus timezone date boundaries
and fresh context per model call. Opt-in bilingual real-model checks use opposite
interface/history languages and verify the actual current date.
