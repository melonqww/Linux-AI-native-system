from ai_native_ocr.text_merge import merge_native_ocr


def test_native_content_is_preserved_and_ocr_duplicates_are_removed():
    native = "Native page says 42 telescopes.\nБилет стоит 12 рублей."
    recognized = "NATIVE PAGE SAYS 42 TELESCOPES\nБилет стоит 12 рублей\nOpen at 17:30."
    merged = merge_native_ocr(native, recognized)
    assert merged.startswith(native)
    assert merged.casefold().count("42 telescopes") == 1
    assert merged.casefold().count("билет стоит 12 рублей") == 1
    assert "17:30" in merged


def test_different_values_and_short_repeated_numbers_are_not_discarded():
    merged = merge_native_ocr(
        "The ticket costs 12 credits.\n12", "The ticket costs 13 credits.\n12"
    )
    assert "12 credits" in merged and "13 credits" in merged
    assert merged.splitlines().count("12") == 2


def test_reflowed_duplicate_lines_are_removed_but_similar_facts_remain():
    native = "The storage service provides guaranteed\nretention of all backups for thirty days."
    merged = merge_native_ocr(
        native,
        "The storage service provides guaranteed retention of all backups for thirty days.\nThe storage service provides guaranteed retention of all backups for sixty days.",
    )
    assert merged.count("thirty days") == 1
    assert "sixty days" in merged


def test_signs_units_decimal_values_and_currencies_are_not_erased():
    native = "Temperature is 12 degrees.\nInterest rate is 10%.\nPrice is $12.\nAmount is 12.5 units."
    recognized = "Temperature is -12 degrees.\nInterest rate is 10.\nPrice is €12.\nAmount is 125 units."
    merged = merge_native_ocr(native, recognized)
    assert "-12 degrees" in merged
    assert "Interest rate is 10." in merged
    assert "€12" in merged
    assert "125 units" in merged
    assert "Ratio is 1*2" in merge_native_ocr("Ratio is 1/2", "Ratio is 1*2")
    assert "Amount is 12" in merge_native_ocr("Amount is (12)", "Amount is 12")
