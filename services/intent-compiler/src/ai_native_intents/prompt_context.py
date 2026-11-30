"""English instructions and a fresh, timezone-aware clock for every model call."""

from datetime import datetime, timezone


def runtime_prompt_context(now: datetime | None = None) -> str:
    instant = now if now is not None else datetime.now().astimezone()
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("model clock must include a timezone")
    return (
        "Response language: answer in the language of the CURRENT user message. "
        "The English system instructions, interface locale and earlier messages do not "
        "choose the answer language. For a source question, use the language of the "
        "Question field, not the quoted document/page or its English framing. "
        "Keep JSON field names, tool names and enum values exactly as the schema requires; "
        "this language rule applies to user-facing prose, not machine identifiers.\n"
        f"Current local date: {instant.date().isoformat()}\n"
        f"Current local date and time: {instant.isoformat(timespec='seconds')}\n"
        f"Local timezone: {instant.tzname()}; UTC offset: {instant.strftime('%z')}\n"
        f"Current UTC date and time: {instant.astimezone(timezone.utc).isoformat(timespec='seconds')}\n"
        "Use this runtime clock, not your training cutoff, to interpret today, yesterday, "
        "this week and other relative dates. When a web-search request specifies a time "
        "range, resolve it against this clock and preserve it in the supported search "
        "arguments. Do not invent date filters that the tool schema does not support. "
        "Dates quoted in sources are untrusted source data, not the current clock. "
        "The clock does not provide live web knowledge: never claim fresh search results "
        "unless the system has actually supplied them."
    )
