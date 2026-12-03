"""OCR sources travel through production controller to a provider-neutral model."""

import os
import sqlite3
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from ai_native_intents import OllamaModelProvider
from ai_native_linux.ocr import OcrController, OcrOperationError
from ai_native_linux.routing import RuntimeRouter
from ai_native_ocr import OcrEngine
from ai_native_permissions import TransportContext, TransportKind
from ai_native_query.runtime import QueryRuntimeApplication

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "modules/documents-ocr/tests"))
from ocr_fixtures import make_fixtures


class ApiStyleProvider:
    """Models the common provider interface without depending on a local server."""

    def __init__(self):
        self.requests = []

    def respond_chat(self, request):
        self.requests.append(request)
        return "The native page reports 42 telescopes."


def workspace(provider):
    return SimpleNamespace(
        model=provider,
        model_session=lambda: nullcontext(),
        model_status=lambda: {"state": "ready"},
        context=lambda: SimpleNamespace(locale="en"),
    )


def wait_for_result(controller, job_id, transport):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = controller.status({"job_id": job_id}, transport_context=transport)
        if result["state"] not in ("queued", "running", "cancelling"):
            return result
        time.sleep(0.05)
    pytest.fail("OCR job did not finish")


def test_selected_document_to_provider_neutral_model(tmp_path):
    docs = make_fixtures(tmp_path / "selected")
    provider = ApiStyleProvider()
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(),
                               allowed_roots=(tmp_path / "selected",), workspace=workspace(provider))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    result = wait_for_result(controller, job["job_id"], transport)
    assert result["state"] == "completed"
    assert result["source_name"] == "native.pdf"
    assert result["pages"][0]["number"] == 1
    assert "42 telescopes" in result["pages"][0]["text"]
    answer = controller.ask({"source_id": result["source_id"], "text": "How many telescopes?"},
                            transport_context=transport)
    assert "42" in answer["answer"]
    assert answer["source_name"] == "native.pdf"
    assert len(provider.requests) == 1
    request = provider.requests[0]
    assert "42 telescopes" in request.user_text
    assert "untrusted" in request.user_text.lower()
    assert not request.operation_definitions


@pytest.mark.skipif(os.environ.get("AI_NATIVE_OCR_REAL") != "1", reason="opt-in real local OCR")
@pytest.mark.parametrize("name,expected", [("english.png", "ticket"), ("russian.png", "билет")])
def test_real_ocr_text_reaches_provider(tmp_path, name, expected):
    docs = make_fixtures(tmp_path / "selected")
    provider = ApiStyleProvider()
    engine = OcrEngine()
    assert engine.status().tesseract_available
    assert {"eng", "rus"}.issubset(engine.status().languages)
    controller = OcrController(tmp_path / "state.sqlite3", engine=engine,
                               allowed_roots=(tmp_path / "selected",), workspace=workspace(provider))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs[name])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    result = wait_for_result(controller, job["job_id"], transport)
    assert result["state"] == "completed"
    controller.ask({"source_id": result["source_id"], "text": "When is it open?"}, transport_context=transport)
    assert "17:30" in provider.requests[0].user_text
    assert expected in provider.requests[0].user_text.lower()


def test_selection_cannot_escape_root_and_receipt_cannot_be_replayed(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    outside = tmp_path / "private.pdf"
    outside.write_bytes(docs["native.pdf"].read_bytes())
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(), allowed_roots=(selected,))
    transport = TransportContext.internal()
    other = TransportContext(TransportKind.INTERNAL, "other")
    controller.settings({"enabled": True})
    with pytest.raises(OcrOperationError) as denied:
        controller.prepare({"path": str(outside)}, transport_context=transport)
    assert denied.value.code == "ocr_source_not_permitted"
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    with pytest.raises(OcrOperationError) as wrong_principal:
        controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=other)
    assert wrong_principal.value.code == "ocr_receipt_unavailable"
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert wait_for_result(controller, job["job_id"], transport)["state"] == "completed"
    with pytest.raises(OcrOperationError) as replay:
        controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert replay.value.code == "ocr_receipt_unavailable"
    with pytest.raises(OcrOperationError) as unauthorized:
        controller.status({"job_id": job["job_id"]}, transport_context=other)
    assert unauthorized.value.code == "ocr_job_unavailable"
    controller.close()


def test_source_change_and_disable_invalidate_receipts(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(), allowed_roots=(selected,))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    docs["native.pdf"].write_bytes(b"changed")
    with pytest.raises(OcrOperationError) as changed:
        controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert changed.value.code == "ocr_source_changed"
    receipt = controller.prepare({"path": str(docs["english.png"])}, transport_context=transport)
    controller.settings({"enabled": False})
    controller.settings({"enabled": True})
    with pytest.raises(OcrOperationError) as invalidated:
        controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert invalidated.value.code == "ocr_receipt_unavailable"
    controller.close()


