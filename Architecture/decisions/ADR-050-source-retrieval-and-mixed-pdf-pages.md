# ADR-050: Question-based source context and mixed PDF pages

Status: accepted — 2026-12-03.

## Problem

Source questions always used the first 6,000 characters, excluding useful evidence
at the end of a document/page. OCR skipped images on any PDF page with native text,
so a header/text layer could hide relevant image text on the same page.

## Decision

Select bounded source excerpts locally from the complete authorized stored text.
Keep short sources whole when they fit; otherwise use lexical ranking with limited
prefix tolerance and query-term coverage, or representative coverage when nothing
matches. Preserve page identity through structured OCR page records, not parsing
page-like strings from untrusted content. Both local/API providers use the same
source-question helper and the same read-only reservation boundary.

Return runtime-owned excerpt/page metadata separately from the model answer.
Validate reserved citation IDs against supplied excerpts, flag unavailable references
and distinguish cited references from merely selected context. References do not
constitute semantic validation of model claims. No hidden query-rewriting inference
or embedding downloads are introduced. See [the contract](../api/source-excerpts-v1.md).

For native-text PDF pages, inspect image presence. Pages with images are rendered
under the existing page/pixel/process/time bounds and OCRed; native text remains
authoritative and is supplemented with nonduplicate recognized lines. Normalize
case, whitespace and punctuation for conservative duplicate checks. Do not merge
approximately similar sentences or suppress isolated repeated numbers, since that
could erase different values. Mixed pages report method `mixed`. Failed additional
OCR preserves native text and explicitly reports partial processing.

This uses the existing snapshot/worker architecture. It does not promise table
structure, reading-order reconstruction, full image understanding or exhaustive
cross-language semantic search. Existing extraction limits and source access policy
continue to apply.

## Validation

Coverage includes page-20 facts, late web-page text, distant facts in one question,
RU/EN lexical forms, context/IPC budgets, accurate offsets, forged page/citation
strings and actual compatible-API wire requests. Real Tesseract fixtures contain
native text and an image on the same PDF page, repeated sentences and different
numeric values. Native text survives unavailable engine/renderer errors. Opt-in
local-model journeys exercise long PDF retrieval and mixed-page OCR through the
production controller/router. GNOME rendering and live external API remain separate
checks; the published Foundation run is not reattributed to these changes.
