# Local document OCR

This engine accepts only a private, immutable file already selected and staged by a trusted server. A path or filename supplied by a model is not authorization. Its output is untrusted document content and must not become instructions. The runtime owns selection, permissions, staging, cleanup, and user-visible job control.

`OcrEngine.extract(path, source_name=..., cancel=...)` returns page-aware `OcrResult`;
`OcrError.code` is a stable reason. By default it uses installed English and Russian
packs together; this is not language detection. A missing pack makes OCR partial
with an explicit limitation. With neither pack, OCR reports `language_unavailable`.
An explicit internal `languages=(...)` request remains strict. Native-only PDFs
are unaffected by missing OCR language data.

PDF pages without native text use OCR. A native-text page containing images is
rendered and OCRed as well, then its native text is supplemented with nonduplicate
recognized lines (`method: mixed`). Duplicate checks normalize case, whitespace and
punctuation, preserving different values and isolated repeated numbers. They do not
use fuzzy sentence deletion; OCR misspellings may leave residual duplicates. A failed
renderer/engine preserves native text and reports a partial page. Native text comes
first; original layout and interleaved reading order are not reconstructed.

`OcrLimits` configures input bytes, pages, pixels, deadline and text output. `status()`
reports Tesseract, PDF renderer and installed languages. No dependencies are installed
or downloaded automatically. Native PDF text does not need Tesseract; supplementary
image recognition does. Runtime question selection and citations are described in
the [source excerpts contract](../../Architecture/api/source-excerpts-v1.md).

Install Pillow and pypdf from the project package, Tesseract with the desired `eng` and/or `rus` traineddata, and Poppler's `pdftoppm` for scanned PDFs using the operating system's normal package management. No cloud service or API key is needed. PNG and JPEG use EXIF orientation; Tesseract OSD is best effort when the `osd` language data is present, and may fail for sparse pages. OCR is not vision and may miss handwriting, figures, formulas, tables, and other content. Results do not contain invented confidence scores.

For an explicitly configured installation, pass `tessdata_dir` to `OcrEngine`; otherwise the Tesseract installation's defaults and `TESSDATA_PREFIX` are honored. Language probing runs in an empty temporary directory to avoid accidentally scanning the workspace when a Tesseract build has no default data path. No test installation is selected automatically.

Processing runs in a disposable worker with a total deadline and cancellation. Linux workers have a 1 GiB address-space ceiling; Windows uses a 1 GiB job-wide memory ceiling and kills the owned process tree when the job closes. If Windows cannot assign the job, extraction fails closed. Page-level failures are returned as partial results; truncation is explicit. Caller must treat errors and empty output honestly.
