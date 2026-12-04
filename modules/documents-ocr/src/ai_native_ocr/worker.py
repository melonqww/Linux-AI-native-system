"""Disposable subprocess for untrusted document parsers and local executables."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

from .text_merge import merge_native_ocr


class Failure(Exception):
    pass


def run(args, max_output=4 * 1024 * 1024):
    try:
        with tempfile.TemporaryFile() as output:
            proc = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL
            )
            while proc.poll() is None:
                if output.tell() > max_output:
                    proc.kill()
                    proc.wait()
                    raise Failure("output_limit")
                time.sleep(0.02)
            if output.tell() > max_output:
                raise Failure("output_limit")
            output.seek(0)
            return subprocess.CompletedProcess(args, proc.returncode, output.read())
    except OSError:
        raise Failure("engine_unavailable") from None


def process(cfg):
    # Linux workers and their descendants inherit this address-space ceiling.
    if os.name != "nt":
        try:
            import resource

            resource.setrlimit(
                resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024)
            )
        except (ImportError, OSError, ValueError):
            pass
    from PIL import Image, ImageOps
    from pypdf import PdfReader

    limits = cfg["limits"]
    Image.MAX_IMAGE_PIXELS = limits["max_pixels"]
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    path = Path(cfg["path"])
    try:
        if path.stat().st_size > limits["max_bytes"]:
            raise Failure("too_large")
        with path.open("rb") as f:
            magic = f.read(12)
    except OSError:
        raise Failure("unreadable") from None
    if cfg.get("allow_text") and Path(cfg["source_name"]).suffix.lower() in {".txt", ".md"}:
        try:
            data = path.read_bytes()
            if data.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                raise Failure("invalid_text")
            if data.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = data.decode("utf-16")
            else:
                text = data.decode("utf-8-sig")
            if any((ord(c) < 32 and c not in "\n\r\t\f") or 0x7f <= ord(c) <= 0x9f for c in text):
                raise Failure("invalid_text")
        except UnicodeError:
            raise Failure("invalid_text") from None
        except OSError:
            raise Failure("unreadable") from None
        truncated = len(text) > limits["max_chars"]
        return {"source_name": cfg["source_name"], "media_type": "text/plain",
                "page_count": 1, "pages": [{"number": 1, "method": "native",
                "text": text[:limits["max_chars"]], "error": None}],
                "partial": False, "truncated": truncated, "limitations": []}
    if magic.startswith(b"%PDF-"):
        media = "application/pdf"
    elif magic.startswith(b"\x89PNG\r\n\x1a\n"):
        media = "image/png"
    elif magic.startswith(b"\xff\xd8\xff"):
        media = "image/jpeg"
    else:
        raise Failure("unsupported_type")

    tess = cfg["tesseract"]
    tessdata_args = (
        ["--tessdata-dir", cfg["tessdata_dir"]]
        if cfg["tessdata_dir"] is not None
        else []
    )
    lang_error = None
    available = set()
    selected_languages = cfg["languages"]
    missing_languages = ()
    if not tess:
        lang_error = "engine_unavailable"
    else:
        p = run([tess, "--list-langs", *tessdata_args])
        if p.returncode:
            lang_error = "engine_unavailable"
        else:
            available = {
                line.strip()
                for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]
            }
            if selected_languages is None:
                selected_languages = [
                    lang for lang in ("eng", "rus") if lang in available
                ]
                missing_languages = tuple(
                    lang for lang in ("eng", "rus") if lang not in available
                )
            if not selected_languages or not set(selected_languages).issubset(
                available
            ):
                lang_error = "language_unavailable"
    pages = []
    limitations = [
        "OCR may miss text, formulas, tables, images or handwriting.",
        "Image text supplements native PDF text; duplicate removal is conservative and layout may not be preserved.",
    ]
    truncated = False
    remaining = limits["max_chars"]

    def add(number, method, text="", error=None):
        nonlocal remaining, truncated
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        remaining -= len(text)
        pages.append({"number": number, "method": method, "text": text, "error": error})

    def image_ocr(image_path, number):
        try:
            with Image.open(image_path) as im:
                if im.width * im.height > limits["max_pixels"]:
                    raise Failure("too_many_pixels")
                im = ImageOps.exif_transpose(im)
                im.load()
                target = Path(cfg["work"]) / "prepared.png"
                im.convert("RGB").save(target)
            if lang_error:
                return "", lang_error
            # OSD is best effort: sparse text often cannot be oriented reliably.
            if "osd" in available:
                osd = run(
                    [
                        tess,
                        str(target),
                        "stdout",
                        "--psm",
                        "0",
                        "-l",
                        "osd",
                        *tessdata_args,
                    ]
                )
                match = (
                    re.search(rb"Rotate:\s*(90|180|270)\b", osd.stdout)
                    if osd.returncode == 0
                    else None
                )
                if match:
                    with Image.open(target) as im:
                        rotated = im.rotate(-int(match.group(1)), expand=True)
                        rotated.save(target)
            p = run(
                [
                    tess,
                    str(target),
                    "stdout",
                    "-l",
                    "+".join(selected_languages),
                    *tessdata_args,
                ]
            )
            if p.returncode:
                return "", "ocr_failed"
            return p.stdout.decode("utf-8", "replace").strip(), None
        except Failure as e:
            return "", str(e)
        except (Image.DecompressionBombWarning, Image.DecompressionBombError):
            return "", "too_many_pixels"
        except Exception:  # noqa: BLE001 - third-party decoder failures become page errors
            return "", "invalid_image"

    def pdf_page_ocr(page, number):
        if lang_error:
            return "", lang_error
        if not cfg["pdftoppm"]:
            return "", "renderer_unavailable"
        try:
            box = page.mediabox
            width = math.ceil(abs(float(box.width)) * 150 / 72)
            height = math.ceil(abs(float(box.height)) * 150 / 72)
            if width <= 0 or height <= 0 or width * height > limits["max_pixels"]:
                return "", "too_many_pixels"
            output = Path(cfg["work"]) / "page"
            max_side = max(1, min(max(width, height), math.isqrt(limits["max_pixels"])))
            rendered = run(
                [
                    cfg["pdftoppm"],
                    "-f",
                    str(number),
                    "-l",
                    str(number),
                    "-scale-to",
                    str(max_side),
                    "-png",
                    "-singlefile",
                    str(path),
                    str(output),
                ]
            )
            if rendered.returncode:
                return "", "render_failed"
            return image_ocr(output.with_suffix(".png"), number)
        except Exception:  # noqa: BLE001 - malformed page dimensions are isolated
            return "", "render_failed"

    if media != "application/pdf":
        text, error = image_ocr(path, 1)
        add(1, "ocr", text, error)
        count = 1
    else:
        try:
            reader = PdfReader(path, strict=False)
            if reader.is_encrypted:
                raise Failure("encrypted")
            count = len(reader.pages)
            if count > limits["max_pages"]:
                raise Failure("too_many_pages")
        except Failure:
            raise
        except Exception:  # noqa: BLE001 - untrusted PDF parser errors are redacted
            raise Failure("invalid_pdf") from None
        for index in range(count):
            number = index + 1
            try:
                page = reader.pages[index]
                native = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001 - malformed pages may raise varied parser errors
                add(number, "native", error="page_extraction_failed")
                continue
            if native:
                try:
                    has_images = bool(page.images)
                except Exception:  # noqa: BLE001 - retain readable native text
                    add(number, "native", native, "page_inspection_failed")
                    continue
                if not has_images:
                    add(number, "native", native)
                    continue
                if len(native) >= remaining:
                    truncated = True
                    add(number, "mixed", native)
                    continue
            recognized, error = pdf_page_ocr(page, number)
            if len(recognized) > limits["max_chars"]:
                recognized = recognized[: limits["max_chars"]]
                truncated = True
            add(
                number,
                "mixed" if native else "ocr",
                merge_native_ocr(native, recognized) if native else recognized,
                error,
            )
    degraded = bool(
        missing_languages and any(page["method"] in {"ocr", "mixed"} for page in pages)
    )
    if degraded:
        limitations.append(
            "OCR language data unavailable: "
            + ", ".join(missing_languages)
            + "; text in those languages may be missed or misrecognized."
        )
    return {
        "source_name": cfg["source_name"],
        "media_type": media,
        "page_count": count,
        "pages": pages,
        "partial": degraded or truncated or any(p["error"] for p in pages),
        "truncated": truncated,
        "limitations": limitations,
    }


def main():
    config_path = Path(sys.argv[1])
    try:
        # The parent applies its process resource limits before releasing us.
        deadline = time.monotonic() + 10
        while not (config_path.parent / "start").exists():
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        result = process(cfg)
    except Failure as e:
        result = {"error": str(e)}
    except Exception:  # noqa: BLE001 - worker boundary must not leak document contents
        result = {"error": "worker_failed"}
    (config_path.parent / "output.json").write_text(
        json.dumps(result, ensure_ascii=False), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
