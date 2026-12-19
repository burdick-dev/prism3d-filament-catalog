"""ROSA3D's data sheets, as its pages give them, and ROSA3D's reader."""

from catalog.datasheets.checks import check
from catalog.datasheets.page import page_text
from catalog.datasheets.pdf import fingerprint
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.rosa3d import (
    AT_YIELD,
    BARE_STRAIN,
    COLD,
    ON_EDGE,
    OTHER_TEST,
    OUT_OF_STEP,
    PER_METRE,
    SECOND_NUMBER,
    TWO_TEMPERATURES,
    read_rosa3d,
)
from catalog.datasheets.recheck import SheetText, sheet_of
from catalog.datasheets.record import Reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target
from tests.helpers import FIXTURES, made, record_of

BRAND = "ROSA3D Filaments"


def text(name: str) -> str:
    found = page_text((FIXTURES / name).read_bytes())
    assert found is not None
    return found


def read(name: str) -> Reading:
    reading = read_rosa3d(text(name))
    assert reading is not None
    return reading


PETG = read("rosa3d-petg-hs.html")
PROSPEED = read("rosa3d-pla-prospeed.html")
SPEED_MATT = read("rosa3d-pla-speed-matt.html")
PCTG = read("rosa3d-pctg-gf.html")


def results(reading: Reading) -> dict[str, float | None]:
    """Each result, by its property and direction."""
    return {f"{result['property']}:{result['direction']}": result["value"] for result in reading["measurements"]}


def why_held(reading: Reading) -> dict[str, str]:
    """Why each row was held back, by its quote."""
    return {str(held["source_quote"]): held["reason"] for held in reading["held_back"]}


def sheet(row: str) -> Reading:
    reading = read_rosa3d(f"FILAMENT 3D PLA\n{row}")
    assert reading is not None
    return reading


TARGET = Target("rosa-pla", BRAND, "Plus ProSpeed Impact PLA", "PLA", "https://www.rosa3d.pl/en/product/pdf/1083")


