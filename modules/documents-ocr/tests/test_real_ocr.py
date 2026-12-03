"""Opt-in checks against the actual locally installed OCR engine and renderers."""

import os
import shutil
from pathlib import Path

import pytest
from ai_native_ocr import OcrEngine
from ocr_fixtures import make_fixtures

pytestmark = pytest.mark.skipif(
    os.environ.get("AI_NATIVE_OCR_REAL") != "1",
    reason="set AI_NATIVE_OCR_REAL=1 to run real local OCR checks",
)


@pytest.fixture
def documents(tmp_path):
    return make_fixtures(tmp_path)


@pytest.fixture
def engine():
    result = OcrEngine()
    status = result.status()
    assert status.tesseract_available, "opt-in OCR requires Tesseract on PATH"
    assert status.pdftoppm_available, "opt-in OCR requires pdftoppm on PATH"
    assert {"eng", "rus"}.issubset(set(status.languages)), (
        "install eng and rus traineddata"
    )
    return result


@pytest.mark.parametrize("name", ["english.png", "english.jpg"])
def test_real_image_english(engine, documents, name):
    original = documents[name].read_bytes()
    filenames = {p.name for p in documents[name].parent.iterdir()}
    result = engine.extract(documents[name], source_name=name)
    assert result.source_name == name
    assert result.page_count == 1
    assert result.pages[0].number == 1
    assert result.pages[0].method == "ocr"
    assert "12" in result.pages[0].text
    assert "17:30" in result.pages[0].text
    assert not result.partial
    assert documents[name].read_bytes() == original
    assert {p.name for p in documents[name].parent.iterdir()} == filenames


def test_real_image_russian(engine, documents):
    result = engine.extract(documents["russian.png"], source_name="russian.png")
    text = result.pages[0].text.lower()
    assert "билет" in text
    assert "12" in text
    assert result.pages[0].number == 1


def test_real_bilingual_image_uses_automatic_languages(engine, documents):
    result = engine.extract(documents["bilingual.png"], source_name="bilingual.png")
    text = result.pages[0].text.lower()
    assert "observatory" in text
    assert "билет" in text
    assert "17:30" in text
    assert not result.partial


@pytest.mark.parametrize(
    "installed,document,expected,missing",
    [
        ("eng", "english.png", "17:30", "rus"),
        ("rus", "russian.png", "билет", "eng"),
    ],
)
def test_automatic_language_degrades_with_missing_pack(
    documents, tmp_path, installed, document, expected, missing
):
    data_path = Path(os.environ["TESSDATA_PREFIX"])
    limited = tmp_path / "limited-tessdata"
    limited.mkdir()
    shutil.copyfile(
        data_path / (installed + ".traineddata"), limited / (installed + ".traineddata")
    )
    engine = OcrEngine(tessdata_dir=limited)
    result = engine.extract(documents[document], source_name=document)
    assert expected in result.pages[0].text.lower()
    assert result.partial and result.pages[0].error is None
    assert any(missing in limitation for limitation in result.limitations)
    native = engine.extract(documents["native.pdf"], source_name="native.pdf")
    assert not native.partial


def test_automatic_language_without_either_pack_reports_unavailable(
    documents, tmp_path
):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = OcrEngine(tessdata_dir=empty).extract(
        documents["english.png"], source_name="english.png"
    )
    assert result.partial
    assert result.pages[0].error == "language_unavailable"
    assert not result.pages[0].text


def test_real_native_scanned_and_mixed_pdf(engine, documents):
    native = engine.extract(documents["native.pdf"], source_name="native.pdf")
    assert native.pages[0].method == "native"
    assert "42 telescopes" in native.pages[0].text
    scan = engine.extract(documents["scan.pdf"], source_name="scan.pdf")
    assert scan.pages[0].method == "ocr"
    assert "17:30" in scan.pages[0].text
    mixed = engine.extract(documents["mixed.pdf"], source_name="mixed.pdf")
    assert mixed.page_count == 2
    assert [(page.number, page.method) for page in mixed.pages] == [
        (1, "native"),
        (2, "ocr"),
    ]
    assert "42 telescopes" in mixed.pages[0].text
    assert "17:30" in mixed.pages[1].text


@pytest.mark.parametrize("name", ["rotated.png", "exif-rotated.jpg"])
def test_real_rotated_image(engine, documents, name):
    result = engine.extract(documents[name], source_name=name)
    assert "17:30" in result.pages[0].text


def test_real_blank_page_does_not_invent_content(engine, documents):
    result = engine.extract(documents["blank.png"], source_name="blank.png")
    assert not result.pages[0].text.strip()


def test_same_page_native_text_and_image_ocr_are_merged(engine, documents):
    original = documents["mixed-page.pdf"].read_bytes()
    result = engine.extract(documents["mixed-page.pdf"], source_name="mixed-page.pdf")
    assert result.page_count == 1
    assert result.pages[0].method == "mixed"
    assert result.pages[0].text.casefold().count("42 telescopes") == 1
    assert "12" in result.pages[0].text
    assert "17:30" in result.pages[0].text
    assert not result.partial
    assert documents["mixed-page.pdf"].read_bytes() == original


def test_mixed_page_retains_native_text_without_pdf_renderer(documents):
    result = OcrEngine(pdftoppm="ai-native-no-such-renderer").extract(
        documents["mixed-page.pdf"], source_name="mixed-page.pdf"
    )
    assert result.partial
    assert result.pages[0].method == "mixed"
    assert "42 telescopes" in result.pages[0].text
    assert result.pages[0].error == "renderer_unavailable"


def test_missing_installed_language_is_explicit(
    engine, documents, tmp_path, monkeypatch
):
    data_path = Path(os.environ["TESSDATA_PREFIX"])
    limited = tmp_path / "limited-tessdata"
    limited.mkdir()
    shutil.copyfile(data_path / "eng.traineddata", limited / "eng.traineddata")
    monkeypatch.setenv("TESSDATA_PREFIX", str(limited))
    result = engine.extract(
        documents["russian.png"], source_name="russian.png", languages=("rus",)
    )
    assert result.partial
    assert result.pages[0].error == "language_unavailable"
    assert result.pages[0].text == ""


def test_explicit_tessdata_directory_overrides_environment(
    documents, tmp_path, monkeypatch
):
    data_path = Path(os.environ["TESSDATA_PREFIX"])
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("TESSDATA_PREFIX", str(empty))
    engine = OcrEngine(tessdata_dir=data_path)
    assert "eng" in engine.status().languages
    result = engine.extract(documents["english.png"], source_name="english.png")
    assert "17:30" in result.pages[0].text
