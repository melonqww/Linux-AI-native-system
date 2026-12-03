"""Conservative removal of OCR text already present in a PDF's text layer."""

import re
import unicodedata


def _normalized(text: str) -> str:
    tokens = re.findall(r"[+-]?\d+(?:[.,]\d+)*[%‰]?|[^\W\d_]+|[^\w\s]", text.casefold())
    return " ".join(
        token
        for token in tokens
        if token[0].isalnum()
        or token in {"-", "+", "%", "‰", "/", "*", "(", ")", "[", "]", "{", "}"}
        or (token[0] in "+-" and len(token) > 1 and token[1].isdecimal())
        or unicodedata.category(token[0]).startswith("S")
    )


def merge_native_ocr(native: str, recognized: str) -> str:
    native_lines = {_normalized(line) for line in native.splitlines() if line.strip()}
    flattened = " " + _normalized(native) + " "
    extra = []
    for line in recognized.splitlines():
        normalized = _normalized(line)
        if not normalized:
            continue
        # A single number may occur in different table cells. Do not remove it
        # just because the same number exists elsewhere in the native text.
        if len(normalized.split()) >= 2 and normalized in native_lines:
            continue
        if (
            len(normalized) >= 32
            and len(normalized.split()) >= 5
            and " " + normalized + " " in flattened
        ):
            continue
        extra.append(line.strip())
    return "\n\n".join(part for part in (native.strip(), "\n".join(extra)) if part)
