"""Bounded, local lexical retrieval with server-owned page/character provenance."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Excerpt:
    identifier: str
    page: int | None
    start: int
    end: int
    text: str

    def header(self):
        location = f"Page {self.page}; " if self.page is not None else ""
        return f"[{self.identifier}] {location}characters {self.start}-{self.end}:\n"

    def evidence(self):
        return {
            "id": self.identifier,
            "page": self.page,
            "start": self.start,
            "end": self.end,
            "excerpt": self.text[:240],
            "excerpt_truncated": len(self.text) > 240,
        }


@dataclass(frozen=True)
class ExcerptSelection:
    excerpts: tuple[Excerpt, ...]
    limited: bool
    method: str

    @property
    def text(self):
        return "\n\n".join(item.header() + item.text for item in self.excerpts)


def _tokens(text):
    return [
        word
        for word in re.findall(r"[^\W_]+", text.casefold())
        if (len(word) >= 3 or word.isdecimal()) and len(word) <= 64
    ]


def _chunks(parts, size=900, overlap=150):
    result = []
    for page, text in parts:
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                boundary = max(
                    text.rfind("\n", start + size // 2, end),
                    text.rfind(" ", start + size // 2, end),
                )
                if boundary > start:
                    end = boundary
            if text[start:end].strip():
                result.append(
                    Excerpt(f"S{len(result) + 1}", page, start, end, text[start:end])
                )
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return result


def _remove_overlap(excerpts):
    result = []
    for item in excerpts:
        if result and item.page == result[-1].page and item.start < result[-1].end:
            cut = result[-1].end - item.start
            item = replace(item, start=item.start + cut, text=item.text[cut:])
        if item.text.strip():
            result.append(item)
    return result


def select_excerpts(question, text, *, pages=None, max_chars=6000, max_excerpts=6):
    if type(max_chars) is not int or max_chars < 128 or not 1 <= max_excerpts <= 6:
        raise ValueError("invalid excerpt limits")
    parts = [(None, text)] if pages is None else list(pages)
    chunks = _chunks(parts)
    if not chunks:
        return ExcerptSelection((), False, "coverage")
    if len(chunks) <= max_excerpts:
        whole = ExcerptSelection(tuple(_remove_overlap(chunks)), False, "full")
        if len(whole.text) <= max_chars:
            return whole
    terms = set(_tokens(question))
    bags = [Counter(_tokens(item.text)) for item in chunks]
    prefixes = [
        Counter(word[:5] for word in bag.elements() if len(word) >= 5) for bag in bags
    ]
    lengths = [max(1, sum(bag.values())) for bag in bags]
    average = sum(lengths) / len(lengths)
    matches = [
        {
            term
            for term in terms
            if term in bag or (len(term) >= 5 and term[:5] in prefix)
        }
        for bag, prefix in zip(bags, prefixes)
    ]
    frequencies = Counter(term for values in matches for term in values)
    # Drop terms common to almost every chunk without language-specific lists.
    terms = {
        term
        for term in terms
        if not (len(chunks) >= 5 and frequencies[term] / len(chunks) >= 0.8)
    }
    weights = {
        term: math.log(
            1 + (len(chunks) - frequencies[term] + 0.5) / (frequencies[term] + 0.5)
        )
        for term in terms
    }
    scores = []
    for bag, prefix, length in zip(bags, prefixes, lengths):
        score = 0
        for term, weight in weights.items():
            count = bag[term] or (prefix[term[:5]] * 0.35 if len(term) >= 5 else 0)
            if count:
                score += (
                    weight
                    * count
                    * 2.2
                    / (count + 1.2 * (0.25 + 0.75 * length / average))
                )
        scores.append(score)
    selected = []
    if any(scores):
        covered = set()
        candidates = {index for index, score in enumerate(scores) if score > 0}
        while candidates and len(selected) < max_excerpts:
            index = max(
                candidates,
                key=lambda i: (
                    scores[i] + sum(weights[t] for t in (matches[i] & terms) - covered),
                    -i,
                ),
            )
            selected.append(index)
            covered.update(matches[index])
            candidates.remove(index)
        method = "lexical"
    else:
        count = min(max_excerpts, len(chunks))
        selected = [
            round(i * (len(chunks) - 1) / max(1, count - 1)) for i in range(count)
        ]
        method = "coverage"
    # Spend the budget on highest-ranked excerpts, then restore document order.
    output = []
    remaining = max_chars
    for index in selected:
        item = chunks[index]
        allowed = remaining - len(item.header()) - (2 if output else 0)
        if allowed <= 0:
            break
        body = item.text[:allowed]
        output.append(replace(item, end=item.start + len(body), text=body))
        remaining -= len(item.header()) + len(body) + (2 if len(output) > 1 else 0)
    order = {item.identifier: index for index, item in enumerate(chunks)}
    output.sort(key=lambda item: order[item.identifier])
    # Overlap is deliberate during ranking, but should not consume prompt space twice.
    trimmed = _remove_overlap(output)
    covered_chars = sum(item.end - item.start for item in trimmed)
    return ExcerptSelection(
        tuple(trimmed), covered_chars < sum(len(body) for _, body in parts), method
    )