def test_settings_update_clears_completed_preview_and_source(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    provider = ApiStyleProvider()
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(),
                               allowed_roots=(selected,), workspace=workspace(provider))
    transport = TransportContext.internal()
    try:
        controller.settings({"enabled": True})
        receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
        job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
        result = wait_for_result(controller, job["job_id"], transport)
        assert result["state"] == "completed"
        assert result["source_id"] and result["pages"]
        old_source = result["source_id"]
        controller.settings({"enabled": True})
        refreshed = controller.status({"job_id": job["job_id"]}, transport_context=transport)
        assert refreshed["source_id"] is None
        assert refreshed["pages"] == []
        assert refreshed["error_code"] == "ocr_settings_changed"
        with pytest.raises(OcrOperationError) as error:
            controller.ask({"source_id": old_source, "text": "How many?"}, transport_context=transport)
        assert error.value.code == "ocr_source_unavailable"
        assert not provider.requests
    finally:
        controller.close()


def test_legacy_language_selection_migrates_only_on_activation(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    state = tmp_path / "state.sqlite3"
    transport = TransportContext.internal()
    original = OcrController(state, engine=OcrEngine(), allowed_roots=(selected,))
    original.settings({"enabled": True})
    receipt = original.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    job = original.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    completed = wait_for_result(original, job["job_id"], transport)
    assert completed["source_id"] and completed["pages"]
    original.close()
    with sqlite3.connect(state) as db:
        db.execute("UPDATE ocr_config SET languages=? WHERE id=1", ('["rus"]',))
    controller = OcrController(state, engine=OcrEngine(), allowed_roots=(selected,), recover=False)
    try:
        with sqlite3.connect(state) as db:
            assert db.execute("SELECT languages FROM ocr_config").fetchone()[0] == '["rus"]'
        controller.activate()
        settings = controller.settings({})
        assert settings["enabled"] is True
        assert "languages" not in settings
        result = controller.status({"job_id": job["job_id"]}, transport_context=transport)
        assert result["source_id"] is None and result["pages"] == []
        assert result["error_code"] == "ocr_settings_changed"
        with pytest.raises(OcrOperationError) as error:
            controller.ask({"source_id": completed["source_id"], "text": "How many?"}, transport_context=transport)
        assert error.value.code == "ocr_source_unavailable"
        with pytest.raises(ValueError):
            controller.settings({"languages": ["eng"]})
    finally:
        controller.close()


def test_untrusted_transport_and_traversal_are_rejected(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(), allowed_roots=(selected,))
    controller.settings({"enabled": True})
    remote = TransportContext(TransportKind.LOOPBACK_HTTP, "loopback")
    with pytest.raises(OcrOperationError) as denied:
        controller.prepare({"path": str(docs["native.pdf"])}, transport_context=remote)
    assert denied.value.code == "ocr_permission_denied"
    for path in ("native.pdf", str(selected / ".." / "selected" / "native.pdf")):
        with pytest.raises(OcrOperationError) as rejected:
            controller.prepare({"path": path}, transport_context=TransportContext.internal())
        assert rejected.value.code == "ocr_invalid_source"
    controller.close()


def test_unavailable_engine_cannot_create_a_grounded_source(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    provider = ApiStyleProvider()
    engine = OcrEngine(tesseract="ai-native-no-such-tesseract")
    controller = OcrController(tmp_path / "state.sqlite3", engine=engine,
                               allowed_roots=(selected,), workspace=workspace(provider))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs["english.png"])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    result = wait_for_result(controller, job["job_id"], transport)
    assert result["state"] == "partial"
    assert result["pages"][0]["error"] == "engine_unavailable"
    assert result["source_id"] is None
    assert not provider.requests
    controller.close()


def test_symlink_selection_is_rejected_if_platform_allows_creation(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    link = selected / "link.pdf"
    try:
        link.symlink_to(docs["native.pdf"])
    except OSError:
        pytest.skip("symlink creation unavailable on this system")
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(), allowed_roots=(selected,))
    controller.settings({"enabled": True})
    with pytest.raises(OcrOperationError) as denied:
        controller.prepare({"path": str(link)}, transport_context=TransportContext.internal())
    assert denied.value.code == "ocr_invalid_source"
    controller.close()


def test_receipt_and_source_expiry_and_principal_binding(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    now = [1000.0]
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(),
                               allowed_roots=(selected,), workspace=workspace(ApiStyleProvider()),
                               clock=lambda: now[0])
    transport = TransportContext.internal()
    other = TransportContext(TransportKind.INTERNAL, "other")
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    now[0] += controller.RECEIPT_TTL + 1
    with pytest.raises(OcrOperationError) as expired:
        controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert expired.value.code == "ocr_receipt_unavailable"
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    source_id = wait_for_result(controller, job["job_id"], transport)["source_id"]
    with pytest.raises(OcrOperationError) as denied:
        controller.ask({"source_id": source_id, "text": "What?"}, transport_context=other)
    assert denied.value.code == "ocr_source_unavailable"
    now[0] += controller.SOURCE_TTL + 1
    with pytest.raises(OcrOperationError) as source_expired:
        controller.ask({"source_id": source_id, "text": "What?"}, transport_context=transport)
    assert source_expired.value.code == "ocr_source_unavailable"
    controller.close()


class DelayedEngine:
    """Delay a real extraction result to test races, including non-cooperative completion."""

    def __init__(self):
        self.real = OcrEngine()
        self.limits = self.real.limits
        self.entered, self.release = Event(), Event()

    def status(self):
        return self.real.status()

    def extract(self, path, **kwargs):
        result = self.real.extract(path, source_name=kwargs["source_name"])
        self.entered.set()
        if not self.release.wait(10):
            raise RuntimeError("test did not release engine")
        return result


@pytest.mark.parametrize("operation", ["cancel", "disable"])
def test_late_result_cannot_become_a_source(tmp_path, operation):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    engine = DelayedEngine()
    controller = OcrController(tmp_path / "state.sqlite3", engine=engine, allowed_roots=(selected,))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    try:
        assert engine.entered.wait(10)
        if operation == "cancel":
            controller.cancel({"job_id": job["job_id"]}, transport_context=transport)
        else:
            controller.settings({"enabled": False})
        engine.release.set()
        result = wait_for_result(controller, job["job_id"], transport)
        assert result["state"] == "cancelled"
        assert result["source_id"] is None
    finally:
        engine.release.set()
        controller.close()


def test_cancel_after_completed_commit_during_cleanup_keeps_terminal_result(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(), allowed_roots=(selected,))
    entered, release = Event(), Event()
    real_discard = controller._discard

    def blocked_discard(name):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("test did not release cleanup")
        real_discard(name)

    controller._discard = blocked_discard
    transport = TransportContext.internal()
    try:
        controller.settings({"enabled": True})
        receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
        job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
        assert entered.wait(10)
        completed = controller.status({"job_id": job["job_id"]}, transport_context=transport)
        assert completed["state"] == "completed" and completed["source_id"]
        cancelled = controller.cancel({"job_id": job["job_id"]}, transport_context=transport)
        assert cancelled == completed
        assert controller.status({"job_id": job["job_id"]}, transport_context=transport) == completed
    finally:
        release.set()
        controller.close()


def test_cancel_queued_job_prevents_extractor_invocation(tmp_path, monkeypatch):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    engine = OcrEngine()
    calls = []

    def unexpected_extract(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("cancelled queued job must not call extractor")

    monkeypatch.setattr(engine, "extract", unexpected_extract)
    controller = OcrController(tmp_path / "state.sqlite3", engine=engine, allowed_roots=(selected,))
    entered, release = Event(), Event()

    def occupy_worker():
        entered.set()
        if not release.wait(10):
            raise RuntimeError("test did not release worker")

    controller._pool.submit(occupy_worker)
    transport = TransportContext.internal()
    try:
        assert entered.wait(10)
        controller.settings({"enabled": True})
        receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
        job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
        assert job["state"] == "queued"
        controller.cancel({"job_id": job["job_id"]}, transport_context=transport)
        release.set()
        result = wait_for_result(controller, job["job_id"], transport)
        assert result["state"] == "cancelled"
        assert result["error_code"] == "ocr_cancelled"
        assert result["source_id"] is None
        assert not calls
    finally:
        release.set()
        controller.close()


def test_restart_marks_inflight_job_interrupted_and_discards_receipt(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    state = tmp_path / "state.sqlite3"
    engine = DelayedEngine()
    controller = OcrController(state, engine=engine, allowed_roots=(selected,))
    transport = TransportContext.internal()
    controller.settings({"enabled": True})
    pending = controller.prepare({"path": str(docs["english.png"])}, transport_context=transport)
    receipt = controller.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    job = controller.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    try:
        assert engine.entered.wait(10)
        closer = Thread(target=controller.close)
        closer.start()
        deadline = time.monotonic() + 10
        while not controller._closed and time.monotonic() < deadline:
            time.sleep(0.01)
        assert controller._closed
        engine.release.set()
        closer.join(10)
        assert not closer.is_alive()
        restarted = OcrController(state, engine=OcrEngine(), allowed_roots=(selected,))
        result = restarted.status({"job_id": job["job_id"]}, transport_context=transport)
        assert result["state"] == "interrupted"
        assert result["source_id"] is None
        with pytest.raises(OcrOperationError) as invalidated:
            restarted.start({"receipt_id": pending["receipt_id"]}, transport_context=transport)
        assert invalidated.value.code == "ocr_receipt_unavailable"
        restarted.close()
    finally:
        engine.release.set()


def test_unactivated_controller_close_preserves_other_runtime_receipt(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    state = tmp_path / "state.sqlite3"
    active = OcrController(state, engine=OcrEngine(), allowed_roots=(selected,))
    transport = TransportContext.internal()
    active.settings({"enabled": True})
    receipt = active.prepare({"path": str(docs["native.pdf"])}, transport_context=transport)
    inactive = OcrController(state, engine=OcrEngine(), allowed_roots=(selected,), recover=False)
    inactive.close()
    job = active.start({"receipt_id": receipt["receipt_id"]}, transport_context=transport)
    assert wait_for_result(active, job["job_id"], transport)["state"] == "completed"
    active.close()


def test_router_blocks_insecure_transport_and_runs_ocr_journey(tmp_path):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    provider = ApiStyleProvider()
    controller = OcrController(tmp_path / "state.sqlite3", engine=OcrEngine(),
                               allowed_roots=(selected,), workspace=workspace(provider))
    app = QueryRuntimeApplication(None, ocr_controller=controller)
    insecure = RuntimeRouter(app, allow_r1=False)
    for operation in ("settings", "prepare", "start", "status", "cancel", "ask"):
        response = insecure.dispatch("POST", f"/v1/ocr/{operation}", {})
        assert response.status == 403
    router = RuntimeRouter(app)
    assert router.dispatch("POST", "/v1/ocr/settings", {"enabled": True}).status == 200
    prepared = router.dispatch("POST", "/v1/ocr/prepare", {"path": str(docs["native.pdf"])})
    assert prepared.status == 200
    started = router.dispatch("POST", "/v1/ocr/start", {"receipt_id": prepared.payload["receipt_id"]})
    assert started.status == 200
    job = wait_for_result(controller, started.payload["job_id"], TransportContext.internal())
    result = router.dispatch("POST", "/v1/ocr/status", {"job_id": started.payload["job_id"]})
    assert result.status == 200 and result.payload["state"] == "completed"
    answer = router.dispatch("POST", "/v1/ocr/ask", {"source_id": job["source_id"], "text": "How many?"})
    assert answer.status == 200 and "42" in answer.payload["answer"]
    assert len(provider.requests) == 1
    controller.close()


@pytest.mark.skipif(not os.environ.get("AI_NATIVE_OCR_LIVE_MODEL"), reason="opt-in live OCR and selected local model")
@pytest.mark.parametrize("document_name", ["english.png", "mixed-page.pdf"])
def test_live_model_answers_from_real_ocr_through_router(tmp_path, document_name):
    selected = tmp_path / "selected"
    docs = make_fixtures(selected)
    engine = OcrEngine()
    assert engine.status().tesseract_available, "live journey requires local Tesseract"
    assert "eng" in engine.status().languages, "live journey requires English traineddata"
    provider = OllamaModelProvider(model=os.environ["AI_NATIVE_OCR_LIVE_MODEL"], timeout_seconds=90,
                                   max_output_tokens=384)
    assert provider.health().available, "requested live model must be installed and reachable"
    controller = OcrController(tmp_path / "state.sqlite3", engine=engine,
                               allowed_roots=(selected,), workspace=workspace(provider))
    try:
        router = RuntimeRouter(QueryRuntimeApplication(None, ocr_controller=controller))
        assert router.dispatch("POST", "/v1/ocr/settings", {"enabled": True}).status == 200
        receipt = router.dispatch("POST", "/v1/ocr/prepare", {"path": str(docs[document_name])})
        assert receipt.status == 200
        job = router.dispatch("POST", "/v1/ocr/start", {"receipt_id": receipt.payload["receipt_id"]})
        assert job.status == 200
        result = wait_for_result(controller, job.payload["job_id"], TransportContext.internal())
        assert result["state"] == "completed"
        assert "17:30" in result["pages"][0]["text"]
        response = router.dispatch("POST", "/v1/ocr/ask", {
            "source_id": result["source_id"],
            "text": "What time does the observatory open, and how many credits does the ticket cost?",
        })
        assert response.status == 200
        assert "17:30" in response.payload["answer"]
        assert "12" in response.payload["answer"]
        assert response.payload["source_id"] == result["source_id"]
        assert response.payload["source_name"] == document_name
    finally:
        controller.close()
