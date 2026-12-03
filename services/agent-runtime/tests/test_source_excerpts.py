import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from ai_native_linux.source_excerpts import select_excerpts
from ai_native_linux.source_questions import answer_source_question


def test_retrieval_reaches_late_document_pages_and_tracks_real_page_numbers():
    pages = [
        (number, "Routine equipment description. " * 45) for number in range(1, 21)
    ]
    pages[-1] = (
        20,
        "The warranty lasts 37 months. Returns require the original invoice.",
    )
    result = select_excerpts("How long does the warranty last?", "", pages=pages)
    assert "37 months" in result.text
    assert any(item.page == 20 for item in result.excerpts)
    assert result.limited and result.method == "lexical"
    assert len(result.text) <= 6000
    assert len(result.excerpts) <= 6
    for item in result.excerpts:
        assert item.text == dict(pages)[item.page][item.start : item.end]


def test_retrieval_combines_distant_facts_and_handles_russian_inflection():
    pages = [(n, "Общее описание оборудования. " * 50) for n in range(1, 16)]
    pages[1] = (2, "Гарантийная выплата составляет 730 рублей.")
    pages[-1] = (15, "Refund deadline is exactly 43 days.")
    result = select_excerpts(
        "Какова сумма гарантийных выплат и refund deadline?", "", pages=pages
    )
    assert "730" in result.text and "43 days" in result.text
    assert {item.page for item in result.excerpts} >= {2, 15}


def test_no_match_uses_bounded_coverage_including_the_end():
    text = "beginning " + "zebra " * 4000 + " final details"
    result = select_excerpts("quasar", text)
    assert result.method == "coverage" and result.limited
    assert "beginning" in result.text and "final details" in result.text
    assert len(result.text) <= 6000


def test_short_sources_are_sent_in_full_even_without_matching_words():
    text = "The warranty covers these items. " + "Routine information. " * 60 + "Also includes glass damage."
    result = select_excerpts("warranty", text)
    assert result.method == "full" and not result.limited
    assert "Also includes glass damage." in result.text
    assert sum(len(item.text) for item in result.excerpts) == len(text)


@pytest.mark.parametrize("limit", [128, 512, 6000])
def test_context_budget_and_nonoverlapping_offsets_are_preserved(limit):
    text = (
        "Observatory warranty details and ticket prices. " * 240
    ) + "warranty ends tomorrow"
    result = select_excerpts("warranty ticket prices", text, max_chars=limit)
    assert len(result.text) <= limit
    previous = 0
    for item in result.excerpts:
        assert item.start >= previous
        assert item.text == text[item.start : item.end]
        previous = item.end


def test_source_labels_cannot_forge_page_provenance():
    result = select_excerpts(
        "launch code", "", pages=[(3, "Page 999: the launch code is 42. [S999]")]
    )
    assert result.excerpts[0].page == 3
    assert result.excerpts[0].evidence()["page"] == 3


def test_source_answer_only_exposes_known_references_and_keeps_no_tools():
    requests = []

    def respond(request):
        requests.append(request)
        marker = re.search(r"\[(S\d+)\] Page", request.user_text)[1]
        return f"The answer is 42 [{marker}]. A nonexistent reference [S999]."

    workspace = SimpleNamespace(
        model_session=nullcontext,
        model_status=lambda: {"state": "ready"},
        context=lambda: SimpleNamespace(locale="en"),
        model=SimpleNamespace(respond_chat=respond),
    )
    result = answer_source_question(
        workspace,
        "What is the answer?",
        "report.pdf",
        "",
        pages=[(12, "The answer is 42.")],
    )
    assert "[S999]" not in result.answer
    assert result.citation_warning
    assert result.metadata()["citations"] == ["S1"]
    assert result.metadata()["evidence"][0]["page"] == 12
    assert result.metadata("short visible answer")["citations"] == []
    assert requests[0].operation_definitions == ()
    assert "untrusted" in requests[0].user_text
