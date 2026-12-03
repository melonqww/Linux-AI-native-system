"""Synthetic public-domain test documents; no user documents are needed.

Generated on demand so tests do not depend on checked-in binary documents.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)


def _font() -> ImageFont.FreeTypeFont:
    candidates = (
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    )
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), 48)
    raise RuntimeError("OCR fixture requires an installed Cyrillic-capable font")


def make_fixtures(root: Path) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    font = _font()

    def image(lines: list[str]) -> Image.Image:
        result = Image.new("RGB", (1800, 600), "white")
        draw = ImageDraw.Draw(result)
        for number, line in enumerate(lines):
            draw.text((70, 70 + number * 80), line, font=font, fill="black")
        return result

    english = image(
        [
            "OBSERVATORY REPORT",
            "The ticket costs 12 credits.",
            "Open Thursday at 17:30.",
        ]
    )
    russian = image(
        ["ОТЧЕТ ОБСЕРВАТОРИИ", "Билет стоит 12 рублей.", "Открыто в четверг в 17:30."]
    )
    bilingual = image(
        ["OBSERVATORY REPORT", "Билет стоит 12 рублей.", "Open Thursday at 17:30."]
    )
    paths = {
        name: root / name
        for name in (
            "english.png",
            "russian.png",
            "bilingual.png",
            "rotated.png",
            "exif-rotated.jpg",
            "blank.png",
            "english.jpg",
            "corrupt.png",
            "corrupt.jpg",
            "scan.pdf",
            "native.pdf",
            "mixed.pdf",
            "mixed-page.pdf",
        )
    }
    english.save(paths["english.png"])
    russian.save(paths["russian.png"])
    bilingual.save(paths["bilingual.png"])
    english.rotate(180).save(paths["rotated.png"])
    exif = Image.Exif()
    exif[274] = 3  # 180-degree orientation, standardized EXIF tag
    english.rotate(180).save(paths["exif-rotated.jpg"], quality=95, exif=exif)
    Image.new("RGB", (900, 600), "white").save(paths["blank.png"])
    english.save(paths["english.jpg"], quality=95)
    paths["corrupt.png"].write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
    paths["corrupt.jpg"].write_bytes(b"\xff\xd8\xfftruncated")
    english.save(paths["scan.pdf"], "PDF", resolution=150.0)

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font_obj = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): writer._add_object(font_obj)}
            )
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 16 Tf 72 720 Td (Native page says 42 telescopes.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with paths["native.pdf"].open("wb") as output:
        writer.write(output)
    mixed = PdfWriter()
    mixed.add_page(PdfReader(paths["native.pdf"]).pages[0])
    mixed.add_page(PdfReader(paths["scan.pdf"]).pages[0])
    with paths["mixed.pdf"].open("wb") as output:
        mixed.write(output)
    same_page = PdfWriter()
    same_page.add_page(PdfReader(paths["native.pdf"]).pages[0])
    page = same_page.pages[0]
    embedded = image(
        [
            "Native page says 42 telescopes.",
            "The ticket costs 12 credits.",
            "Open Thursday at 17:30.",
        ]
    )
    image_obj = DecodedStreamObject()
    image_obj.set_data(embedded.tobytes())
    image_obj.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(embedded.width),
            NameObject("/Height"): NumberObject(embedded.height),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
        }
    )
    page["/Resources"][NameObject("/XObject")] = DictionaryObject(
        {NameObject("/Im1"): same_page._add_object(image_obj)}
    )
    content = DecodedStreamObject()
    content.set_data(
        page.get_contents().get_data() + b"\nq 540 0 0 180 36 450 cm /Im1 Do Q\n"
    )
    page[NameObject("/Contents")] = same_page._add_object(content)
    with paths["mixed-page.pdf"].open("wb") as output:
        same_page.write(output)
    return paths
