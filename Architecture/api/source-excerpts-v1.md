# Source excerpts and references v1

OCR and public-page questions share local, bounded context selection. No embedding
model, extra API call, download or document-wide background indexing is required.
Selection runs only over the principal-authorized source already loaded by the
OCR/web controller; it does not open additional files or follow links.

Short sources are sent in full when they fit both the character and excerpt-count
limits. Longer sources are divided into overlapping chunks, ranked by lexical
question overlap and word frequency with length normalization. Shared word prefixes
provide limited inflection tolerance without intent-specific phrase lists. Selection
favors coverage of different question terms; with no matches it samples source
coverage including the beginning/end. This is not cross-language semantic retrieval
and cannot guarantee synonyms or an exhaustive document summary.

At most six excerpts are sent, totaling at most 6,000 characters including headers.
Selected text is restored to document order and overlaps are removed. Existing source
extraction limits still apply: text omitted by the OCR/HTML extractor is unavailable.
`source_truncated` remains true for a limited context or incomplete source extraction.

Both question endpoints add these fields to schema version 1:

```json
{
  "evidence": [{
    "id": "S24", "page": 20, "start": 0, "end": 890,
    "excerpt": "Preview of text sent to the model…", "excerpt_truncated": true
  }],
  "citations": ["S24"],
  "citation_warning": false,
  "selection_method": "lexical"
}
```

`selection_method` is `full`, `lexical` or `coverage`. Evidence IDs are reserved
`S<number>` markers associated with selected chunks in this source result. `page`
is the real 1-based OCR page number, or null for a web page. Character offsets are
0-based, end-exclusive Unicode positions in the extracted page text (OCR) or
stored page text (web), not byte offsets in the original file. Evidence previews
contain up to 240 characters; the model receives the selected excerpt, not merely
the preview. No page number is inferred from source prose.

The English question instructions request supporting `[S<number>]` references.
`citations` contains only supplied IDs actually present in the visible answer.
Unknown reserved markers are removed and set `citation_warning`; an answer reduced
to empty text is invalid. Known IDs validate the reference destination, not the
truth of the answer or whether its claim is supported. Missing citations do not
become fabricated references: the UI labels evidence as **excerpts sent to the
model**, rather than references used in the answer. Source text remains untrusted
and model questions still contain no executable tools/operations.

Controllers preserve their existing answer/IPC byte limits. Citations are recomputed
after display truncation so metadata does not claim markers absent from the visible
answer. Source identity, principal isolation, TTL, settings revisions and shared
model reservations remain enforced by the respective OCR/web controllers.
