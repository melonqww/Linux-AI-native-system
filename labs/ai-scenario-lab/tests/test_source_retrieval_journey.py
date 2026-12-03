"""Long sources use the production controller, provenance and selected provider."""

import os
import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from ai_native_browser import WebReadResult
from ai_native_intents import OllamaModelProvider
from ai_native_linux.ocr import OcrController
from ai_native_linux.routing import RuntimeRouter
from ai_native_linux.web import WebReadingController
from ai_native_ocr import OcrEngine
from ai_native_query.runtime import QueryRuntimeApplication
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from test_ocr_journey import wait_for_result


def model_workspace(provider):
    return SimpleNamespace(
        model=provider,
        model_session=nullcontext,
        model_status=lambda: {"state": "ready"},
        context=lambda: SimpleNamespace(locale="en"),
    )


def long_document(path):
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    for number in range(1, 21):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        lines = ["Routine equipment maintenance notes and general guidance."] * 30
        if number == 20:
            lines = ["The warranty lasts 37 months. The refund deadline is 43 days."]
        stream = DecodedStreamObject()
        stream.set_data(
            b"BT /F1 10 Tf 40 740 Td 12 TL\n"
            + b"\n".join(f"({line}) Tj T*".encode() for line in lines)
            + b"\nET"
        )
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as output:
        writer.write(output)


class EvidenceModel:
    def __init__(self, fact):
        self.fact = fact
        self.requests = []

    def respond_chat(self, request):
        self.requests.append(request)
        assert self.fact in request.user_text
        assert request.operation_definitions == ()
        marker = re.findall(r"\[(S\d+)\] (?:Page \d+; )?characters", request.user_text)[
            -1
        ]
        return f"{self.fact} [{marker}]"


def read_document(tmp_path, provider):
    path = tmp_path / "long.pdf"
    long_document(path)
    controller = OcrController(
        tmp_path / "ocr.sqlite3",
        engine=OcrEngine(),
        allowed_roots=(tmp_path,),
        workspace=model_workspace(provider),
    )
    router = RuntimeRouter(QueryRuntimeApplication(None, ocr_controller=controller))
    assert router.dispatch("POST", "/v1/ocr/settings", {"enabled": True}).status == 200
    receipt = router.dispatch("POST", "/v1/ocr/prepare", {"path": str(path)})
    job = router.dispatch(
        "POST", "/v1/ocr/start", {"receipt_id": receipt.payload["receipt_id"]}
    )
    result = wait_for_result(
        controller, job.payload["job_id"], router.transport_context
    )
    assert result["state"] == "completed"
    response = router.dispatch(
        "POST",
        "/v1/ocr/ask",
        {"source_id": result["source_id"], "text": "How long is the warranty?"},
    )
    return controller, response


def test_question_finds_page_twenty_through_controller_and_router(tmp_path):
    model = EvidenceModel("37 months")
    controller, response = read_document(tmp_path, model)
    try:
        assert response.status == 200
        assert "37 months" in response.payload["answer"]
        assert any(item["page"] == 20 for item in response.payload["evidence"])
        assert response.payload["citations"]
        assert response.payload["selection_method"] == "lexical"
        assert response.payload["source_truncated"]
    finally:
        controller.close()


def test_question_finds_late_page_text_with_source_offsets(tmp_path):
    text = (
        "Routine equipment maintenance notes. " * 400
        + "\nThe warranty lasts 37 months."
    )
    model = EvidenceModel("37 months")
    source = WebReadResult(
        "https://example.org/report",
        "https://example.org/report",
        "Report",
        text,
        False,
        False,
        (),
    )
    controller = WebReadingController(
        tmp_path / "web.sqlite3",
        reader=SimpleNamespace(read=lambda _: source),
        workspace=model_workspace(model),
    )
    router = RuntimeRouter(QueryRuntimeApplication(None, web_controller=controller))
    assert router.dispatch("POST", "/v1/web/settings", {"enabled": True}).status == 200
    page = router.dispatch("POST", "/v1/web/read", {"url": source.requested_url})
    response = router.dispatch(
        "POST",
        "/v1/web/ask",
        {"source_id": page.payload["source_id"], "text": "What is the warranty?"},
    )
    assert response.status == 200
    assert "37 months" in response.payload["answer"]
    assert response.payload["source_url"] == source.final_url
    assert any(item["start"] > 6000 for item in response.payload["evidence"])
    assert all(item["page"] is None for item in response.payload["evidence"])
    assert response.payload["citations"]


@pytest.mark.skipif(
    not os.environ.get("AI_NATIVE_OCR_LIVE_MODEL"),
    reason="opt-in real model and long PDF",
)
def test_real_model_answers_from_the_last_pdf_page(tmp_path):
    provider = OllamaModelProvider(
        model=os.environ["AI_NATIVE_OCR_LIVE_MODEL"],
        timeout_seconds=90,
        max_output_tokens=384,
    )
    assert provider.health().available
    controller, response = read_document(tmp_path, provider)
    try:
        assert response.status == 200
        assert "37" in response.payload["answer"]
        assert any(item["page"] == 20 for item in response.payload["evidence"])
    finally:
        controller.close()
