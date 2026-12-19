from catalog.datasheets.checks import check
from catalog.datasheets.readers.fiberlogy import _rows_of, read_fiberlogy
from catalog.datasheets.record import Reading
from tests.helpers import fixture, made, record_of, values


def read(name: str) -> Reading:
    reading = read_fiberlogy(fixture(name))
    assert reading is not None
    return reading


ABS = read("fiberlogy-abs.txt")
PP = read("fiberlogy-pp.txt")


def test_rows_keep_wrapped_fragments_and_skip_table_furniture() -> None:
    assert _rows_of(
        [
            "TRADE NAME: Fiberlogy PP",
            "Physical Properties Test",
            "Method Unit Typical Value",
            "an unnamed first row",
            "first continuation",
            "",
            "Vicat Softening Temperature ISO 306",
            "A 120",
            "°C 110",
            "The information set forth below",
            "not part of a table",
            "Mechanical Properties",
            "Test Method",
            "Density ISO 1183",
            "g/cm³ 1.05",
        ]
    ) == [
        "an unnamed first row first continuation",
        "Vicat Softening Temperature ISO 306 A 120 °C 110",
        "Density ISO 1183 g/cm³ 1.05",
    ]


class TestAFiberlogySheetWithA3DPrintedPage:
    def test_names_its_product_and_when_it_was_last_updated(self) -> None:
        assert ABS["title"] == "Fiberlogy ABS"
        assert ABS["version"] == "October 5, 2026"

    def test_gives_the_print_settings_from_the_first_page_not_the_samples(self) -> None:
        assert ABS["nozzle"] == {"min": 250, "max": 265}
        assert ABS["bed"] == {"min": 90, "max": 110}
        assert ABS["density"] == 1.05

    def test_keeps_the_printed_pages_results_and_quotes_how_its_pieces_were_printed(self) -> None:
        assert values(ABS) == {
            "tensile_strength_yield": 27.8,
            "tensile_strength": 21.8,
            "tensile_modulus": 2305,
            "elongation_at_yield": 2.1,
            "elongation_at_break": 6.6,
            "flexural_strength": 52.6,
            "flexural_modulus": 1914,
            "izod_impact_strength_notched": 17.6,
        }
        specimen = ABS["specimen"]
        assert specimen is not None
        assert specimen["source_quote"].startswith("3D printed; Sample Printing Specifications; Printer: BambuLab X1;")
        assert "Infill: 100% (Rectilinear)" in specimen["source_quote"]

    def test_labels_the_first_pages_results_which_do_not_say_how_their_pieces_were_made(self) -> None:
        first = made(ABS)
        assert first["Tensile Strength @ Yield ISO 527 MPa 45"] is None
        assert first["Vicat Softening Temperature ISO 306 °C 97"] is None
        assert set(first.values()) == {None}
        assert len(first) == 8
        assert ABS["excluded"] == []
        assert ABS["unparsed"] == []

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(ABS, "Fiberlogy"), fixture("fiberlogy-abs.txt")) == []


class TestAFiberlogySheetWithNo3DPrintedPage:
    def test_labels_results_from_test_pieces_as_not_said(self) -> None:
        assert PP["specimen"] is None
        assert PP["density"] == 1.05
        assert values(PP) == {"glass_transition": -31}
        assert made(PP)["Elongation @ Break ISO 527 % >100"] is None
        (elongation,) = [each for each in PP["measurements"] if each["property"] == "elongation_at_break"]
        assert (elongation["value"], elongation.get("low"), elongation.get("high")) == (None, 100, None)
        # Its two loads run together with its result.
        assert "Vicat Softening Temperature ISO 306 A 120 °C 110" in PP["unparsed"]
        assert check(record_of(PP, "Fiberlogy"), fixture("fiberlogy-pp.txt")) == []

    def test_reads_a_bed_with_no_temperature_as_none(self) -> None:
        assert PP["nozzle"] == {"min": 220, "max": 250}
        assert PP["bed"] is None

    def test_joins_a_settings_digits_the_pdf_split(self) -> None:
        split = fixture("fiberlogy-pp.txt").replace(
            "Print Temperature: 220°C - 250°C", "Print Temperature: 230 °C - 26 0 °C"
        )
        reading = read_fiberlogy(split)
        assert reading is not None
        assert reading["nozzle"] == {"min": 230, "max": 260}


def test_another_makers_sheet_is_not_fiberlogys() -> None:
    assert read_fiberlogy(fixture("bambu-v3.txt")) is None


def test_reads_a_table_whose_heading_the_pdf_breaks_before_test() -> None:
    broken = fixture("fiberlogy-abs.txt").replace("Properties Test\nMethod Unit", "Properties\nTest\nMethod\nUnit")
    assert broken != fixture("fiberlogy-abs.txt")
    reading = read_fiberlogy(broken)
    assert reading is not None
    assert (reading["density"], reading["excluded"], values(reading)) == (ABS["density"], ABS["excluded"], values(ABS))


def test_reads_a_sheet_drawn_as_pictures_from_its_ocr_text() -> None:
    # PCTG's sheet has no text layer; this is its text as catalog.datasheets.ocr reads it on Linux x86_64.
    text = fixture("fiberlogy-pctg-ocr.txt")
    reading = read_fiberlogy(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("Fiberlogy PCTG", 1.23)
    assert (reading["nozzle"], reading["bed"]) == ({"min": 250, "max": 270}, {"min": 90, "max": 110})
    kept = {each["property"]: each["value"] for each in reading["measurements"]}
    assert kept["tensile_strength_yield"] == 43
    assert kept["flexural_modulus"] == 1600
    assert kept["izod_impact_strength_notched"] == 92
    assert kept["heat_deflection_18"] == 64
    assert check(record_of(reading, "Fiberlogy", name="PCTG"), text) == []
