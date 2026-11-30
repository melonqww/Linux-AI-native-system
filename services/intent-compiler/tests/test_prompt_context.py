from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from ai_native_intents import ModelRequest, OllamaModelProvider
from ai_native_intents.prompt_context import runtime_prompt_context


def test_context_is_english_and_resolves_local_utc_date_boundary():
    context = runtime_prompt_context(
        datetime(2027, 1, 1, 0, 15, tzinfo=timezone(timedelta(hours=5)))
    )
    assert "Current local date: 2027-01-01" in context
    assert "2026-12-31T19:15:00+00:00" in context
    assert "UTC offset: +0500" in context
    assert "CURRENT user message" in context
    assert "Question field" in context
    assert "do not choose the answer language" in context
    assert "Do not invent date filters" in context
    assert context.isascii()
    with pytest.raises(ValueError):
        runtime_prompt_context(datetime(2027, 1, 1))


def test_context_is_fresh_per_model_call_and_does_not_rewrite_user_data():
    provider = OllamaModelProvider()
    calls = []

    def complete(payload):
        calls.append(payload)
        return {"message": {"content": "answer"}}

    provider._chat = complete
    original = "English question with a quoted Russian word: Привет."
    with patch(
        "ai_native_intents.semantic.runtime_prompt_context",
        side_effect=["clock-one", "clock-two"],
    ):
        provider.respond_chat(ModelRequest(original, "ru", {}, {}, ""))
        provider.respond_chat(ModelRequest("Привет", "en", {}, {}, ""))
    assert "clock-one" in calls[0]["messages"][0]["content"]
    assert "clock-two" in calls[1]["messages"][0]["content"]
    assert calls[0]["messages"][-1]["content"] == original
    assert calls[1]["messages"][-1]["content"] == "Привет"
    assert calls[0]["messages"][0]["content"].startswith("You are")
