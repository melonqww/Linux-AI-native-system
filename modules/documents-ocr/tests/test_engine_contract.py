"""Boundary tests against the production engine, with no OCR binaries required."""

import os

import ai_native_ocr.engine as engine_module
import pytest
from ai_native_ocr import OcrEngine, OcrError, OcrLimits
from ocr_fixtures import make_fixtures


def test_invalid_languages_and_source_are_rejected(tmp_path):
    source = tmp_path / "source.png"
    source.write_bytes(b"contents")
    engine = OcrEngine()
    for languages in ((), ("fra",), ("eng+rus",), ["eng"]):
        with pytest.raises(OcrError) as error:
            engine.extract(source, source_name="source.png", languages=languages)
        assert error.value.code == "invalid_language"
    with pytest.raises(OcrError) as error:
        engine.extract(source, source_name="")
    assert error.value.code == "invalid_source"


def test_byte_limit_applies_before_parsing(tmp_path):
    source = tmp_path / "large.png"
    source.write_bytes(b"not an image")
    with pytest.raises(OcrError) as error:
        OcrEngine(limits=OcrLimits(max_bytes=3)).extract(
            source, source_name="large.png"
        )
    assert error.value.code == "too_large"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_bytes": 0},
        {"max_pages": -1},
        {"max_pixels": True},
        {"max_chars": 0},
        {"timeout_seconds": 0},
    ],
)
def test_invalid_limits_cannot_disable_resource_bounds(kwargs):
    with pytest.raises(ValueError):
        OcrLimits(**kwargs)


def test_missing_engine_status_is_explicit():
    status = OcrEngine(
        tesseract="ai-native-no-such-tesseract", pdftoppm="ai-native-no-such-renderer"
    ).status()
    assert not status.tesseract_available
    assert not status.pdftoppm_available
    assert status.languages == ()


def test_native_pdf_and_partial_mixed_pdf_without_engine(tmp_path):
    docs = make_fixtures(tmp_path)
    engine = OcrEngine(tesseract="ai-native-no-such-tesseract")
    native = engine.extract(docs["native.pdf"], source_name="native.pdf")
    assert native.pages[0].number == 1
    assert native.pages[0].method == "native"
    assert "42 telescopes" in native.pages[0].text
    assert not native.partial
    mixed = engine.extract(docs["mixed.pdf"], source_name="mixed.pdf")
    assert mixed.page_count == 2
    assert mixed.pages[0].number == 1
    assert "42 telescopes" in mixed.pages[0].text
    assert mixed.pages[1].number == 2
    assert mixed.pages[1].error == "engine_unavailable"
    assert mixed.partial


@pytest.mark.parametrize("name", ["corrupt.png", "corrupt.jpg"])
def test_corrupt_images_are_reported_as_partial(tmp_path, name):
    docs = make_fixtures(tmp_path)
    result = OcrEngine(tesseract="ai-native-no-such-tesseract").extract(
        docs[name], source_name=name
    )
    assert result.partial
    assert result.pages[0].error == "invalid_image"
    assert result.pages[0].text == ""


def test_page_and_output_limits(tmp_path):
    docs = make_fixtures(tmp_path)
    with pytest.raises(OcrError) as error:
        OcrEngine(limits=OcrLimits(max_pages=1)).extract(
            docs["mixed.pdf"], source_name="mixed.pdf"
        )
    assert error.value.code == "too_many_pages"
    result = OcrEngine(limits=OcrLimits(max_chars=6)).extract(
        docs["native.pdf"], source_name="native.pdf"
    )
    assert result.pages[0].text == "Native"
    assert result.truncated and result.partial


def test_pixel_limit_is_not_reported_as_success(tmp_path):
    docs = make_fixtures(tmp_path)
    result = OcrEngine(limits=OcrLimits(max_pixels=100)).extract(
        docs["english.png"], source_name="english.png"
    )
    assert result.partial
    assert result.pages[0].error == "too_many_pixels"
    assert not result.pages[0].text


def test_cancel_and_timeout_are_explicit(tmp_path):
    docs = make_fixtures(tmp_path)
    with pytest.raises(OcrError) as error:
        OcrEngine().extract(
            docs["native.pdf"], source_name="native.pdf", cancel=lambda: True
        )
    assert error.value.code == "cancelled"
    with pytest.raises(OcrError) as error:
        OcrEngine(limits=OcrLimits(timeout_seconds=0.001)).extract(
            docs["native.pdf"], source_name="native.pdf"
        )
    assert error.value.code == "timeout"


def test_extension_does_not_override_input_type(tmp_path):
    source = tmp_path / "document.png"
    source.write_text("not an image", encoding="utf-8")
    with pytest.raises(OcrError) as error:
        OcrEngine().extract(source, source_name="document.png")
    assert error.value.code == "unsupported_type"


def test_mixed_page_keeps_native_text_when_ocr_is_unavailable(tmp_path):
    docs = make_fixtures(tmp_path)
    result = OcrEngine(tesseract="ai-native-no-such-engine").extract(
        docs["mixed-page.pdf"], source_name="mixed-page.pdf"
    )
    assert result.page_count == 1
    assert result.pages[0].method == "mixed"
    assert "42 telescopes" in result.pages[0].text
    assert result.pages[0].error == "engine_unavailable"
    assert result.partial


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object boundary")
def test_windows_job_assignment_failure_fails_closed(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    source.write_bytes(b"not read by the blocked worker")
    processes = []
    real_popen = engine_module.subprocess.Popen

    def capture(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        processes.append(process)
        return process

    def fail_assignment(_process):
        raise OcrError("resource_limit_unavailable")

    monkeypatch.setattr(engine_module.subprocess, "Popen", capture)
    monkeypatch.setattr(engine_module, "_windows_job", fail_assignment)
    with pytest.raises(OcrError) as error:
        OcrEngine().extract(source, source_name="source.png")
    assert error.value.code == "resource_limit_unavailable"
    assert processes and processes[0].poll() is not None
