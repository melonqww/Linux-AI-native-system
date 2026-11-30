"""Opt-in bilingual checks with the actual selected local model and runtime clock."""

import os
import re
from datetime import datetime

import pytest
from ai_native_intents import ModelHistoryMessage, ModelRequest, OllamaModelProvider


@pytest.mark.skipif(
    not os.environ.get("AI_NATIVE_PROMPT_LIVE_MODEL"),
    reason="opt-in real model language/clock check",
)
@pytest.mark.parametrize("language", ["en", "ru"])
def test_user_language_and_current_date_override_interface_and_history(language):
    provider = OllamaModelProvider(
        model=os.environ["AI_NATIVE_PROMPT_LIVE_MODEL"],
        timeout_seconds=90,
        max_output_tokens=256,
    )
    assert provider.health().available
    english = "What is today's date? Reply with one short English sentence."
    russian = "Какая сегодня дата? Ответь одним коротким русским предложением."
    request = ModelRequest(
        english if language == "en" else russian,
        "ru" if language == "en" else "en",
        {},
        {},
        "",
        history=(
            ModelHistoryMessage("user", "Привет" if language == "en" else "Hello"),
            ModelHistoryMessage(
                "assistant", "Здравствуйте!" if language == "en" else "Hello!"
            ),
        ),
    )
    before = datetime.now().astimezone().date()
    answer = provider.respond_chat(request)
    after = datetime.now().astimezone().date()
    # Natural-language dates and ISO dates carry the same clock evidence.
    months = (
        "january february march april may june july august september october november december".split()
        if language == "en"
        else "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    )
    normalized = answer.casefold().replace(",", "")

    def has_date(value):
        return any(
            form in normalized
            for form in (
                value.isoformat(),
                value.strftime("%d.%m.%Y"),
                f"{value.day} {months[value.month - 1]} {value.year}",
                f"{months[value.month - 1]} {value.day} {value.year}",
            )
        )

    assert has_date(before) or has_date(after), answer
    assert bool(re.search("[А-Яа-яЁё]", answer)) == (language == "ru"), answer