class TestARosa3dSheet:
    def test_names_its_product_and_dates_its_version(self) -> None:
        assert (PETG["title"], PETG["version"]) == ("FILAMENT 3D PETG Standard HS Black (1kg / 1.75mm)", "14.07.2025")

    def test_gives_its_settings(self) -> None:
        assert PETG["nozzle"] == {"min": 220, "max": 250}
        assert PETG["bed"] == {"min": 60, "max": 80}
        assert PETG["fan"] == {"min": 0, "max": 60}
        assert PETG["drying"] == {"temperature": 60, "hours": 4}
        assert PETG["density"] == 1.29

    def test_reads_its_rows_and_says_nothing_of_how_its_pieces_were_made(self) -> None:
        assert PETG["specimen"] is None
        assert results(PETG) == {
            "tensile_modulus:None": 2980,
            "tensile_strength_yield:None": 51,
            "tensile_strength:None": 51,
            "elongation_at_yield:None": 4,
            "elongation_at_break:None": 4,
            "flexural_modulus:None": 2040,
            "izod_impact_strength_notched:None": 4.7,
            "glass_transition:None": 80,
            "vicat_softening:None": 78,
            "heat_deflection_045:None": 68,
            "heat_deflection_18:None": 62,
        }
        assert made(PETG)["Tensile modulus | 2980 | MPa | ISO 527"] is None

    def test_passes_over_an_impact_strength_at_a_low_temperature(self) -> None:
        assert why_held(PETG)["Izod impact strength (notched) | 4 | kJ/m2 | ISO 180, -30°C"] == COLD
        assert why_held(PETG)["Izod impact strength (notched) | 4 | kJ/m2 | ISO 180/A, 0°C"] == COLD
        # As its label says it, and for a label that names the test but not "impact".
        for row in (
            "Charpy (-30 °C) | 8 | kJ/m2 | ISO 179",
            "Charpy impact (-30 °C) | 8 | kJ/m2 | ISO 179",
            "Charpy, notched | 6 | kJ/m2 | ISO 179, -30 °C",
        ):
            assert why_held(sheet(row)) == {row: COLD}
        assert results(sheet("Charpy, notched | 6 | kJ/m2 | ISO 179, 23 °C")) == {"impact_strength_notched:None": 6}

    def test_reads_a_polish_and_english_label_and_a_decimal_comma(self) -> None:
        assert results(SPEED_MATT) == {
            "tensile_modulus:None": 3350,
            "tensile_strength:None": 40,
            "elongation_at_break:None": 7,
        }
        assert results(sheet("Wydłużenie przy zerwaniu/Elongation at break | 9,7 | % | ISO 527")) == {
            "elongation_at_break:None": 9.7
        }

    def test_passes_over_a_row_out_of_step(self) -> None:
        quote = "Udarność metodą Charpy’ego(z karbem)/Charpy impact strength, notched | 6 | kJ/m2 | HDT B"
        assert why_held(SPEED_MATT)[quote] == OUT_OF_STEP

    def test_reads_each_axis_its_pieces_were_printed_along_but_yx(self) -> None:
        assert results(PROSPEED) == {
            "tensile_modulus:XY": 2863,
            "tensile_modulus:Z": 2475,
            "tensile_strength:XY": 39,
            "tensile_strength:Z": 24,
        }
        assert made(PROSPEED) == {}
        assert why_held(PROSPEED)["Tensile modulus YX axis | 2444 | MPa | ASTM D638"] == ON_EDGE
        assert why_held(PROSPEED)["Izod impact strength (notched) XY axis | 160 | J/m | ASTM D256 (amorphous)"] == (
            PER_METRE
        )

    def test_passes_over_a_modulus_at_yield_and_a_row_whose_standard_is_another_tests(self) -> None:
        assert results(PCTG) == {"tensile_strength:None": 25, "elongation_at_break:None": 8}
        assert why_held(PCTG)["Tensile modulus at Yield | 55 | MPa | ISO 527"] == AT_YIELD
        assert why_held(PCTG)["Izod impact strength (unnotched) | 60 | kJ/m2 | ISO 179-1eU"] == OTHER_TEST
        assert (
            why_held(sheet("Elastic modulus | 2450 | MPa | D790"))["Elastic modulus | 2450 | MPa | D790"] == OTHER_TEST
        )

    def test_passes_over_a_bare_strain_a_print_temperatures_result_and_a_standards_number(self) -> None:
        rows = {
            "Wydłużenie przy rozciąganiu/Tensile Strain | 3.8 | % | ISO 527-2": BARE_STRAIN,
            "Moduł sprężystości (220 st. C)/Tensile modulus (220 deg C) | 940 | MPa | ISO 527-2": TWO_TEMPERATURES,
            "Charpy impact strength - notched | 3,15 | kJ/m2 | PN-EN ISO 179-1:2023-11, 1eA": SECOND_NUMBER,
        }
        for row, reason in rows.items():
            reading = sheet(row)
            assert reading["measurements"] == []
            assert why_held(reading)[row] == reason

    def test_holds_back_a_misread_row_by_its_label_without_a_value(self) -> None:
        row = "Charpy impact strength - notched | 3,15 | kJ/m2 | PN-EN ISO 179-1:2023-11, 1eA"
        held = sheet(row)["held_back"]
        assert [(each["property"], each["value"]) for each in held] == [("impact_strength_notched", None)]
        out_of_step = sheet("Charpy impact strength, notched | 6 | kJ/m2 | HDT B")["held_back"]
        assert [(each["property"], each["value"]) for each in out_of_step] == [("impact_strength_notched", None)]
        # A row passed over whose value is not in doubt keeps it.
        edge = sheet("Tensile modulus YX axis | 2444 | MPa | ASTM D638")["held_back"]
        assert [(each["property"], each["value"]) for each in edge] == [("tensile_modulus", 2444)]

    def test_passes_every_check(self) -> None:
        for name, reading in (
            ("rosa3d-petg-hs.html", PETG),
            ("rosa3d-pla-prospeed.html", PROSPEED),
            ("rosa3d-pla-speed-matt.html", SPEED_MATT),
            ("rosa3d-pctg-gf.html", PCTG),
        ):
            assert check(record_of(reading, BRAND), text(name)) == []

    def test_a_date_before_1900_is_no_version(self) -> None:
        reading = read_rosa3d("FILAMENT 3D PLA\ntds-datem: 28.12.1800\nDensity | 1,24 | g/cm3 | -")
        assert reading is not None
        assert reading["version"] is None

    def test_is_not_a_page_of_another_maker(self) -> None:
        assert read_rosa3d("PLA Basic\nDensity | 1.24 | g/cm3 | -") is None


class TestARosa3dPageReadAsASheet:
    def test_is_read_checked_and_pinned_by_its_rows(self) -> None:
        data = (FIXTURES / "rosa3d-pla-prospeed.html").read_bytes()
        record = read_fetched(TARGET, READERS[BRAND], None, "2026-12-19", data)
        assert isinstance(record, dict)
        assert record["sheet"]["sha256"] == fingerprint(data)
        assert len(record["measurements"]) == 4

    def test_a_pdf_on_rosa3ds_own_website_is_held_back(self) -> None:
        assert read_fetched(TARGET, READERS[BRAND], None, "2026-12-19", b"%PDF-1.7") == (
            "not a web page, as ROSA3D Filaments's sheets are; held back"
        )

    def test_a_record_whose_sheet_is_not_a_page_is_not_checked_against_it(self) -> None:
        data = (FIXTURES / "rosa3d-pla-prospeed.html").read_bytes()
        record = read_fetched(TARGET, READERS[BRAND], None, "2026-12-19", data)
        assert isinstance(record, dict)
        pdf = b"%PDF-1.7 not a page"
        record["sheet"]["sha256"] = fingerprint(pdf)
        assert sheet_of(record, pdf) == SheetText(None, unchecked="not a web page, as ROSA3D Filaments's sheets are")

    def test_off_rosa3ds_own_website_is_held_back(self) -> None:
        target = Target("rosa-pla", BRAND, TARGET.name, "PLA", "https://rosa3d.example.com/en/product/pdf/1083")
        data = (FIXTURES / "rosa3d-pla-prospeed.html").read_bytes()
        assert read_fetched(target, READERS[BRAND], None, "2026-12-19", data) == (
            "off ROSA3D Filaments's own website (rosa3d.pl); held back"
        )
